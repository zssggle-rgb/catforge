"""Incremental purchase review for own-only subjects in a frozen GTM release."""
import json
from decimal import Decimal
from pathlib import Path

from acceptance import read, require
from pool_job import carried_rejections, review_choices
from run import digest, fingerprint, write_state
from scope import normalized
from tools.sku_competition import choices
from tools.sku_competition.alternative_tasks import alternatives
from tools.sku_competition.competition import cutpoints, load
from tools.sku_competition.coverage import declared_volume, washer_discrepancy
from tools.sku_competition.matching import Product, offer_conflicts


def freeze(bundle, directory, source_rows):
    """Pin a live read-only release to its approved choice graph and verified metric edition."""
    base = bundle.resolve(strict=True)
    release = read(base / "release.json")
    code = release["scope"]["category_code"]
    choice = base / "choice"
    manifest = read(choice / "manifest.json")
    review = choice / "review.json"
    metrics = read(base / "metric-weekly.json")
    edition = metrics["edition"]
    cert = read(directory / "verified.json")
    require(release["mode"] == "choices" and manifest["approval"]["decision"] == "approved"
            and release["choices"]["manifest_sha256"] == fingerprint(manifest)
            and manifest["output_sha256"]["review.json"] == digest(review)
            and release["metric_weekly_sha256"] == digest(base / "metric-weekly.json")
            and cert["status"] == "verified" and cert["category_code"] == code
            and cert["event"] == read(directory / "current.json")["event"]
            and edition["release_sha256"] == digest(directory / "verified.json")
            and all(edition[k] == cert[k] for k in ("version", "input_sha256", "weeks")),
            "选购图、指标图或授权版本不符")
    selected = set(release.get("supplemental_own", []))
    require(selected == source_rows.keys(), "厂家补充范围不符")
    profiles = {}
    if selected:
        path = cert["publication"]["metrics"] + "/nodes.jsonl"
        require(digest(directory / path) == cert["files"][path], "本品画像文件已变更")
        with (directory / path).open(encoding="utf-8") as stream:
            for node in map(json.loads, stream):
                sku = node["data"].get("sku")
                if sku in selected and node["id"] == "profile:" + sku:
                    require(sku not in profiles, "存在重复画像")
                    profiles[sku] = dict(profile=node["data"], source=source_rows[sku])
    require(selected == profiles.keys() and bundle.resolve(strict=True) == base, "补充画像缺失或当前入口已变更")
    return dict(scope=release["scope"], release_sha256=digest(base / "release.json"),
                metric_sha256=release["metric_weekly_sha256"], choice_sha256=digest(review),
                archive=sorted(read(review)["skus"]), grant=release["grant"], profiles=profiles, metrics=metrics)


def partition(data):
    roster = {row["model_code"]: row for row in data["metrics"]["roster"]}
    own, peers = (set(data["grant"][k]) for k in ("own", "competitors"))
    previous = set(data["archive"])
    subjects = own - previous
    require(subjects and peers and len(roster) == len(data["metrics"]["roster"]) and roster.keys() == own | peers
            and not own & peers and previous == {k for k, r in roster.items() if r["in_pool"] is True}
            and own == {k for k, r in roster.items() if r["own"] is True}
            and all(roster[k]["own"] is False and k in previous for k in peers)
            and all(roster[k]["in_pool"] is False for k in subjects)
            and data["profiles"].keys() <= subjects, "本品增量与已授权机型池不符")
    return roster, sorted(subjects), sorted(peers)


def weekly(nodes, roster, market):
    prices, refs, seen = {}, {}, set()
    for entry in nodes:
        row = entry["data"]
        key = row["model_code"], row["channel"]
        if row["period_label"] != market["period"] or key[1] not in market["channels"]:
            continue
        require(key[0] in roster and key not in seen and entry["id"], "同周同渠道成交重复或越界")
        seen.add(key)
        if (Decimal(row["quantity_units"]) > 0 and row["average_price_cny"] is not None
                and Decimal(row["average_price_cny"]) > 0):
            prices[key] = Decimal(row["average_price_cny"])
            refs[key] = entry["id"]
    return prices, refs


