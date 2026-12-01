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


def read_entries(path, graph, hashes):
    if not path.is_file():
        raise ValueError(
            "缺少购买理由输入；请用 match_ac_battlefields.py 全量生成 entries.json"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        data.get("entry_contract") != "ac-purchases-v1"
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
    for payload, key in (
        (rows, "purchases_sha256"),
        (catalog, "purchase_profiles_sha256"),
    ):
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
