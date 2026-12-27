"""CR-06 single-SKU synthesis. Peer selection, claim prominence and trades stay separate."""
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal

from .benefit_alignment import DIRECT, Match, Operation, Proof, Unit, align, directional, project
from .catalog import Record, Text, require
from .category_reports import _basis, _rank
from .competition_metrics import Ledger, ledger, ratio
from .sku_brief import Business
from .sku_evidence import Context, context


class Role(Record):
    sku: Text
    primary: Text
    secondary: tuple[Text, ...]
    reasons: tuple[Text, ...]
    forward_rank: int | None
    reverse_rank: int | None
    selection: Text
    relation: Text | None
    shared: tuple[Text, ...]
    distinct: tuple[Text, ...]
    overlap_pct: Decimal | None
    direct: int
    partial: int
    reverse_direct: int
    reverse_count: int
    forward: tuple[Match, ...]
    reverse: tuple[Match, ...]


class Item(Record):
    sku: Text
    name: Text
    lead: tuple[Text, ...]
    core: tuple[Unit, ...]
    operations: tuple[Operation, ...]
    unresolved: int


class Value(Record):
    label: Text
    classification: Text
    direct: int
    partial: int
    promoted: int
    covered_units: Decimal | None
    covered_pct: Decimal | None


class Bundle(Record):
    reason: Text
    assessment: Text
    labels: tuple[Text, ...]
    independent: tuple[Text, ...]
    shared: tuple[Text, ...]
    matched_by: tuple[Text, ...]
    # Fractional attribution only reconciles duplicates, it is not a preference weight.
    credit: Decimal


class Selling(Record):
    values: tuple[Value, ...]
    bundles: tuple[Bundle, ...]
    unique: int
    supports: int
    common: tuple[Text, ...]
    shared_features: tuple[Text, ...]


class Study(Record):
    method: Literal["sku-competition-v1"] = "sku-competition-v1"
    graph_version: Text
    board_version: Text | None
    selection: Literal["指定", "自动"]
    products: tuple[Item, ...]
    competitor_roles: tuple[Role, ...]
    selling_point_analysis: Selling
    price_volume_analysis: Ledger
    evidence_index: dict[Text, Proof]
    context: Context | None = None
    business: Business | None = None
    risks: tuple[Text, ...] = ()
    alerts: tuple[Text, ...] = ()
    recommendations: tuple[Text, ...] = ()


def select(snap, own, peers, top_n):
    grant, pack = snap.catalog.grant, snap.category_pack
    require(pack and grant.evidence and own in grant.own and own in pack.cards, "未授权或没有我品画像")
    candidates = grant.competitors & pack.cards.keys()
    if peers:
        require(0 < len(peers) <= 10 and len(set(peers)) == len(peers) and set(peers) <= candidates,
                "仅接受不重复的授权竞品画像")
        return tuple(peers)
    ranked = pack.cards[own]["tracking"]
    return tuple(sorted((s for s in candidates if s in ranked and ranked[s]["rank"] <= top_n),
                        key=lambda s: (ranked[s]["rank"], s)))


def _item(snap, profile):
    p = snap.catalog.products[profile.sku]
    pack = snap.category_pack
    return Item(sku=p.sku, name=f"{p.brand or ''} {p.model}".strip(), core=profile.core,
                operations=profile.operations, unresolved=len(profile.unresolved),
                lead=sorted({pack.topics[k] for k, v in pack.cards[p.sku]["fields"].items()
                             if v["level"] == "lead"}))


def _role(pack, left, right, a, b, book, trade):
    forward = tuple(directional(u, a, b, pack.outcomes.get((a.sku, b.sku))) for u in left.core)
    reverse = tuple(directional(u, b, a, pack.outcomes.get((b.sku, a.sku))) for u in right.core)
    first, back = _rank(pack, a.sku, b.sku) or {}, _rank(pack, b.sku, a.sku) or {}
    lead, other = set(left.lead), set(right.lead)
    shared, distinct = lead & other, other - lead
    direct = sum(m.state in DIRECT for m in forward)
    rd = sum(m.state in DIRECT for m in reverse)
    own, *rows = book.trades
    roles, facts = [], []
    if (first.get("rank") == back.get("rank") == 1 and shared and direct and rd
            and "补位" not in (first.get("selection"), back.get("selection"))):
        roles.append("核心替代对手")
        facts.append("双向首位，有共同主打和双向直接覆盖")
    if trade.gap and trade.gap > 0 and (direct or shared):
        roles.append("价格压力对手")
        facts.append(f"成交均价低 {trade.gap:.2f} 元，有可对照的购买理由")
    if (direct and own.current is not None and trade.current and trade.current > own.current
            and all(r.current is not None and r.current <= trade.current for r in rows)):
        roles.append("规模替代对手")
        facts.append(f"样本竞品中销量最高，直接对应 {direct} 项")
    if (trade.gap and trade.gap < 0 and all(r.price is not None and r.price <= trade.price for r in rows)
            and (direct or shared)):
        roles.append("高价价值标杆")
        facts.append(f"样本竞品中均价最高，高出 {-trade.gap:.2f} 元")
    if distinct:
        roles.append("功能标杆")
        facts.append("另主打" + "、".join(sorted(distinct)))
    if not roles or (first and back) or (shared and direct):
        roles.append("选购对照")
        facts.append("共同主打" + "、".join(sorted(shared)) if shared else "保留指定或榜单对照")
    return Role(sku=b.sku, primary=roles[0], secondary=roles[1:], reasons=facts, shared=sorted(shared),
                distinct=sorted(distinct), overlap_pct=ratio(len(shared), len(lead | other)),
                forward_rank=first.get("rank"), reverse_rank=back.get("rank"),
                selection=first.get("selection", "原榜" if first else "未入正向榜"),
                relation=_basis(pack, a.sku, b.sku) or None, forward=forward, reverse=reverse,
                direct=direct, partial=sum(m.state == "部分" for m in forward), reverse_direct=rd,
                reverse_count=sum(u.level == "结果" for u in right.core))


