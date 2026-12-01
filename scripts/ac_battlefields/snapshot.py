"""Load aligned SKU, audience, demand, claim and channel facts from a reviewed snapshot."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .positioning import Edge, FIELD, SLOTS, Sku, Slot


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_rows(path, key):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    indexed = {r[key]: r for r in rows}
    if not rows or len(indexed) != len(rows) or "" in indexed:
        raise ValueError(f"Missing or duplicate SKU in {path.name}")
    return indexed


def claim_slots(root, manifest):
    by_sku = defaultdict(list)
    period = re.escape(manifest["period"])
    record = re.compile(
        r"^- \[\[sources/ac-claim-"
        + period
        + r"-(ac\d+)-slot(\d+)\]\] (model_point_comparison:\d+:slot\d+) · .+?命中「.*?」 · .+$"
    )
    for slug, expected in sorted(manifest["pages"].items()):
        if not slug.startswith("analysis/ac-claim-evidence-"):
            continue
        path = root / "pages" / (slug + ".md")
        if digest(path) != expected:
            raise ValueError(f"卖点证据页指纹不一致: {slug}")
        body = path.read_text(encoding="utf-8")
        topic = re.search(r'^topic_code: "(.*?)"$', body, re.M)[1]
        name = re.search(r"^# (.+?) · ", body, re.M)[1]
        for line in body.splitlines():
            if line.startswith("- [[sources/"):
                match = record.fullmatch(line)
                if not match:
                    raise ValueError(f"卖点证据行格式错误: {slug}")
                k, n, eid = match.groups()
                by_sku[k.upper()].append((topic, name, int(n), eid))
    if sum(map(len, by_sku.values())) != manifest["counts"]["topic_slots"]:
        raise ValueError("卖点槽位总数不一致")
    return by_sku


def concept_labels(root, manifest, prefix, label_prefix):
    labels = {}
    for slug, expected in manifest["pages"].items():
        if slug.startswith(prefix):
            path = root / "pages" / (slug + ".md")
            if digest(path) != expected:
                raise ValueError(f"概念页指纹不一致: {slug}")
            title = re.search(r'^title: (".*")$', path.read_text(encoding="utf-8"), re.M)
            if not title:
                raise ValueError(f"概念页缺少标题: {slug}")
            labels[label_prefix + slug.removeprefix(prefix)] = json.loads(title[1])
    return labels


def read_edges(path, expected_hash, raw_row):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_hash:
        raise ValueError(f"需求图谱版本不一致: {path}")
    nodes, labels = {}, {}
    current = node = None
    for line in data.decode().splitlines():
        if line.startswith("## "):
            label = line.split(" · ")[-1]
            node = current = None
        elif line.startswith("[[wiki/concepts/ac-demand-"):
            node = line.split("]]", 1)[0].split("ac-demand-", 1)[1]
            labels[node] = label
        elif node and line.startswith("- "):
            fine, level, *_ = line[2:].split(" · ")
            current = (node, fine, level)
            nodes.setdefault(current, set())
        elif current and line.startswith(("  - 归属依据 ", "  - 联合依据 ", "  - 原文 ")):
            for row, slot in FIELD.findall(line):
                if row != raw_row:
                    raise ValueError(f"错行证据 {path}: {row}")
                if not 1 <= int(slot) <= len(SLOTS):
                    raise ValueError(f"越界的来源槽位 {slot}")
                nodes[current].add(int(slot))
    return [Edge(*k, frozenset(v)) for k, v in nodes.items()], labels


@dataclass
class Snapshot:
    products: list[Sku]
    parameters: dict
    supplements: dict
    labels: dict
    source_hashes: dict
    period: str


def read_snapshot(manifest_path: Path, period: str) -> Snapshot:
    config = read_json(manifest_path)
    if config["period"] != period:
        raise ValueError("输入批次与战场画像月份不一致")
    folder = manifest_path.resolve().parent
    files = {k: folder / config[k] for k in ("positioning", "parameters", "trades", "supplements")}
    dirs = {k: folder / config[k] for k in ("audience", "demand", "claims")}
    files.update({k: path / "manifest.json" for k, path in dirs.items()})
    hashes = {k: digest(path) for k, path in files.items()}
    raw = read_rows(files["positioning"], "型号编码")
    parameters = read_rows(files["parameters"], "model_code")
    trades = read_rows(files["trades"], "型号编码")
    au, de, cl = (read_json(files[k]) for k in ("audience", "demand", "claims"))
    if not (period == au["period"] == de["period"] == cl["period"]):
        raise ValueError("图谱月份不一致")
    if (cl["category_code"], cl["project_id"]) != ("AC", "catforge-test"):
        raise ValueError("图谱品类或项目不符")
    if not (
        hashes["positioning"]
        == au["source_file_sha256"]
        == cl["source_sha256"]
        == de["source_file_id"].removeprefix("sha256:")
    ):
        raise ValueError("输入图谱对应不同的定位源文件")
    notes = read_json(files["supplements"])
    if (
        notes["period"] != period
        or notes["positioning_sha256"] != hashes["positioning"]
        or notes["parameters_sha256"] != hashes["parameters"]
    ):
        raise ValueError("补证所属批次或原始数据指纹不符")
    claims = claim_slots(dirs["claims"], cl)
    if (
        not set(raw) == set(parameters) == set(trades) == set(au["skus"])
        or set(claims) - set(raw)
        or set(notes["records"]) - set(raw)
    ):
        raise ValueError("输入源 SKU 范围不一致")
    labels = {k.removeprefix("AC-SEG-"): v["label"] for k, v in au["segments"].items()}
    labels.update(concept_labels(dirs["demand"], de, "wiki/concepts/ac-demand-", ""))
    labels.update(concept_labels(dirs["claims"], cl, "wiki/concepts/ac-claim-topic-", "sell-"))
    products = []
    for key, rec in sorted(raw.items()):
        row = rec["原表行ID"]
        tr, params = trades[key], parameters[key]
        if not row or tr["商详原表行ID"] != row or tr["交易月份"] != period:
            raise ValueError(f"量价月份或商详来源行不一致: {key}")
        note = notes["records"].get(key, {})
        if note and note["model"].upper() != params["model_name"].upper():
            raise ValueError(f"补证型号不一致: {key}")
        missing = {"", "-", "—", "null"}
        watts = int(params["conpacity"]) if params["conpacity"].strip().lower() not in missing else 0
        hp = (
            "未知"
            if note.get("unknown_hp") or watts <= 0
            else (
                "1"
                if watts < 3000
                else "1.5"
                if watts < 4000
                else "2"
                if watts < 6000
                else "3"
                if watts <= 7400
                else "4+"
            )
        )
        offers = {}
        for ch in ("专业电商", "平台电商"):
            units, amount = (
                v if v.strip().lower() not in missing else "" for v in (tr[ch + "销量台"], tr[ch + "销额元"])
            )
            if units or amount:
                if (
                    not units
                    or not amount
                    or not all(Decimal(x).is_finite() and Decimal(x) > 0 for x in (units, amount))
                ):
                    raise ValueError(f"不完整的渠道成交: {key}/{ch}")
                offers[ch] = Decimal(amount) / Decimal(units)
        slug = f"analysis/ac-demand-profile-{period}-{key.lower()}"
        edges, names = read_edges(dirs["demand"] / "pages" / (slug + ".md"), de["pages"][slug], row)
        labels.update(names)
        topics = defaultdict(set)
        for topic, label, n, eid in claims[key]:
            if not 1 <= n <= len(SLOTS) or eid != f"model_point_comparison:{row}:slot{n}":
                raise ValueError(f"卖点槽位与本款原行不一致: {key}")
            labels["sell-" + topic] = label
            topics[n].add(topic)
        slots = [
            Slot(
                n,
                f"model_point_comparison:{row}:slot{n}",
                rec[f + "标题"],
                rec[f + "说明"],
                frozenset(topics[n]),
            )
            for n, f in enumerate(SLOTS, 1)
        ]
        products.append(
            Sku(
                key,
                rec["品牌"] + " " + rec["型号"],
                row,
                note.get("form", params["if_sus"]),
                hp,
                watts,
                offers,
                {v.removeprefix("AC-SEG-") for v in au["skus"][key]},
                edges,
                slots,
                note.get("mixed_claims", False),
            )
        )
    return Snapshot(products, parameters, notes["records"], labels, hashes, period)
