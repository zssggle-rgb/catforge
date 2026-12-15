"""Read published directional shopping alternatives. Never infer a reciprocal edge or a rank."""

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from .catalog import Catalog, ProductScope, Record, Text, require, verified_lines
from .semantic import Edition, GraphBinding, load_package


class ChoiceScope(ProductScope):
    period: Text


class ChoiceBinding(GraphBinding):
    upstream: dict[Text, Path]


class Decision(Record):
    kind: Literal["直接", "方案", "场景"]
    task: Text
    required: Text
    preference: Text
    gain: Text
    tradeoff: Text


class Price(Record):
    anchor: Decimal
    peer: Decimal
    difference: Decimal
    in_budget: bool
    note: Text
    sources: tuple[Text, Text]


class Support(Record):
    sku: Text
    model: Text
    evidence_ids: tuple[Text, ...]


class Rationale(Record):
    decision: Decision
    reason: Text
    channel: Text | None = None
    quote: Price | None = None
    limits: tuple[Text, ...]
    route: Text
    anchor: Support
    peer: Support


class Alternative(Record):
    anchor: Text
    peer: Text
    types: tuple[Text, ...]
    confidence: Text
    evidence_id: Text
    review_status: Text
    rationale: Rationale | None = None


@dataclass(frozen=True)
class Choices:
    edition: Edition
    members: frozenset[str]
    edges: dict[tuple[str, str], Alternative]


def _support(source, product):
    require((source["sku"], source["model"]) == (product.sku, product.model), "选购依据型号错误")
    refs = {}
    for item in [source.get("positioning"), *source["priorities"]]:
        if item and item.get("evidence_id"):
            for ref in item["evidence_id"].split(" | "):
                refs[ref] = None
    require(refs, "缺少本款选购依据")
    return Support(sku=product.sku, model=product.model, evidence_ids=tuple(refs))


def _alternative(ev, catalog, edition):
    d = ev["detail"]
    decision = Decision.model_validate(d["decision"])
    kinds = d["types"]
    require(kinds and kinds[0] == decision.kind + "竞品" and len(kinds) <= 2
            and set(kinds[1:]) <= {"升级竞品", "降级竞品"}, "选购关系类型错误")
    left, right = d["anchor"], d["peer"]
    rationale = Rationale(
        decision=decision, reason=d["reason"], channel=d["channel"], quote=d["quote"],
        route=d["route"], limits=d["limits"],
        anchor=_support(d["sources"]["anchor"], catalog.products[left]),
        peer=_support(d["sources"]["peer"], catalog.products[right]),
    )
    return Alternative(
        anchor=left, peer=right, types=kinds, confidence=d["confidence"],
        review_status=ev["review_status"], evidence_id=f"{edition.manifest_sha256}/{left}/{right}",
        rationale=rationale if catalog.grant.evidence else None,
    )


def load_choices(root: Path, binding: ChoiceBinding, scope, catalog: Catalog, watch, check_receipt):
    manifest, edition = load_package(root, binding, scope, watch, check_receipt)
    receipt = json.loads(watch(root / binding.verify))
    expected = scope.model_dump(include={"project_id", "category_code", "period", "snapshot"})
    require(manifest["scope"] == expected and manifest["approval"]["decision"] == "approved"
            and receipt["phase"] == "verify" and binding.graph.endswith("-purchase-competitors"),
            "选购图范围或发布状态不符")
    require(manifest["upstream"] and manifest["upstream"].keys() == binding.upstream.keys(),
            "选购图上游入口缺失")
    for slug, path in binding.upstream.items():
        current = json.loads(watch(root / path))
        require(slug == f"sources/{scope.project_id}-{current['graph']}-current"
                and current["manifest_sha256"] == manifest["upstream"][slug], "选购图上游已切换")
    package = root / binding.package
    hashes = manifest["output_sha256"]
    raw = (package / "review.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == hashes["review.json"], "选购名单摘要不符")
    review = json.loads(raw)
    ids = review["skus"]
    require(ids and ids.keys() == review["lists"].keys() and ids.keys() <= catalog.products.keys()
            and all(catalog.products[s].node == node for s, node in ids.items()), "选购图 SKU 与事实不符")
    found, seen, edges = set(), {sku: set() for sku in ids}, {}
    grant = catalog.grant
    for row in verified_lines(package / "edges.jsonl", hashes["edges.jsonl"]):
        for ev in row["evidence"]:
            if ev["relation"] == "有选购竞品":
                sku = ev["sku"]
                require(sku not in found and row["from"] == ids[sku] and row["to"] == review["lists"][sku],
                        "选购图挂接错误")
                found.add(sku)
            if ev["relation"] != "同次选购竞品":
                continue
            d = ev["detail"]
            a, b = d["anchor"], d["peer"]
            require(a in ids and b in ids and a != b and b not in seen[a]
                    and (row["from"], row["to"]) == (ids[a], ids[b])
                    and all(d[k] == v for k, v in expected.items())
                    and ev["release"] == edition.version and ev["review_status"] == "已批准发布"
                    and ev["approval"] == manifest["approval"]["reference"], "选购图方向、来源或版本不符")
            seen[a].add(b)
            if (a in grant.own and b in grant.competitors) or (b in grant.own and a in grant.competitors):
                edges[a, b] = _alternative(ev, catalog, edition)
    require(found == ids.keys() and len(found) == manifest["counts"]["anchors"] == receipt["verified_anchors"]
            and sum(map(len, seen.values())) == manifest["counts"]["pairs"] == receipt["verified_pairs"]
            and min(map(len, seen.values())) == receipt["minimum"]
            and {s: sorted(peers) for s, peers in seen.items()} == receipt["by_sku"], "选购关系与回执不一致")
    return Choices(edition=edition, members=frozenset(ids), edges=edges)
