"""Read CR-05 from an authorized own SKU using the published T4 relations."""

from collections import Counter
from typing import Literal

from .analysis import UNKNOWN
from .catalog import Product, Record, Scope, Selector, Text
from .choices import Alternative, ChoiceScope
from .ranking import Board, Direction
from .release import Snapshot
from .semantic import Edition


class ChoicePeer(Record):
    competitor: Product
    own_to_competitor: Alternative | None
    competitor_to_own: Alternative | None


class OwnChoices(Record):
    edition: Edition
    anchor_covered: bool
    covered_competitors: int
    own_to_competitor_by_type: dict[str, int]
    competitor_to_own_count: int
    mutual_count: int
    rows: tuple[ChoicePeer, ...]


class RankedPeer(Record):
    competitor: Product
    own_to_competitor: Direction
    competitor_to_own: Direction


class OwnRankings(Record):
    top_n: int
    own_board: Board | None
    own_to_competitor_status: dict[str, int]
    competitor_to_own_status: dict[str, int]
    rows: tuple[RankedPeer, ...]


class OwnCompetitors(Record):
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: Scope | ChoiceScope
    source: Literal["sample", "published"]
    view: Literal["choices", "rankings", "both"]
    status: Literal["ok", "partial", "unavailable", "ambiguous"]
    summary: Text
    own: Product | None = None
    competitor_count: int | None = None
    choices: OwnChoices | None = None
    rankings: OwnRankings | None = None
    evidence_visible: bool


CHOICE_ORDER = {"直接竞品": 0, "方案竞品": 1, "场景竞品": 2, "主要跟踪": 3}


def _product(snapshot, sku):
    return snapshot.catalog.view(sku).model_copy(update={"facts": ()})


def _choices(snapshot, own, competitors):
    graph = snapshot.choices
    rows = []
    by_type = Counter()
    incoming_count = mutual = 0
    for peer in competitors:
        forward = graph.edges.get((own, peer))
        reverse = graph.edges.get((peer, own))
        if not (forward or reverse):
            continue
        rows.append(ChoicePeer(competitor=_product(snapshot, peer), own_to_competitor=forward,
                               competitor_to_own=reverse))
        if forward:
            by_type[forward.types[0]] += 1
        incoming_count += reverse is not None
        mutual += forward is not None and reverse is not None
    rows.sort(key=lambda row: (
        CHOICE_ORDER[row.own_to_competitor.types[0]] if row.own_to_competitor else len(CHOICE_ORDER),
        row.competitor.sku,
    ))
    return OwnChoices(edition=graph.edition, anchor_covered=own in graph.members,
                      covered_competitors=len(graph.members.intersection(competitors)),
                      own_to_competitor_by_type=dict(by_type), competitor_to_own_count=incoming_count,
                      mutual_count=mutual, rows=rows)


def _rankings(snapshot, own, competitors, top_n):
    rankings = snapshot.rankings
    rows = []
    forward_status, reverse_status = Counter(), Counter()
    for peer in competitors:
        forward = rankings.direction(own, peer, top_n)
        reverse = rankings.direction(peer, own, top_n)
        forward_status[forward.status] += 1
        reverse_status[reverse.status] += 1
        if "matched" in (forward.status, reverse.status):
            rows.append(RankedPeer(competitor=_product(snapshot, peer), own_to_competitor=forward,
                                   competitor_to_own=reverse))
    rows.sort(key=lambda row: (
        row.own_to_competitor.pair.rank if row.own_to_competitor.status == "matched" else top_n + 1,
        row.competitor.sku,
    ))
    return OwnRankings(top_n=top_n, own_board=rankings.boards.get(own),
                       own_to_competitor_status=dict(forward_status),
                       competitor_to_own_status=dict(reverse_status), rows=rows)


def read_own_competitors(snapshot: Snapshot, *, own: str, lookup: Literal["sku", "model"],
                         view: Literal["auto", "choices", "rankings", "both"], top_n: int) -> OwnCompetitors:
    catalog = snapshot.catalog
    selected = view if view != "auto" else "choices" if snapshot.choices else "rankings"
    base = dict(version=snapshot.version, scope=snapshot.scope, view=selected,
                source="sample" if snapshot.sample else "published", evidence_visible=catalog.grant.evidence)
    matches = catalog.matching(Selector(role="own", value=own, lookup=lookup))
    if len(matches) != 1:
        return OwnCompetitors(**base, status="ambiguous" if matches else "unavailable",
                              summary="完整型号有歧义，请使用 SKU 编码。" if matches else "当前授权快照中未找到该型号。")
    own = matches[0]
    peers = sorted(catalog.grant.competitors)
    choices = _choices(snapshot, own, peers) if selected in ("choices", "both") and snapshot.choices else None
    rankings = (_rankings(snapshot, own, peers, top_n)
                if selected in ("rankings", "both") and snapshot.rankings else None)
    parts = []
    usable = False
    incomplete = False
    if selected in ("choices", "both"):
        if choices and choices.anchor_covered:
            usable = True
            by_type = choices.own_to_competitor_by_type
            types = "、".join(f"{kind} {by_type[kind]} 款" for kind in CHOICE_ORDER if kind in by_type)
            parts.append(f"授权竞品 {len(peers)} 款，选购图覆盖 {choices.covered_competitors} 款。"
                         f"从我品出发可见{types or ' 0 款备选'}，"
                         f"有 {choices.competitor_to_own_count} 款竞品把我品列为备选，"
                         f"其中双向 {choices.mutual_count} 款。")
            incomplete |= choices.covered_competitors != len(peers)
        else:
            incomplete = True
            parts.append("这款我品缺少本版选购图覆盖。")
    if selected in ("rankings", "both"):
        if rankings:
            forward = rankings.own_to_competitor_status
            reverse = rankings.competitor_to_own_status
            usable |= rankings.own_board is not None or reverse.get("board_missing", 0) < len(peers)
            incomplete |= not rankings.own_board or bool(UNKNOWN.intersection(forward.keys() | reverse.keys()))
            forward_text = (f"我品原榜命中 {forward.get('matched', 0)} 款" if rankings.own_board else "本版缺我品原榜")
            reverse_boards = len(peers) - reverse.get("board_missing", 0)
            reverse_text = (f"{reverse_boards} 款竞品有原榜，其中 {reverse.get('matched', 0)} 款榜上有我品"
                            if reverse_boards else "本版缺竞品原榜")
            parts.append(f"按原榜前 {top_n} 名含并列，{forward_text}，{reverse_text}。")
        else:
            incomplete = True
            parts.append("本版未绑定原榜。")
    return OwnCompetitors(**base, own=_product(snapshot, own), competitor_count=len(peers), choices=choices,
                          rankings=rankings, summary="".join(parts),
                          status="unavailable" if not usable else "partial" if incomplete else "ok")
