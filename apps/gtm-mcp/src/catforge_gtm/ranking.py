"""Directional lookups. Ranks and comparison reasons belong to the upstream publisher."""

import json
from collections import Counter
from typing import Literal

from pydantic import Field

from .catalog import Catalog, Digest, Record, Text, known, normalized, require


class Side(Record):
    question: Text
    priority: Literal[0, 1, 2]
    name: str
    standard: str
    point: str
    claim: str
    source: str
    quote: str


class Reason(Record):
    id: Text
    reason: Text
    condition: str
    anchor: Side
    candidate: Side

    @property
    def supported(self):
        return all(known(value) for side in (self.anchor, self.candidate)
                   for value in (side.name, side.point, side.source, side.quote, side.standard))


class Evidence(Record):
    evidence_id: Text
    explanation: str | None = None
    anchor_basis: str | None = None
    candidate_basis: str | None = None
    anchor_claim: str | None = None
    candidate_claim: str | None = None
    tradeoffs: str | None = None
    unanswered: str | None = None
    conditions: str | None = None
    channel: str | None = None
    price_check: str | None = None
    reasons: tuple[Reason, ...] = ()


class Pair(Record):
    outcome: Literal["认定", "待核", "排除"]
    rank: int | None = Field(default=None, ge=1)
    tied: int | None = Field(default=None, ge=1)
    evidence: Evidence | None = None


class Board(Record):
    graph: Text
    version: Text
    batch: Text
    manifest_sha256: Digest
    top_n: int = Field(ge=1, strict=True)
    pairs_sha256: Digest | None = None


class Direction(Record):
    status: Literal["matched", "outside_top_n", "pending", "excluded", "not_listed",
                    "board_missing", "truncated", "outside_pool", "missing_pair"]
    board: Board | None = None
    pair: Pair | None = None


class Rankings:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.boards: dict[str, Board] = {}
        self.pairs: dict[tuple[str, str], Pair] = {}
        self.pools: dict[str, frozenset[str]] = {}

    def direction(self, anchor: str, candidate: str, top_n: int) -> Direction:
        grant = self.catalog.grant
        if not ((anchor in grant.own and candidate in grant.competitors)
                or (candidate in grant.own and anchor in grant.competitors)):
            raise PermissionError
        require(type(top_n) is int and 1 <= top_n <= 10, "前 N 名范围错误")
        board = self.boards.get(anchor)
        if board is None:
            return Direction(status="board_missing")
        pair = self.pairs.get((anchor, candidate))
        if pair is not None:
            if not grant.evidence:
                pair = pair.model_copy(update={"evidence": None})
            if pair.outcome == "认定":
                if pair.rank > top_n:
                    status = "outside_top_n"
                elif pair.rank > board.top_n:
                    status = "truncated"
                else:
                    status = "matched"
            else:
                status = {"排除": "excluded", "待核": "pending"}[pair.outcome]
            return Direction(status=status, board=board, pair=pair)
        if anchor in self.pools and candidate not in self.pools[anchor]:
            status = "outside_pool"
        elif anchor in self.pools and board.pairs_sha256:
            status = "missing_pair"
        elif not board.pairs_sha256 and board.top_n < top_n:
            status = "truncated"
        else:
            status = "not_listed"
        return Direction(status=status, board=board)

    def add(self, anchor: str, board: Board, rows: list[dict], pool: frozenset[str] | None = None):
        require(anchor not in self.boards, "同款出现多份榜单")
        ranks = Counter(int(r["名次"]) for r in rows if r["结论"] == "认定")
        position = 1
        for rank, count in sorted(ranks.items()):
            require(position == rank, "原榜名次不连续")
            position += count
        self.boards[anchor] = board
        if pool is not None:
            require(pool <= self.catalog.products.keys() and anchor not in pool, "候选范围无效")
            self.pools[anchor] = pool
        seen = set()
        for row in rows:
            peer = row["候选SKU"]
            require(peer not in seen and anchor != peer and anchor == row["本品SKU"]
                    and (pool is None or peer in pool), "重复、自关联或候选范围错误")
            seen.add(peer)
            target = self.catalog.products[peer]
            require(normalized(target.model) == normalized(row["候选型号"])
                    and normalized(self.catalog.products[anchor].model) == normalized(row["本品型号"])
                    and known(row["候选品牌"]) and row["候选品牌"] in (target.brand, target.sub_brand),
                    "逐对记录与型号不符")
            rank = int(row["名次"]) if row["名次"] else None
            require((row["结论"] == "认定") == (rank is not None)
                    and row["结论"] in ("认定", "待核", "排除"), "结论与原榜名次不符")
            grant = self.catalog.grant
            if ((anchor in grant.own and peer in grant.competitors)
                    or (anchor in grant.competitors and peer in grant.own)):
                self.pairs[anchor, peer] = Pair(
                    outcome=row["结论"], rank=rank, tied=ranks[rank] if rank else None,
                    evidence=read_evidence(row, board) if grant.evidence else None,
                )


def read_evidence(row: dict, board: Board) -> Evidence:
    return Evidence(
        evidence_id=canonical_pair_id(row, board),
        explanation=known(row.get("认定或未认定原因")),
        anchor_basis=known(row.get("本品直接依据")), candidate_basis=known(row.get("候选直接依据")),
        anchor_claim=known(row.get("本品价值主张")), candidate_claim=known(row.get("候选价值主张")),
        tradeoffs=known(row.get("逐题已证取舍")), unanswered=known(row.get("未回应本品核心问题")),
        conditions=known(row.get("取舍条件")), channel=known(row.get("适用渠道")),
        price_check=known(row.get("价格比较")),
        reasons=tuple(Reason.model_validate(r) for r in json.loads(row.get("计分理由明细") or "[]")),
    )


def canonical_pair_id(row: dict, board: Board) -> str:
    return f"{board.batch}/{row['本品SKU']}/{row['候选SKU']}"