def manufacturer(sku, row, record, market, cfg):
    """Only used for bilateral cited task review. Never create approved semantic features."""
    src, profile = record["source"], record["profile"]
    require(sku == src["model_code"] == profile["sku"] and src["id"] == int(profile["row_id"])
            and src["data_period"] == profile["period"] and src["brand"] == row["brand_name"]
            and src["model_name"] == row["model_name"] and profile["claims"], "厂家原文身份不符")
    attrs = profile["attributes"]
    spec = [attrs[k] for k in market["spec_fields"]]
    names = [item["name"] for item in market["base_markets"] if spec in item["specs"]]
    require(len(names) == 1, "补充本品基础市场无法确认")
    raw = {"品牌": src["brand"], "型号": src["model_name"], "基础市场": names[0],
           "原始规格": " · ".join(spec), "额定能力原值": attrs.get(market["capacity_field"])}
    product = Product(sku, raw, {}, [], "", "", set(), {"P."+k: {"raw": v} for k, v in attrs.items()})
    slots = [dict(slot=i, title=src[f"slot{i}_title"], description=src[f"slot{i}_desc"]) for i in range(1, 4)]
    slots.extend(profile["claims"])
    sources = {s["slot"]: dict(s, evidence_id=f"public.model_point_comparison:{src['id']}:{s['slot']}")
               for s in slots}
    require(len(sources) == len(slots) and sources[1]["description"], "厂家证据缺失或重复")
    product.positioning = {k: sources[1][k] for k in ("title", "description", "evidence_id")}
    product.cited_slots = {s["evidence_id"]: s["description"] for s in sources.values() if s["description"]}
    product.offer_conflicts = offer_conflicts(product, sources, cfg.get("offer_scope", []))
    return product


def rank_hints(work, item, scope, subjects, peers):
    """Use only rank order for retrieval. No old price or verdict is evidence for the new edges."""
    hints = {k: {} for k in subjects}
    for receipt in sorted(work.glob("competitor-brand-*-verify.json")):
        verify = read(receipt)
        if "package" not in verify:
            continue  # Legacy receipts carry no retrievable ranking.
        package = Path(verify["package"])
        manifest = read(package / "manifest.json")
        edges = package / "edges.jsonl"
        require(verify["status"] == "verified" and verify["brain_id"] == item["brain_id"]
                and verify["manifest_sha256"] == fingerprint(manifest)
                and digest(edges) == manifest["output_sha256"]["edges.jsonl"]
                and all(manifest["scope"][k] == scope[k] for k in ("category_code", "period", "snapshot", "project_id")),
                "选购召回的原榜依据不符")
        with edges.open(encoding="utf-8") as stream:
            for edge in map(json.loads, stream):
                if edge["name"] != "SKU竞品榜关联":
                    continue
                for evidence in edge["evidence"]:
                    if evidence.get("relation") != "入选本款竞品榜":
                        continue
                    detail = evidence["detail"]
                    sku, peer = detail["本品SKU"], detail["候选SKU"]
                    if sku in hints and peer in peers:
                        hints[sku][peer] = int(detail["名次"])
    return hints


def prepare(code, item, data, folder):
    roster, subjects, peer_ids = partition(data)
    work, config, binding = (Path(item[k]) for k in ("work", "config", "binding"))
    require(digest(config) == item["config_sha256"] and digest(binding) == item["binding_sha256"],
            "登记的上游输入发生变化")
    template = read(binding)
    for key in set(template) - {"brand", "reviews", "pool_recheck", "compact_audits"}:
        if template[key]:
            template[key] = str((binding.parent / template[key]).resolve())
    for key in template["reviews"]:
        if key != "approved_battlefields_sha256":
            template["reviews"][key] = str((binding.parent / template["reviews"][key]).resolve())
    frozen = folder / "binding.json"
    write_state(frozen, dict(template, pool_recheck=True, output=str(folder)))
    _, _, cfg, market, products, _, _, _, _, _, _, snapshot, hashes, *_ = load(config, frozen)
    scope = data["scope"]
    require(code == cfg["category_code"] == scope["category_code"] and snapshot == item["snapshot"] == scope["snapshot"]
            and scope["project_id"] == cfg["project_id"] == item["project_id"]
            and market["period"] == scope["period"] and market["period"] in data["metrics"]["edition"]["weeks"],
            "分析图与选购图范围不一致")
    require(set(roster) - products.keys() == data["profiles"].keys(), "上游主体缺失或重叠")
    for k, record in data["profiles"].items():
        products[k] = manufacturer(k, roster[k], record, market, cfg)
    family = {normalized(products[k].row["品牌"]) for k in data["grant"]["own"]}
    for group in cfg["brand_groups"]:
        brands = set(map(normalized, group))
        if family & brands:
            family.update(brands)
    require(all(normalized(products[k].row["品牌"]) not in family for k in peer_ids), "同组品牌进入对手池")
    conflicts = {}
    for k, row in roster.items():
        product = products[k]
        require(normalized(product.row["型号"]) == normalized(row["model_name"]) and product.positioning,
                f"{k} 型号或定位证据不符")
        if k not in data["profiles"] and code in {"FREEZER", "REFRIGERATOR", "ELECTRIC_WATER_HEATER", "WASHER"}:
            doc = read(Path(template["profiles"]) / k / "五维分析.json")
            check = washer_discrepancy if code == "WASHER" else declared_volume
            if issue := check(doc, market["capacity_field"]):
                conflicts[k] = issue
    inventory = read(work / "inventory.json")["products"]
    require(all(normalized(roster[k]["brand_name"]) in {normalized(inventory[k]["brand"]),
                normalized(inventory[k].get("sub_brand"))} for k in roster.keys() - data["profiles"].keys()),
            "品牌与主体或子品牌不符")
    rejected = carried_rejections(item, code, inventory, set(roster) & inventory.keys())
    hints = rank_hints(work, item, scope, subjects, set(peer_ids) - conflicts.keys())
    prices, refs = weekly(data["metrics"]["nodes"], roster, market)
    cuts = {}
    for name in {products[k].row["基础市场"] for k in subjects}:
        members = sorted(k for k in roster if products[k].row["基础市场"] == name)
        cuts[name] = cutpoints([[float(prices[k, ch]) for k in members if (k, ch) in prices]
                                for ch in market["channels"]], market)
    groups, needs = (read(Path(choices.__file__).with_name(name)).get(code, default)
                     for name, default in (("choice_groups.json", []), ("choice_needs.json", {})))

    def inputs(k):
        a = products[k]
        denied = rejected.get(a.row["品牌"], {}).get(k, {})
        peers = [products[p] for p in peer_ids if p not in denied]
        return a, peers, cuts[a.row["基础市场"]]

    def retrieve(short):
        require(set(short) <= set(subjects), "补查主体不在本批")
        result = {}
        for k in short:
            a, peers, bands = inputs(k)
            result[k] = alternatives(code, a, peers, market, bands, prices, refs, conflicts)
        return result

    offers = {}
    for k in subjects:
        a, peers, bands = inputs(k)
        offers[k] = [] if k in data["profiles"] else choices.shortlist(
            a, peers, groups, needs, market, bands, prices, refs, conflicts, set(),
            limit=12, ranked=hints[k], room=code == "AC")
    options = read(Path(item.get("acceptance_options", work / "acceptance-options.json")))
    summary = dict(category_code=code, project_id=item["project_id"], version=data["metrics"]["edition"]["version"],
                   snapshot=snapshot, period=market["period"], minimum_competitors=3,
                   source_sha256=fingerprint(data), hints_sha256=fingerprint(hints),
                   input_hashes=hashes, choice_candidates_sha256=fingerprint(offers))
    write_state(folder / "excel-scope.json", dict(candidates=peer_ids, eligible_anchors=subjects,
                purchase_decisions=True, measurement_conflicts=conflicts))
    write_state(folder / "acceptance-options.json", {k: options[k] for k in ("model", "workers")})
    write_state(folder / "选购方案候选.json", offers)
    write_state(folder / "运行摘要.json", summary)
    return summary, offers, retrieve


def calculate(code, item, data, folder, *, review=False):
    folder.mkdir(exist_ok=True, parents=True)
    summary, offers, retrieve = prepare(code, item, data, folder)
    rows = [dict(category=code, sku=sku) for sku in offers]
    if not review:
        return {k: len(v) for k, v in offers.items()}
    receipt = review_choices(folder, folder, summary, rows, "decisions", set(), retrieve=retrieve)
    write_state(folder / "review.json", dict(rows=rows, choice_review_sha256=receipt,
                                           summary_sha256=digest(folder / "运行摘要.json")))
    return {r["sku"]: r["choice_pass"] for r in rows}
