"""Check every directional row and reconcile the exported shortlists to source facts."""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from ac_allocation.inputs import digest, read_json
from ac_direct.engine import Rules
from ac_direct.entries import read_entries


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_table(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def verify(inputs, batch, rules_path, entries_path=None):
    manifest = read_json(batch / "manifest.json")
    rules = Rules.parse(read_json(rules_path))
    check(digest(rules_path) == manifest["rules_sha256"], "different rule file")
    for key, file in (
        ("graph", "graph.json"),
        ("量价", "trades.csv"),
        ("参数", "parameters.csv"),
    ):
        check(
            digest(inputs / file) == manifest["source_sha256"][key],
            f"different audit source {key}",
        )
    graph = read_json(inputs / "graph.json")
    entries_path = entries_path or inputs / "entries.json"
    check(
        digest(entries_path) == manifest["source_sha256"]["entries"],
        "different purchase receipt",
    )
    admitted_channels = {}
    entries, _ = read_entries(entries_path, graph, manifest["source_sha256"], admitted_channels)
    market = {r["型号编码"]: r for r in read_table(inputs / "trades.csv")}
    param = {r["model_code"]: r for r in read_table(inputs / "parameters.csv")}
    results = read_json(batch / "竞品名单.json")
    members = {s: set(entries[s]) for s in graph["skus"]}
    expected = {
        (a, w, b)
        for a in results
        for b in members
        if a != b
        and (
            not market[a]["参数表品牌原值"]
            or market[a]["参数表品牌原值"] != market[b]["参数表品牌原值"]
        )
        for w in members[a] & members[b]
    }
    total = len(expected)
    by_market = defaultdict(Counter)
    groups = defaultdict(dict)
    states = Counter()
    with gzip.open(
        batch / "逐对筛选.tsv.gz", "rt", encoding="utf-8", newline=""
    ) as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            a, w, b = (row[k] for k in ("目标", "战场", "对手"))
            key = (a, w, b)
            check(key in expected, f"duplicate or outside source pool: {key}")
            expected.remove(key)
            status = row["状态"]
            states[status] += 1
            by_market[w][status] += 1
            if status != "通过":
                if status == "同场观察":
                    why = json.loads(row["证据"])
                    check(
                        set(why["target_purchases"]) == entries[a][w].keys()
                        and set(why["peer_purchases"]) == entries[b][w].keys()
                        and not (entries[a][w].keys() & entries[b][w].keys()),
                        f"other reasons: {key}",
                    )
                check(
                    status in ("排除", "待核", "同场观察")
                    and row["原因"]
                    and not row["名次"]
                    and not row["可算分"],
                    f"bad nonpass: {key}",
                )
                continue
            ma, mb = market[a], market[b]
            check(ma["形态"] == mb["形态"] and ma["形态"], f"form: {key}")
            ca, cb = (Decimal(param[s]["conpacity"]) for s in (a, b))
            check(
                abs(cb / ca - 1) <= Decimal(str(float(rules.cooling))),
                f"capacity: {key}",
            )
            check(
                (param[a]["temperature"], param[b]["temperature"]) != ("冷暖", "单冷"),
                f"lost heating: {key}",
            )
            sums = [Decimal(0), Decimal(0)]
            weight = Decimal(0)
            for ch in ("专业电商", "平台电商"):
                if (a, w) in admitted_channels and (
                    ch not in admitted_channels[a, w] or ch not in admitted_channels[b, w]
                ):
                    check(ch not in row["渠道"].split(","), f"price outside market channel: {key}")
                    continue
                volumes = [Decimal(m[ch + "销量台"] or 0) for m in (ma, mb)]
                n = min(volumes)
                if n:
                    weight += n
                    for i, m in enumerate((ma, mb)):
                        sums[i] += n * Decimal(m[ch + "销额元"]) / volumes[i]
            check(
                weight > 0
                and abs(sums[1] / sums[0] - 1) <= Decimal(str(float(rules.price))),
                f"price gate: {key}",
            )
            for value, k in zip(sums, ("目标可比价", "对手可比价")):
                check(
                    abs(value / weight - Decimal(row[k])) < Decimal(".000001"),
                    f"price basis: {key}",
                )
            scores = json.loads(row["分项"])
            evidence = json.loads(row["证据"])
            score = float(row["可算分"])
            shared = entries[a][w].keys() & entries[b][w].keys()
            check(
                shared and shared == evidence["purchase_matches"].keys(),
                f"purchase reasons: {key}",
            )
            for code, match in evidence["purchase_matches"].items():
                for role, sku in (("target", a), ("peer", b)):
                    expected_proofs = [
                        [p.source, p.quote, p.prominence] for p in entries[sku][w][code]
                    ]
                    check(
                        match[role] == expected_proofs,
                        f"untraceable purchase: {key}/{code}",
                    )
            task_sets = [
                {t for c in shared for p in entries[s][w][c] for t in p.tasks}
                for s in (a, b)
            ]
            check(
                set(evidence["tasks"]) == set.intersection(*task_sets),
                f"out-of-scope task: {key}",
            )
            check(
                (scores["任务"] is None) == (not all(task_sets)),
                f"unknown task score: {key}",
            )
            check(
                scores["份额趋势"] is None
                and abs(sum(v for v in scores.values() if v is not None) - score)
                < 1e-6,
                f"score: {key}",
            )
            check(
                0 <= score <= 100 - float(row["未知分"]) + 1e-6, f"score bounds: {key}"
            )
            groups[a, w][b] = (int(row["名次"]), score)
    check(not expected, f"missing directed market rows: {len(expected)}")
    for a, sku in results.items():
        check(set(sku["markets"]) == members[a], f"missing battlefield: {a}")
        core, passed = defaultdict(set), set()
        for w, local in sku["markets"].items():
            g = groups[a, w]
            ordered = sorted(g, key=lambda s: g[s][0])
            check(
                [g[s][0] for s in ordered] == list(range(1, len(g) + 1)),
                f"ranks: {a}/{w}",
            )
            check(
                all(g[x][1] + 1e-6 >= g[y][1] for x, y in zip(ordered, ordered[1:])),
                f"order: {a}/{w}",
            )
            check(
                ordered == local["passed"] and ordered[: rules.top] == local["core"],
                f"local list: {a}/{w}",
            )
            passed.update(ordered)
            for b in local["core"]:
                core[b].add(w)
        check(
            passed == set(sku["passed"])
            and core == {b: set(ws) for b, ws in sku["core"].items()},
            f"merge: {a}",
        )
    check(
        dict(states) == manifest["states"]
        and total == manifest["pair_rows"]
        and len(results) == manifest["targets"],
        "summary disagrees with detail",
    )
    pairs = {(a, b) for a, w in groups for b in groups[a, w]}
    reverse = sum((b, a) in pairs for a, b in pairs)
    return {
        "checked_targets": len(results),
        "checked_rows": total,
        "passed_directed_pairs": len(pairs),
        "reciprocal_directions": reverse,
        "one_way_directions": len(pairs) - reverse,
        "market_rows": dict(sorted(by_market.items())),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--entries", type=Path)
    parser.add_argument(
        "--rules", type=Path, default=Path(__file__).parent / "ac_direct" / "rules.json"
    )
    args = parser.parse_args()
    print(
        json.dumps(
            verify(args.inputs, args.batch, args.rules, args.entries),
            ensure_ascii=False,
            indent=2,
        )
    )
