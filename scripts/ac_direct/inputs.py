"""Versioned, private snapshot inputs. Never join a row on model display name."""

import csv
import gzip
import json
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from ac_allocation.inputs import digest, read_json
from .entries import read_entries
from .profiles import (
    Profile,
    build_profile,
    checked_page,
    claim_grades,
    demand_nodes,
    read_claims,
)


@dataclass
class Product:
    sku: str
    model: str
    brand: str
    form: str
    cooling: Fraction | None
    heating: Fraction | None
    thermal_type: str
    trades: dict[str, tuple[Fraction, Fraction]]
    markets: dict[str, Profile]
    source_row: str


def number(value):
    if value is None or str(value).strip() in {"", "-", "—", "未知"}:
        return None
    value = Decimal(str(value))
    if not value.is_finite() or value < 0:
        raise ValueError(f"invalid nonnegative observation: {value}")
    return Fraction(value)


def indexed(path, column, expected):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    result = {r[column]: r for r in rows}
    if len(result) != len(rows) or result.keys() != expected:
        raise ValueError(f"duplicate or mismatched SKU set: {path.name}")
    return result


def read_trades(row):
    observations = {}
    for channel in ("专业电商", "平台电商"):
        units, amount = (number(row[channel + col]) for col in ("销量台", "销额元"))
        if units and amount:
            observations[channel] = (units, amount / units)
        elif units or amount:
            raise ValueError(
                f"incomplete channel observation: {row['型号编码']} {channel}"
            )
    for col, total in (
        ("两渠道销量台", sum(q for q, _ in observations.values())),
        ("两渠道销额元", sum(q * p for q, p in observations.values())),
    ):
        reported = number(row[col])
        if reported is not None and total != reported:
            raise ValueError(f"channel total mismatch: {row['型号编码']} {col}")
    return observations


def load_snapshot(directory: Path, entries_path=None):
    paths = {
        k: directory / filename
        for k, filename in {
            "graph": "graph.json",
            "参数": "parameters.csv",
            "量价": "trades.csv",
            "定位": "positioning.csv",
            "卖点图谱": "claims/manifest.json",
            "需求图谱": "demand/manifest.json",
            "audience": "audience.json",
            "allocation": "allocation.gz",
        }.items()
    }
    hashes = {k: digest(path) for k, path in paths.items()}
    graph = read_json(paths["graph"])
    period = graph["period"]
    if (graph["project_id"], graph["category_code"]) != ("catforge-test", "AC"):
        raise ValueError("unexpected project/category")
    for k in ("参数", "量价", "定位", "卖点图谱", "需求图谱"):
        if hashes[k] != graph["source_hashes"][k]:
            raise ValueError(f"source fingerprint mismatch: {k}")
    audience, claim, demand = (
        read_json(paths[k]) for k in ("audience", "卖点图谱", "需求图谱")
    )
    with gzip.open(paths["allocation"], "rt", encoding="utf-8") as stream:
        allocation = json.load(stream)
    meta = allocation["meta"]
    # The original reviewed audience manifest is pinned by the battlefield graph.
    # Its later evidence-enriched export additionally binds the claim manifest.
    audience_claim_hash = audience.get("claim_graph_manifest_sha256")
    audience_bound = (
        audience_claim_hash == hashes["卖点图谱"]
        if audience_claim_hash is not None
        else hashes["audience"] == graph["source_hashes"].get("客群图谱")
    )
    if (
        any(m["period"] != period for m in (audience, claim, demand, meta))
        or meta["graph_sha256"] != hashes["graph"]
        or (meta["category_code"], meta["project_id"])
        != (graph["category_code"], graph["project_id"])
        or not audience_bound
        or audience["source_file_sha256"] != hashes["定位"]
        or demand["source_file_id"] != "sha256:" + hashes["定位"]
        or claim["source_sha256"] != hashes["定位"]
    ):
        raise ValueError("source versions or graph binding disagree")
    keys = graph["skus"].keys()
    entries_path = entries_path or directory / "entries.json"
    admitted_channels = {}
    entries, catalog = read_entries(entries_path, graph, hashes, admitted_channels)
    hashes["entries"] = digest(entries_path)
    if set(allocation["skus"]) != keys or set(audience["skus"]) != keys:
        raise ValueError("incomplete audience or allocation snapshot")
    raw = indexed(paths["定位"], "型号编码", keys)
    params = indexed(paths["参数"], "model_code", keys)
    tx = indexed(paths["量价"], "型号编码", keys)
    claims = read_claims(
        paths["卖点图谱"].parent,
        claim,
        period,
        {k: r["原表行ID"] for k, r in raw.items()},
    )
    products = {}
    for k in sorted(keys):
        graph_row, p, sale, source = graph["skus"][k], params[k], tx[k], raw[k]
        alloc = allocation["skus"][k]["markets"]
        if (
            set(alloc) != set(graph_row["markets"])
            or sale["交易月份"] != period
            or str(graph_row["row"]) != source["原表行ID"]
        ):
            raise ValueError(f"membership, period or row mismatch: {k}")
        slug = f"analysis/ac-demand-profile-{period}-{k.lower()}"
        nodes = demand_nodes(checked_page(paths["需求图谱"].parent, demand, slug))
        grades_by_source = {}
        grades = claim_grades(
            source, claims[k], nodes, "S19" in entries[k], grades_by_source
        )
        segments = {
            code.removeprefix("AC-SEG-").lower() for code in audience["skus"][k]
        }
        profiles = {
            w: build_profile(
                catalog[w]["dimensions"],
                nodes,
                segments,
                grades,
                alloc.get(w),
                reasons,
                grades_by_source,
            )
            for w, reasons in entries[k].items()
        }
        for w, profile in profiles.items():
            if (k, w) in admitted_channels:
                profile.admitted_channels = tuple(sorted(admitted_channels[k, w]))
        if entries[k].keys() != alloc.keys():
            for profile in profiles.values():
                profile.units = None
                profile.flags = [*profile.flags, "战场归属已变，成交分配待更新"]
        products[k] = Product(
            k,
            sale["标准型号"],
            sale["参数表品牌原值"],
            sale["形态"],
            number(p["conpacity"]) or None,
            number(p["hot_value"]) or None,
            p["temperature"],
            read_trades(sale),
            profiles,
            source["原表行ID"],
        )
    for w in graph["profiles"]:
        profiles = [
            p.markets[w]
            for p in products.values()
            if w in p.markets and p.markets[w].units is not None
        ]
        counts = Counter(p.units for p in profiles)
        less, values = 0, {}
        for units, ties in sorted(counts.items()):
            values[units] = (
                10 * (less + (ties - 1) / 2) / (len(profiles) - 1)
                if len(profiles) > 1
                else 0
            )
            less += ties
        for p in profiles:
            p.volume_points = values[p.units]
    return products, {
        "project_id": graph["project_id"],
        "category_code": graph["category_code"],
        "period": period,
        "version": graph["version"],
        "source_sha256": hashes,
        "markets": {w: r["name"] for w, r in catalog.items()},
    }