def _selling(a, peers, roles, book):
    rows = {t.sku: t for t in book.trades[1:]}
    claims = defaultdict(set)
    values, common = [], []
    for i, u in enumerate(a.core):
        if u.level != "结果":
            continue
        for ref in u.evidence:
            claims[a.evidence[ref].reason].add(u.label)
        hits = [r.sku for r in roles if r.forward[i].state in DIRECT]
        partial = sum(r.forward[i].state == "部分" for r in roles)
        promoted = sum(r.forward[i].state == "主打" for r in roles)
        kind = "直接对照"
        if len(hits) == len(peers):
            kind = "样本共同项"
            common.append(u.label)
        elif not hits and partial and u.conditions:
            kind = "条件覆盖差异"
        elif not hits:
            kind = "对照不足"
        elif not promoted:
            kind = "主打差异"
        volume = sum(rows[s].current for s in hits) if book.peer_units is not None else None
        values.append(Value(label=u.label, classification=kind, direct=len(hits), promoted=promoted,
                            partial=partial, covered_units=volume, covered_pct=ratio(volume, book.peer_units)))
    counts = Counter(x for group in claims.values() for x in group)
    bundles = []
    for h, group in sorted(claims.items()):
        matched = sorted(r.sku for r in roles if group <= {m.label for m in r.forward if m.state in DIRECT})
        condition = any(v.label in group and v.classification == "条件覆盖差异" for v in values)
        assessment = ("高价值组合" if len(group) > 1 and condition and not matched
                      and all(v.direct or v.partial for v in values if v.label in group)
                      and all(any(m.state in DIRECT for m in r.forward if m.label in group) for r in roles)
                      else "同组对照" if matched else "未见完整对应")
        bundles.append(Bundle(reason=h, assessment=assessment, labels=sorted(group),
                              independent=sorted(x for x in group if counts[x] == 1),
                              shared=sorted(x for x in group if counts[x] > 1),
                              matched_by=matched,
                              credit=sum(Decimal(1) / counts[x] for x in sorted(group))))
    # Non-core benefits can still be shared; never add them to the denominator.
    extra = sorted({label for level, label in a.index if level == "结果" and label not in counts
                    and all(align(Unit(label=label, level="结果", conditions=(), evidence=()), p).state in DIRECT
                            for p in [a, *peers])})
    return Selling(values=values, bundles=bundles, unique=len(counts), supports=sum(counts.values()),
                   common=common, shared_features=extra)


def study(snap, own, peers, channel, *, top_n=5):
    chosen = select(snap, own, peers, top_n)
    require(chosen, "当前榜单没有可比竞品")
    skus = (own,) + chosen
    pack = snap.category_pack
    profiles = [project(pack, s, snap.scope.category_code) for s in skus]
    items = [_item(snap, p) for p in profiles]
    book = ledger(snap, skus, channel)
    roles = [_role(pack, items[0], item, profiles[0], p, book, t)
             for p, item, t in zip(profiles[1:], items[1:], book.trades[1:], strict=True)]
    refs = {key for p in items for u in (*p.core, *p.operations) for key in u.evidence}
    refs.update(key for role in roles for m in (*role.forward, *role.reverse) for key in m.evidence)
    return Study(graph_version=pack.edition, board_version=pack.board_digest,
                 context=context(snap, items, book),
                 selection="指定" if peers else "自动", products=items, competitor_roles=roles,
                 price_volume_analysis=book, selling_point_analysis=_selling(profiles[0], profiles[1:], roles, book),
                 evidence_index={k: proof for p in profiles for k, proof in p.evidence.items() if k in refs})
