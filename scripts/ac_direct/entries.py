"""Consume the battlefield matcher's versioned admission decisions verbatim."""

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class PurchaseEvidence:
    code: str
    label: str
    prominence: str
    source: str
    quote: str
    tasks: tuple[str, ...]
    topics: tuple[str, ...]
    graph_hits: dict | None = None


def validate_fit(profile, row, decision, raw_row):
    fit = row["fit"]
    policy = profile["fit_policy"]
    num, den = policy["minimum_fraction"]
    if (
        not fit["passed"]
        or not fit["core"]
        or decision.get("fit") != fit
        or (policy["required_any"] and not fit["anchors"])
        or set(fit["accepted"]) != {p["code"] for p in row["purchases"]}
    ):
        raise ValueError("画像入场结果或渠道证据不一致")
    source = re.compile(
        rf"model_point_comparison:{re.escape(str(raw_row))}:slot[1-9]\d*"
    )
    for item in row["purchases"]:
        code = item["code"]
        scope = profile["directions"][code]
        hits = item["graph_hits"]
        weights = policy["weights"]
        possible = sum(weights[k] for k, nodes in scope.items() if nodes)
        points = sum(weights[k] for k, nodes in hits.items() if nodes)
        if (
            set(hits) != {k for k, nodes in scope.items() if nodes}
            or any(set(nodes) - set(scope[k]) for k, nodes in hits.items())
            or any(
                not refs or any(not source.fullmatch(ref) for ref in refs)
                for nodes in hits.values()
                for refs in nodes.values()
            )
            or [points, possible] != fit["scores"][code][:2]
            or points * den < possible * num
        ):
            raise ValueError(f"画像图谱节点、来源或得分无效: {code}")


def read_entries(path, graph, hashes, admitted_channels=None):
    if not path.is_file():
        raise ValueError(
            "缺少购买理由输入；请用 match_ac_battlefields.py 全量生成 entries.json"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        data.get("entry_contract") not in {"ac-purchases-v1", "ac-graph-fit-v1"}
        or any(data[k] != graph[k] for k in ("project_id", "category_code", "period"))
        or data["skus"].keys() != graph["skus"].keys()
    ):
        raise ValueError("购买理由批次、合同或 SKU 范围不符")
    for source, name in (
        ("positioning", "定位"),
        ("parameters", "参数"),
        ("trades", "量价"),
        ("demand", "需求图谱"),
        ("claims", "卖点图谱"),
        ("audience", "audience"),
    ):
        if data["source_sha256"].get(source) != hashes[name]:
            raise ValueError(f"入场与竞品输入指纹不一致: {source}")
    rows = data["evidence"]
    catalog = data["purchase_profiles"]
    if catalog.keys() != graph["profiles"].keys():
        raise ValueError("战场画像范围不一致")
    is_fit = data["entry_contract"] == "ac-graph-fit-v1"
    checks = [
        (rows, "purchases_sha256"),
        (catalog, "purchase_profiles_sha256"),
    ]
    if is_fit:
        checks.append((data["skus"], "decisions_sha256"))
    for payload, key in checks:
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
        if hashlib.sha256(encoded).hexdigest() != data["receipt"][key]:
            raise ValueError("购买理由或画像指纹不一致")
    entries = defaultdict(dict)
    seen = set()
    for row in rows:
        sku, market, channel = (row[k] for k in ("sku", "market", "channel"))
        key = (sku, market, channel)
        if (
            key in seen
            or sku not in graph["skus"]
            or market not in graph["profiles"]
            or channel not in ("专业电商", "平台电商")
            or not row["purchases"]
        ):
            raise ValueError(f"重复、未知或空的购买理由: {key}")
        seen.add(key)
        target = entries[sku].setdefault(market, {})
        if is_fit:
            if admitted_channels is not None:
                admitted_channels.setdefault((sku, market), set()).add(channel)
            validate_fit(
                catalog[market],
                row,
                data["skus"][sku]["channel_decisions"][channel][market],
                graph["skus"][sku]["row"],
            )
        for item in row["purchases"]:
            if not all(item[k] for k in ("code", "label", "quote", "source")) or item[
                "prominence"
            ] not in ("主打", "兼顾"):
                raise ValueError(f"购买理由缺少证据: {key}")
            if catalog[market]["reasons"].get(item["code"]) != item["label"]:
                raise ValueError(f"入场理由与本场画像不一致: {key}")
            if any(
                s != str(graph["skus"][sku]["row"])
                for s in re.findall(
                    r"model_point_comparison:(\d+):slot", item["source"]
                )
            ):
                raise ValueError(f"入场理由引用其他 SKU 原文: {key}")
            proof = PurchaseEvidence(
                **{
                    **item,
                    "tasks": tuple(item["tasks"]),
                    "topics": tuple(item["topics"]),
                }
            )
            proofs = target.setdefault(proof.code, [])
            if proof not in proofs:
                proofs.append(proof)
    expected = {
        (s, w, ch)
        for s, r in data["skus"].items()
        for ch, decisions in r["channel_decisions"].items()
        for w, item in decisions.items()
        if item["status"] == "入围"
    }
    if seen != expected or any(
        set(r["markets"]) != entries[s].keys() for s, r in data["skus"].items()
    ):
        raise ValueError("逐渠道入场结果与购买理由不一致")
    return entries, catalog
