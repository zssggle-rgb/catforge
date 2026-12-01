"""Reconciliation, readable results and reproducible private export."""

import csv
import gzip
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .model import apportion


def summarize(records, profiles):
    markets = {
        b: dict(
            name=p["name"],
            sku=0,
            only=0,
            covered=0,
            units=0,
            cents=0,
            prior=0,
            equal=0,
            scenarios=Counter(),
        )
        for b, p in sorted(profiles.items())
    }
    status = Counter()
    other = Counter()
    for k, r in records.items():
        ms = r["markets"]
        status[r["status"]] += 1
        if (
            sum(a["units"] for a in ms.values()) != r["units"]
            or sum(a["cents"] for a in ms.values()) != r["cents"]
        ):
            raise ValueError(f"{k} 量额不守恒")
        if len(ms) > 1:
            other["cross_skus"] += 1
            other["cross_units"] += r["units"]
        for b, a in ms.items():
            m = markets[b]
            m["sku"] += 1
            m["covered"] += r["units"]
            if len(ms) == 1:
                m["only"] += r["units"]
            m["units"] += a["units"]
            m["cents"] += a["cents"]
            m["prior"] += a["prior_units"]
            m["equal"] += a["equal_units"]
            if a["units"] == 0 and a["cents"] > 0:
                other["fractional_rows"] += 1
        for label, shares in r["scenario_shares"].items():
            if not label.startswith("去头部_"):
                for b, n in apportion(r["units"], shares, k).items():
                    markets[b]["scenarios"][label] += n
    for b, m in markets.items():
        if not m["only"] <= m["units"] <= m["covered"]:
            raise ValueError(f"超出战场量额归属边界 {b}")
    return markets, dict(
        skus=len(records),
        memberships=sum(len(r["markets"]) for r in records.values()),
        units=sum(r["units"] for r in records.values()),
        cents=sum(r["cents"] for r in records.values()),
        status=dict(status),
        **other,
    )


def _tsv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def _emit(folder, meta, records, markets, summary):
    from .viewer import render

    data = dict(meta=meta, summary=summary, markets=markets, skus=records)
    encoded = json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    (folder / "完整测算.json.gz").write_bytes(gzip.compress(encoded, mtime=0))
    rows = []
    for k, r in records.items():
        for b, a in r["markets"].items():
            c = r["context"][a["group"]]
            e = a["evidence"]
            rows.append(
                (
                    k,
                    r["model"],
                    b,
                    markets[b]["name"],
                    r["status"],
                    r["units"],
                    round(r["price"], 2),
                    round(a["prior"], 8),
                    round(a["share"], 8),
                    round(a["expected_units"], 4),
                    a["units"],
                    f"{a['cents'] / 100:.2f}",
                    a["prior_units"],
                    a["equal_units"],
                    round(a["low"], 8),
                    round(a["high"], 8),
                    c["peers"],
                    c["comparable_features"],
                    round(c["factor"], 4),
                    c["top"] or "",
                    e["where"],
                    e["why"],
                    e.get("target_ref", ""),
                    e.get("target", ""),
                    "、".join(e.get("flags", [])),
                )
            )
    _tsv(
        folder / "逐款分配.tsv",
        [
            "型号编码",
            "型号",
            "战场",
            "战场名称",
            "判断",
            "整机销量",
            "整机均价元",
            "定位初分",
            "模型份额",
            "估计台数",
            "整台对账",
            "估计销额元",
            "定位初分台数",
            "均分台数",
            "情景最低份额",
            "情景最高份额",
            "近价对手数",
            "可同口径比较卖点对手数",
            "校正系数",
            "最大贡献竞品",
            "定位出处",
            "定位依据",
            "客群出处",
            "客群依据",
            "须复核证据",
        ],
        rows,
    )
    _tsv(
        folder / "战场容量.tsv",
        [
            "战场",
            "名称",
            "型号数",
            "独占台数",
            "覆盖台数",
            "等分台数",
            "定位初分台数",
            "估计台数",
            "估计销额元",
            "共同情景最低台数",
            "共同情景最高台数",
        ],
        [
            (
                b,
                m["name"],
                m["sku"],
                m["only"],
                m["covered"],
                m["equal"],
                m["prior"],
                m["units"],
                f"{m['cents'] / 100:.2f}",
                min(m["scenarios"].values(), default=0),
                max(m["scenarios"].values(), default=0),
            )
            for b, m in markets.items()
        ],
    )
    (folder / "销量分配.html").write_text(
        render(meta, records, markets, summary), encoding="utf-8"
    )
    lines = [
        "# 空调跨战场销量分配复核",
        "",
        f"{meta['period']} · {meta['version']} · {meta['review_status']}",
        "",
        f"{summary['skus']} 款，{summary['memberships']} 条归属，{summary['units']:,} 台，{summary['cents'] / 100:,.2f} 元。",
        "",
        "## 主次与敏感性",
        "",
        *(f"- {s}：{n} 款" for s, n in sorted(summary["status"].items())),
        "",
        "下表列出主次不稳型号中整机销量最大的十款。范围覆盖定位初分、九种价差／强度组合及逐一剔除头部竞品。",
        "",
        "|型号|月销量|基准第一|触发第一名变化的情景|",
        "|---|---:|---|---|",
    ]
    for k, r in sorted(records.items(), key=lambda kv: -kv[1]["units"]):
        if r["status"] == "主次不稳":
            lines.append(
                f"|{k} {r['model']}|{r['units']:,}|{', '.join(r['leaders'])}|{', '.join(r['changes'][:4])}|"
            )
            if sum(line.startswith("|AC") for line in lines) >= 10:
                break
    lines += [
        "",
        "## 口径",
        "",
        "每款合计等于其原始量额。覆盖销量含跨场重复。整台和分分别按同一份额采用最大余数法，极小分配可能对应不足一台的估计销量。逐款表同时保留小数期望值和整台对账。",
        "",
        "在同一情景下可加总跨场容量。逐款区间为多种规则的敏感性范围。只进一场全部归入；弱对照锁定定位初分。能效、包修及同条件参数以双方均有可比依据为准，其他项保留未知。",
        "",
        f"图谱 SHA-256：`{meta['graph_sha256']}`。规则 SHA-256：`{meta['rules_sha256']}`。",
    ]
    (folder / "复核报告.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def save_results(out, meta, records, profiles):
    markets, summary = summarize(records, profiles)
    if meta["scope"] == "full" and any(
        m["sku"] != profiles[b]["count"] for b, m in markets.items()
    ):
        raise ValueError("分配与已确认的战场成员数不一致")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "results"
        stage.mkdir()
        _emit(stage, meta, records, markets, summary)
        if out.exists():
            if not all(
                (out / p.name).is_file()
                and (out / p.name).read_bytes() == p.read_bytes()
                for p in stage.iterdir()
            ):
                raise ValueError("目标目录已有不同结果，请指定新目录")
        else:
            os.rename(stage, out)
    return summary
