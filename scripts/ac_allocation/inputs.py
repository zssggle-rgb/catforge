"""Read and reconcile the source snapshots that back the AC graph."""

import csv
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .positioning import GROUP, classify, shares


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _rows(path, key, expected):
    with path.open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    indexed = {r[key]: r for r in rows}
    if len(indexed) != len(rows) or set(indexed) != expected:
        raise ValueError(f"型号范围或重复记录异常 {path.name}")
    return indexed


@dataclass
class Item:
    key: str
    model: str
    form: str
    hp: str
    units: int
    cents: int
    prior: dict
    evidence: dict
    metrics: dict
    groups: dict

    @property
    def price(self):
        return self.cents / (100 * self.units)


def _whole(value, scale=1):
    n = Decimal(value) * scale
    if not n.is_finite() or n != n.to_integral_value() or n <= 0:
        raise ValueError(f"无效的成交量额 {value}")
    return int(n)


def load_items(graph_path, manifest_path, sources_path, match_receipt_path):
    from .metrics import metrics

    graph, receipt, config = map(read_json, (graph_path, manifest_path, sources_path))
    if digest(graph_path) != receipt["input_sha256"] or (
        graph["project_id"],
        graph["category_code"],
    ) != ("catforge-test", "AC"):
        raise ValueError("图谱指纹、项目或品类不一致")
    period = graph["period"]
    if (
        not period == receipt["period"] == config["period"]
        or receipt["project_id"] != graph["project_id"]
    ):
        raise ValueError("图谱月份或项目不一致")
    saved = {
        (key, slug.rsplit("-", 1)[-1].upper())
        for slug, keys in receipt["members"].items()
        for key in keys
    }
    accepted = {(k, b) for k, r in graph["skus"].items() for b in r["markets"]}
    if accepted != saved or len(accepted) != sum(
        len(r["markets"]) for r in graph["skus"].values()
    ):
        raise ValueError("成员与审核回执不一致")
    files = {
        k: sources_path.parent / config[k]
        for k in ("positioning", "trades", "parameters", "supplements")
    }
    for k, label in (
        ("positioning", "定位"),
        ("trades", "量价"),
        ("parameters", "参数"),
    ):
        if digest(files[k]) != graph["source_hashes"][label]:
            raise ValueError(f"来源指纹不一致 {label}")
    matched = read_json(match_receipt_path)
    if matched["period"] != period or any(
        digest(path) != matched["source_sha256"][k] for k, path in files.items()
    ):
        raise ValueError("输入与全量归属复算回执不一致")
    keys = set(graph["skus"])
    raw, sales, params = [
        _rows(files[k], field, keys)
        for k, field in (
            ("positioning", "型号编码"),
            ("trades", "型号编码"),
            ("parameters", "model_code"),
        )
    ]
    fixes = read_json(files["supplements"])["records"]
    edges = defaultdict(list)
    for edge in graph["evidence"]:
        edges[edge["sku"], edge["market"]].append(edge)
    if set(edges) != accepted:
        raise ValueError("归属和依据不一致")
    items = {}
    for k, s in sorted(graph["skus"].items()):
        row, tx = raw[k], sales[k]
        if tx["交易月份"] != period or row["原表行ID"] != str(s["row"]):
            raise ValueError(f"错月或错款证据 {k}")
        q, amount = _whole(tx["两渠道销量台"]), _whole(tx["两渠道销额元"], 100)
        for col, total, scale in (("销量台", q, 1), ("销额元", amount, 100)):
            observed = [
                tx[ch + col] for ch in ("平台电商", "专业电商") if tx[ch + col].strip()
            ]
            if not observed or sum(Decimal(v) * scale for v in observed) != total:
                raise ValueError(f"{k} 渠道{col}合计不符")
        codes = s["markets"]
        if not codes:
            raise ValueError(f"无已确认战场 {k}")
        mixed = fixes.get(k, {}).get("mixed_claims", False)
        grades = {b: classify(b, row, edges[k, b], mixed, codes) for b in codes}
        for b, grade in grades.items():
            flags = []
            if all("推定" in e["basis"] for e in edges[k, b]):
                flags.append("归属仅有适配推定")
            if mixed:
                flags.append("原商详混款，定位限于经核准补证")
            if b == "S16" and params[k]["fresh_ac"] == "否":
                flags.append("已入新风战场，本款参数登记为否")
            if b == "S17" and params[k]["purification_function"] == "否":
                flags.append("已入净化战场，本款净化参数登记为否")
            grade["flags"] = flags
            grade["membership_sources"] = sorted({e["source"] for e in edges[k, b]})
        prior = shares(codes, grades, amount / (100 * q), graph["profiles"])
        groups = defaultdict(list)
        for b in codes:
            groups[GROUP.get(b, b)].append(b)
        items[k] = Item(
            k,
            s["model"],
            s["form"],
            s["hp"],
            q,
            amount,
            prior,
            grades,
            metrics(params[k], row, mixed),
            dict(groups),
        )
    return graph, items
