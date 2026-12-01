"""Batch results: stable ordered lists and one trace for every external shared-market pair."""

import csv
import gzip
import io
import json
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .engine import compare_price, evaluate


@contextmanager
def compressed(path):
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as binary,
    ):
        with io.TextIOWrapper(binary, encoding="utf-8", newline="") as stream:
            yield stream


def tsv(stream, headers):
    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    writer.writerow(headers.split())
    return writer


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def money(value):
    return round(float(value), 6) if value is not None else ""


def dump_profiles(products, dest):
    with compressed(dest / "evidence.jsonl.gz") as stream:
        for sku, p in products.items():
            for market, profile in sorted(p.markets.items()):
                row = asdict(profile)
                for key in ("tasks", "audiences", "scenes", "concerns"):
                    row[key] = sorted(row[key])
                row.update(
                    sku=sku,
                    market=market,
                    raw_row_id=p.source_row,
                    model=p.model,
                    brand=p.brand,
                    form=p.form,
                    cooling=money(p.cooling),
                    heating=money(p.heating),
                    thermal_type=p.thermal_type,
                    channel_units_prices={
                        k: [money(q), money(v)] for k, (q, v) in p.trades.items()
                    },
                )
                stream.write(dumps(row) + "\n")


def batch(products, metadata, rules, dest: Path, targets=None):
    dest.mkdir(parents=True, exist_ok=True)
    target_ids = sorted(products if targets is None else targets)
    members = defaultdict(list)
    for p in products.values():
        for market in p.markets:
            members[market].append(p)
    dump_profiles(products, dest)
    result = {}
    reasons, states, issues = Counter(), Counter(), Counter()
    edge_rows = 0
    with (
        (dest / "逐款竞品.tsv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as targets_file,
        (dest / "战场名单.tsv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as markets_file,
        (dest / "待复核.tsv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as review_file,
        compressed(dest / "逐对筛选.tsv.gz") as pair_file,
    ):
        target_table = tsv(
            targets_file, "目标 品牌 型号 战场数 外部去重 通过去重 核心去重 核心SKU"
        )
        market_table = tsv(
            markets_file, "目标 战场 外部 通过 待核 同场观察 核心与可算分"
        )
        audit = tsv(review_file, "目标 战场 对手 类型 说明")
        pairs = tsv(
            pair_file,
            "目标 战场 对手 状态 原因 名次 可算分 未知分 目标可比价 对手可比价 价差率 渠道 分项 证据",
        )

        def flag(s, w, k, kind, details):
            issues[kind] += 1
            audit.writerow([s, w, k, kind, details])

        for sku in target_ids:
            a = products[sku]
            candidates, passed, core = set(), set(), defaultdict(list)
            details = {}
            prices = {}
            for w in sorted(a.markets):
                decisions = {}
                for b in members[w]:
                    if b.sku == sku or (a.brand and a.brand == b.brand):
                        continue
                    candidates.add(b.sku)
                    if b.sku not in prices:
                        prices[b.sku] = compare_price(a, b)
                    decisions[b.sku] = evaluate(a, b, w, prices[b.sku], rules)
                ranked = sorted(
                    (s for s, d in decisions.items() if d.status == "通过"),
                    key=lambda s: (-decisions[s].known, decisions[s].missing, s),
                )
                leaders = ranked[: rules.top]
                for i, s in enumerate(ranked, 1):
                    decisions[s].rank = i
                    passed.add(s)
                    if i <= rules.top:
                        core[s].append(w)
                for s, d in sorted(decisions.items()):
                    px = prices[s]
                    states[d.status] += 1
                    if d.reason:
                        reasons[d.reason] += 1
                    edge_rows += 1
                    pairs.writerow(
                        [
                            sku,
                            w,
                            s,
                            d.status,
                            d.reason,
                            d.rank or "",
                            round(d.known, 6) if d.rank else "",
                            d.missing if d.rank else "",
                            money(px.target) if px else "",
                            money(px.peer) if px else "",
                            money(px.delta) if px else "",
                            ",".join(px.channels) if px else "",
                            dumps(d.points) if d.rank else "",
                            dumps(d.evidence) if d.evidence else "",
                        ]
                    )
                    if d.status == "待核":
                        flag(sku, w, s, "证据待核", d.reason)
                    if d.rank and d.rank <= rules.top and d.missing > 10:
                        flag(sku, w, s, "核心分项缺失", str(d.missing))
                    if d.rank and d.rank <= rules.top:
                        support = sum(
                            min(a.trades[ch][0], products[s].trades[ch][0])
                            for ch in px.channels
                        )
                        if support <= 2:
                            flag(sku, w, s, "核心可比价格仅1至2台支撑", str(support))
                    if (
                        d.rank
                        and d.rank <= rules.top
                        and abs(float(px.delta)) >= float(rules.price) * 0.92
                    ):
                        flag(sku, w, s, "核心接近价格边界", f"{float(px.delta):+.2%}")
                    if (
                        d.rank
                        and d.rank <= rules.top
                        and (a.markets[w].flags or products[s].markets[w].flags)
                    ):
                        flag(
                            sku,
                            w,
                            s,
                            "入场证据需解读",
                            "；".join(
                                a.markets[w].flags + products[s].markets[w].flags
                            ),
                        )
                if not ranked:
                    flag(
                        sku,
                        w,
                        "",
                        "本场无直接候选",
                        dumps(dict(Counter(d.reason for d in decisions.values()))),
                    )
                if len(ranked) > rules.top:
                    margin = (
                        decisions[leaders[-1]].known
                        - decisions[ranked[rules.top]].known
                    )
                    if margin < 1:
                        flag(
                            sku,
                            w,
                            ranked[rules.top],
                            "核心边界分差不足1分",
                            f"{margin:.3f}",
                        )
                details[w] = {
                    "pool": len(decisions),
                    "passed": ranked,
                    "core": leaders,
                    "review": sum(d.status == "待核" for d in decisions.values()),
                    "other_reasons": sorted(
                        s for s, d in decisions.items() if d.status == "同场观察"
                    ),
                }
                market_table.writerow(
                    [
                        sku,
                        w,
                        len(decisions),
                        len(ranked),
                        details[w]["review"],
                        len(details[w]["other_reasons"]),
                        "、".join(f"{s}({decisions[s].known:.2f})" for s in leaders),
                    ]
                )
            ordered = sorted(
                core,
                key=lambda s: (min(details[w]["core"].index(s) for w in core[s]), s),
            )
            result[sku] = {
                "model": a.model,
                "brand": a.brand,
                "markets": details,
                "core": {s: core[s] for s in ordered},
                "passed": sorted(passed),
            }
            target_table.writerow(
                [
                    sku,
                    a.brand,
                    a.model,
                    len(details),
                    len(candidates),
                    len(passed),
                    len(core),
                    "、".join(ordered),
                ]
            )
            if not core:
                flag(sku, "", "", "整机无直接候选", "该款所有已入战场均无通过者")
    summary = dict(
        metadata,
        rule_version=rules.version,
        targets=len(result),
        pool_skus=len(products),
        memberships=sum(len(r["markets"]) for r in result.values()),
        pair_rows=edge_rows,
        states=dict(states),
        reasons=dict(reasons),
        review_flags=dict(issues),
        unique_passed=sum(len(r["passed"]) for r in result.values()),
        unique_core=sum(len(r["core"]) for r in result.values()),
        review_status="candidate_for_pm_review",
        confidence="observational_monthly",
    )
    (dest / "竞品名单.json").write_text(dumps(result) + "\n", encoding="utf-8")
    (dest / "manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary
