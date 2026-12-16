"""Review a pinned cohort of newly admitted competitors without re-ranking earlier lists."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import TypedDict

from acceptance import require
from own_choices import weekly
from pool_job import review_choices
from run import digest, fingerprint, write_state
from scope import normalized
from tools.sku_competition.alternative_tasks import _air, alternatives
from tools.sku_competition.choices import Choice, _quotes
from tools.sku_competition.coverage import declared_volume, washer_discrepancy
from tools.sku_competition.matching import Product, offer_conflicts
from tools.sku_competition.purchase_fit import positive


class Member(TypedDict):
    sku: str
    model: str
    brand: str
    own: bool
    in_pool: bool
    slots: list[dict]
    row_id: str
    market: str
    attributes: dict


class Cohort(TypedDict):
    scope: dict
    approval_scope: list[str]
    policy: dict
    market: dict
    products: dict[str, Member]
    version: str
    release: str
    source: dict
    weekly: list[dict]
    options: dict


def material(item: Member, data: Cohort):
    market, sku = data["market"], item["sku"]
    fields = item["attributes"]
    spec = " · ".join(str(fields.get(k) or "") for k in market["spec_fields"])
    field = market["capacity_field"]
    raw = {"品牌": item["brand"], "型号": item["model"], "基础市场": item["market"],
           "原始规格": spec, "额定能力原值": fields.get(field)}
    attrs = {"P." + k: dict(raw=v, evidence_id=f"parameter:{sku}:P.{k}") for k, v in fields.items()}
    product = Product(sku, raw, {}, [], "", "", set(), attrs)
    slots = {r["slot"]: dict(r, evidence_id=f"public.model_point_comparison:{item['row_id']}:{r['slot']}")
             for r in item["slots"]}
    require(len(slots) == len(item["slots"]) and slots[1]["description"] and item["brand"] and item["model"]
            and item["market"] in market["cuts"] and (item["own"] is True or item["in_pool"] is True),
            "Unverified material or identity")
    product.positioning = {k: slots[1][k] or "" for k in ("title", "description", "evidence_id")}
    product.cited_slots = {v["evidence_id"]: v["description"] for v in slots.values() if v["description"]}
    product.offer_conflicts = offer_conflicts(product, slots, data["policy"]["offer_scope"])
    category = data["scope"]["category_code"]
    conflict = None
    if category in {"WASHER", "FREEZER", "ELECTRIC_WATER_HEATER", "REFRIGERATOR"}:
        check = washer_discrepancy if category == "WASHER" else declared_volume
        conflict = check(dict(parameters=attrs, source_slots=slots), field)
    return product, conflict


def external(a: Member, b: Member, groups):
    brands = {normalized(a["brand"]), normalized(b["brand"])}
    return (len(brands) == 2 and a["sku"] != b["sku"] and (b["own"] is True or b["in_pool"] is True)
            and not any(brands <= set(map(normalized, group)) for group in groups))


def _side(p, masked):
    # Original quotations in slot order. A slot is not a reviewed priority.
    evidence = [dict(evidence_id=k, description="", question="厂家原文", quote=v)
                for k, v in p.cited_slots.items() if k != p.positioning["evidence_id"]]
    return dict(sku=p.sku, brand=p.row["品牌"], model=p.row["型号"], market=p.row["基础市场"],
                spec=p.row["原始规格"], size=None if masked else p.row["额定能力原值"],
                positioning=p.positioning, priorities=evidence[:6], tasks={})


def _relative(x, y):
    a, b = positive(x), positive(y)
    return abs(a - b) / max(a, b) if a and b else Decimal(1)


def _shortlist(category, a, peers, roster, market, cuts, prices, refs, conflicts):
    results = []
    for b in peers:
        if a.row["基础市场"] != b.row["基础市场"] or a.offer_conflicts or b.offer_conflicts:
            continue
        limits = []
        if category == "AC":
            room = _air(a, b, [])
            if not room:
                continue
            limits.append(room[1])
        masked = a.sku in conflicts or b.sku in conflicts
        quotes = _quotes(a, b, prices, refs, market, cuts)
        if masked:
            limits.append("容量资料冲突，不能依据容量、储量或安装尺寸比较")
        if not quotes:
            limits.append("缺少选购期同渠道成对成交，仅判断用途")
        item = Choice(anchor=_side(a, masked), peer=_side(b, masked), limits=limits,
                      route="容量待核的用途比较" if masked else "同市场选购", prices=quotes,
                      shared_tasks=[], needs=[])
        size = _relative(item["anchor"]["size"], item["peer"]["size"])
        price = min((_relative(q["anchor"], q["peer"]) for q in quotes.values()), default=Decimal(1))
        results.append(((a.row["原始规格"] != b.row["原始规格"], size + price, size, b.sku), item))
    results.sort(key=lambda pair: pair[0])
    # Include the closest same-market own model for review. It has no guaranteed edge.
    own = next((i for i, (_, e) in enumerate(results) if roster[e["peer"]["sku"]]["own"]), None)
    if own is not None and own >= 6:
        results.insert(5, results.pop(own))
    return [item for _, item in results[:12]]


def candidates(data: Cohort):
    market, scope, rows = data["market"], data["scope"], data["products"]
    category = scope["category_code"]
    subjects = sorted(data["approval_scope"])
    require(subjects and len(subjects) == len(set(subjects)) and market["period"] == scope["period"]
            and all(rows[k]["own"] is False and rows[k]["in_pool"] is True for k in subjects)
            and all(k == r["sku"] for k, r in rows.items()), "Wrong subject cohort")
    products, conflicts = {}, {}
    for key, item in rows.items():
        products[key], issue = material(item, data)
        if issue:
            conflicts[key] = issue
    prices, refs = weekly(data["weekly"], rows, market)

    def inputs(k):
        peers = [products[b] for b in sorted(rows) if external(rows[k], rows[b], data["policy"]["brand_groups"])]
        return products[k], peers, market["cuts"][rows[k]["market"]]

    def retrieve(short):
        require(set(short) <= set(subjects), "Supplement outside cohort")
        result = {}
        for k in short:
            a, peers, cuts = inputs(k)
            result[k] = alternatives(category, a, peers, market, cuts, prices, refs, conflicts)
        return result

    offers = {}
    for k in subjects:
        a, peers, cuts = inputs(k)
        offers[k] = _shortlist(category, a, peers, rows, market, cuts, prices, refs, conflicts)
    return offers, retrieve, conflicts


def calculate(data: Cohort, folder: Path, *, review=False):
    offers, retrieve, conflicts = candidates(data)
    folder.mkdir(exist_ok=True, parents=True)
    scope = data["scope"]
    summary = {k: scope[k] for k in ("category_code", "project_id", "snapshot", "period")}
    summary.update(version=data["version"], source_sha256=fingerprint(data), minimum_competitors=3,
                   choice_candidates_sha256=fingerprint(offers))
    write_state(folder / "excel-scope.json", dict(candidates=sorted(data["products"]),
                eligible_anchors=sorted(offers), purchase_decisions=True, measurement_conflicts=conflicts))
    write_state(folder / "acceptance-options.json", data["options"])
    write_state(folder / "选购方案候选.json", offers)
    write_state(folder / "运行摘要.json", summary)
    if not review:
        return {k: len(v) for k, v in offers.items()}
    rows = [dict(category=scope["category_code"], sku=k) for k in offers]
    stamp = review_choices(folder, folder, summary, rows, "decisions", set(), retrieve=retrieve)
    write_state(folder / "review.json", dict(rows=rows, choice_review_sha256=stamp,
                                           summary_sha256=digest(folder / "运行摘要.json")))
    return {r["sku"]: r["choice_pass"] for r in rows}
