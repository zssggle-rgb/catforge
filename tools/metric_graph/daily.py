"""Observed listings, separate from weekly transactions. Inputs are read-only extracts."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from tools.fact_graph.review import hash_of, ident
from .checker_policy import RULE, CheckerPolicy, shop_key
from .sources import Config, _key, require

FEEDS = ("market_order", "checker")


def daily_sql(cfg: Config, days: list[str]):
    require(days and len(set(days)) == len(days), "Expected distinct days")
    window = ",".join("'" + date.fromisoformat(day).isoformat() + "'" for day in sorted(days))
    queries = ["SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;", "START TRANSACTION READ ONLY;"]
    for feed in FEEDS:
        own = feed == "market_order"
        table = cfg.tables[feed]
        ident(table)
        terms = ("IF(COALESCE(goods_promotion,shop_discounts,plat_discounts) IS NULL,NULL,"
                 "SHA2(JSON_ARRAY(goods_promotion,shop_discounts,plat_discounts),256))" if own else "NULL")
        queries.append(f"""SELECT JSON_OBJECT('source','{feed}','id',id,'day',day_dt,'hour',`day_hour`,
'category',category,'model_code',model_code,'model',model,'brand',brand,'platform',platform,
'shop_id',{'shop_id' if own else 'NULL'},'shop',shop_name,'goods_id',goods_id,'platform_sku',sku_id,
'page',CAST(page_price AS CHAR),'hand',CAST(low_hand_price AS CHAR),'stock',{'is_in_stock' if own else 'NULL'},
'active',{'link_on_off' if own else 'NULL'},'terms',{terms},'written',insert_time)
FROM {table} WHERE day_dt IN ({window}) ORDER BY id;""")
    return "\n".join([*queries, "ROLLBACK;"])


@dataclass(frozen=True)
class Listing:
    source: str
    id: int
    day: str
    hour: str | None
    category: str | None
    model_code: str | None
    model: str | None
    brand: str | None
    platform: str | None
    shop_id: str | None
    shop: str | None
    goods_id: str | None
    platform_sku: str | None
    page: str | None
    hand: str | None
    stock: str | None
    active: str | None
    terms: str | None
    written: str


@dataclass(frozen=True)
class Operator:
    platform: str
    shop_id: str
    shop: str
    operator: str
    start: str
    end: str
    evidence_id: str

    def matches(self, row):
        require(self.operator in ("hisense", "channel") and _key(self.evidence_id) and _key(self.shop_id),
                "Missing operator proof")
        start, end = date.fromisoformat(self.start), date.fromisoformat(self.end)
        require(start <= end, "Invalid shop period")
        return ((row.platform, row.shop_id, row.shop) == (self.platform, self.shop_id, self.shop)
                and start <= date.fromisoformat(row.day) <= end)


def role(row, operators):
    if row.source == "checker":
        return "competitor", None
    if not _key(row.platform) or not _key(row.shop):
        return "unknown", None
    matches = [op for op in operators if op.matches(row)]
    require(len(matches) <= 1, "Ambiguous shop period")
    if row.platform != "京东商城" or "自营" in row.shop or "旗舰店" not in row.shop:
        return "channel", None
    if not matches:
        return "unknown", None
    op = matches[0]
    return ("official" if op.operator == "hisense" else "channel"), op.evidence_id


def valid_price(raw):
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        return None
    return str(value) if value.is_finite() and value > 0 and value != 99999 else None


def identity(row, roster):
    item = roster.get(row.model_code)
    if not item:
        return "outside_roster"
    if (item["status"] != "matched" or _key(item["brand_name"]) != _key(row.brand)
            or _key(item["model_name"]) != _key(row.model)):
        return "identity_conflict"
    if item["own"] != (row.source == "market_order"):
        return "role_conflict"
    return "matched"


def attach_daily(graph, cfg, roster, rows, operators, policy: CheckerPolicy | None = None):
    if policy:
        policy.register(graph)
    grouped, variants = defaultdict(list), defaultdict(set)
    seen, gaps = set(), []
    counts = {feed: Counter() for feed in FEEDS}
    for raw in rows:
        row = Listing(**raw)
        require(row.source in FEEDS and row.category in cfg.facts["category"]["price_labels"], "Wrong feed")
        require(row.id and (row.source, row.id) not in seen, "Repeated source ID")
        seen.add((row.source, row.id))
        date.fromisoformat(row.day)
        total = counts[row.source]
        total["rows"] += 1
        exclusion = policy.exclude(row, roster.get(row.model_code)) if policy and row.source == "checker" else None
        status = exclusion or identity(row, roster)
        if status != "matched":
            total[status] += 1
            gaps.append(dict(source=row.source, row_id=row.id, sku=row.model_code,
                             day=row.day, reason=status, evidence_id=hash_of(raw)))
            continue
        payload = asdict(row)
        for field in ("id", "written", "page", "hand"):
            del payload[field]
        complete = all(_key(payload[k]) for k in ("platform", "shop", "goods_id", "platform_sku"))
        if not (complete and str(row.hour).isdigit() and 0 <= int(row.hour) <= 23):
            payload["unjoined"] = row.id
        key = hash_of(payload)
        # Repeated search hits are one observation. Never merge different quotes or terms.
        offer = hash_of([key, row.page, row.hand])
        grouped[key, offer].append(row)
        variants[key].add(offer)
    for (key, offer), hits in sorted(grouped.items()):
        row = hits[0]
        total = counts[row.source]
        basis = proof = None
        if policy and row.source == "checker":
            price_role, basis = policy.classify(row)
        else:
            price_role, proof = role(row, operators)
        total["observations"] += 1
        total["repeat_hits"] += len(hits) - 1
        total[price_role] += 1
        conflict = len(variants[key]) > 1
        total["conflicting_quotes"] += int(conflict)
        page, hand = valid_price(row.page), valid_price(row.hand)
        total["with_price"] += int(bool(page or hand))
        ref = "listing:" + offer
        graph.node(ref, sku=row.model_code, day=row.day, hour=row.hour, platform=row.platform,
                   shop=row.shop, shop_id=row.shop_id, goods_id=row.goods_id, platform_sku=row.platform_sku,
                   page_cny=page, monitored_hand_cny=hand, stock=row.stock, active=row.active,
                   terms_sha256=row.terms, eligibility="unknown", role=price_role, operator_evidence=proof,
                   conflicting_quotes=conflict, source=row.source, evidence_id=offer,
                   hits=[dict(id=r.id, written=r.written, digest=hash_of(asdict(r))) for r in hits])
        graph.link("sku:" + row.model_code, "observed_listing", ref)
        graph.link(ref, "reported_by", "source:" + row.source)
        if basis:
            total[basis] += 1
            graph.nodes[ref]["data"].update(price_basis=basis, rule_evidence=policy.evidence_id)
            graph.link(ref, "priced_under", RULE, basis=basis)
            if price_role == "official":
                graph.link(ref, "matched_shop", shop_key(row.shop))
    return counts, gaps
