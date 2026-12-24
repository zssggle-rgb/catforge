"""Select a tie-inclusive top N from the immutable brand comparison export."""

import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from typing import TypedDict

FILES = ("运行摘要.json", "本品汇总.csv", "逐款竞品全榜.csv")


class RankedPeer(TypedDict):
    rank: int
    tied: int
    detail: dict[str, str]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inputs(directory: Path):
    blobs = {name: (directory / name).read_bytes() for name in FILES}
    hashes = {name: hashlib.sha256(blob).hexdigest() for name, blob in blobs.items()}
    def table(name):
        return list(csv.DictReader(io.StringIO(blobs[name].decode("utf-8-sig"), newline="")))
    return json.loads(blobs[FILES[0]]), table(FILES[1]), table(FILES[2]), hashes


def select(summary, overview, ranking, top_n) -> dict[str, list[RankedPeer]]:
    require(type(top_n) is int and top_n > 0, "前 N 名须为正整数")
    minimum = summary.get("minimum_competitors", 3)
    require(type(minimum) is int and minimum >= 3, "竞品发布每款至少需要 3 个已认定竞品")
    require(not summary.get("below_minimum") and not summary.get("uncovered"), "上游竞品榜未通过逐款数量核验")
    anchors = {r["本品SKU"]: r for r in overview}
    require(len(anchors) == len(overview) == summary["anchors"] and anchors and "" not in anchors,
            "本品名单重复、缺失或为空")
    require(len(ranking) == summary["statuses"].get("认定", 0), "全榜认定数与摘要不符")
    groups = defaultdict(list)
    seen = set()
    for row in ranking:
        sku, peer = row["本品SKU"], row["候选SKU"]
        require(sku in anchors and row["本品型号"] == anchors[sku]["本品型号"], "本品型号或编码不符")
        require(peer and sku != peer and (sku, peer) not in seen, "同款、自关联或重复竞品")
        require(row["结论"] == "认定" and row["候选品牌"] not in summary["excluded_brand_group"],
                "全榜含未认定或同品牌组竞品")
        require(all(row[k].strip() for k in ("候选品牌", "候选型号", "认定或未认定原因", "本品直接依据", "候选直接依据")),
                "缺少争单理由、双方证据或型号身份")
        score = Decimal(row["综合分"])
        require(score.is_finite() and 0 <= score <= 100, "综合分无效")
        seen.add((sku, peer))
        groups[sku].append((int(row["名次"]), peer, score, row))
    result = {}
    for sku, anchor in anchors.items():
        ordered = sorted(groups[sku])
        require(len(ordered) == int(anchor["认定"]), "本品认定数不符 " + sku)
        require(len(ordered) >= minimum, f"{sku} 实际仅 {len(ordered)} 个不同认定竞品，发布门槛为 {minimum}")
        ties = Counter(rank for rank, _, _, _ in ordered)
        result[sku] = []
        previous_rank, previous_score = None, None
        for position, (rank, _, score, row) in enumerate(ordered, 1):
            require(rank == previous_rank or rank == position, "源榜名次有缺失 " + sku)
            require(previous_score is None or score <= previous_score, "名次与综合分逆序 " + sku)
            require(rank != previous_rank or score == previous_score, "并列名次的分数不符 " + sku)
            if rank <= top_n:
                result[sku].append(RankedPeer(rank=rank, tied=ties[rank], detail=row))
            previous_rank, previous_score = rank, score
    return result
