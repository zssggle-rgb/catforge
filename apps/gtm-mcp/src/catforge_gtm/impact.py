"""T4 choice-first view, with independently requested brand rankings."""

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator

from .analysis import Report, analyze
from .catalog import Product, Query, Record, Scope, Text, require
from .choices import Alternative, ChoiceScope
from .own_competitors import OwnCompetitors, read_own_competitors
from .release import Snapshot
from .semantic import Edition


class ImpactQuery(Query):
    competitor: Text | None = Field(default=None, max_length=256, description="按竞品反查。传编码或完整型号。")
    own: Text | None = Field(default=None, max_length=256, description="从我品查竞品。传编码或完整型号。")
    view: Literal["auto", "choices", "rankings", "both"] = Field(
        default="auto",
        description="auto 优先查选购图。choices 只查选购，rankings 只查原榜，both 分列两种口径。top_n 只影响原榜。",
    )

    @model_validator(mode="after")
    def one_subject(self):
        require((self.own is None) != (self.competitor is None), "请选择一个我品或一个竞品")
        require(self.own is None or self.own_skus is None, "从我品查询时请只指定一个我品")
        return self


class Match(Record):
    own: Product
    direction: Literal["mutual", "own_to_competitor", "competitor_to_own"]
    own_to_competitor: Alternative | None = None
    competitor_to_own: Alternative | None = None


class ChoiceCoverage(Record):
    own_count: int
    covered_own: int
    distinct_hits: int
    own_to_competitor: int
    competitor_to_own: int
    mutual: int
    by_type: dict[str, int]


class Impact(Record):
    version: Text
    scope: Scope | ChoiceScope
    edition: Edition
    source: Literal["published"] = "published"
    status: Literal["ok", "partial", "unavailable", "ambiguous"]
    summary: Text
    competitor: Product | None = None
    coverage: ChoiceCoverage | None = None
    matches: tuple[Match, ...] = ()
    alternatives: tuple[Alternative, ...] = Field(default=(), description="由该竞品出发的获准选购替代，按指定我品范围过滤")
    uncovered_own: tuple[str, ...] = ()
    no_link_own: tuple[str, ...] = ()
    evidence_visible: bool
    rankings_available: bool
    rankings: Report | None = None
    limits: str = "仅统计本版选购关系。各类型按我品去重，类型间可能重叠。缺边不排除竞争，未覆盖不计作无边。"


def _summary(matches, own, missing, catalog):
    incoming = sum(row.own_to_competitor is not None for row in matches)
    outgoing = sum(row.competitor_to_own is not None for row in matches)
    mutual = sum(row.direction == "mutual" for row in matches)
    kinds = Counter(t for row in matches
                    for t in sorted({e.types[0] for e in (row.own_to_competitor, row.competitor_to_own) if e}))
    count = ChoiceCoverage(own_count=len(own), covered_own=len(own) - len(missing), distinct_hits=len(matches),
                           own_to_competitor=incoming, competitor_to_own=outgoing, mutual=mutual,
                           by_type=dict(kinds))
    text = (f"责任清单 {len(own)} 款，本版覆盖 {count.covered_own} 款。"
            f"{incoming} 款我品把该竞品列为替代选择，该竞品把 {outgoing} 款我品列为替代选择，"
            f"双向 {mutual} 款，去重命中 {len(matches)} 款。")
    if missing:
        text += f"另有 {len(missing)} 款我品未进入本版选购图。"
    if len(matches) == 1:
        row = matches[0]
        text += f"命中 {row.own.brand or ''} {row.own.model}。"
        if row.direction != "mutual" and catalog.grant.evidence:
            edge = row.own_to_competitor or row.competitor_to_own
            text += f"{edge.types[0]}，{edge.rationale.reason}" if edge.rationale else f"{edge.types[0]}。"
    return count, text


def _choices(snapshot, query):
    catalog, graph = snapshot.catalog, snapshot.choices
    own, targets = catalog.resolve(query)
    base = dict(version=snapshot.version, scope=snapshot.scope, edition=graph.edition,
                evidence_visible=catalog.grant.evidence, rankings_available=snapshot.rankings is not None)
    if len(targets) != 1:
        return Impact(**base, status="ambiguous" if targets else "unavailable",
                      summary="完整型号有歧义，请使用 SKU 编码。" if targets else "当前授权快照中未找到该型号。")
    sku = targets[0].sku
    base["competitor"] = catalog.view(sku).model_copy(update={"facts": ()})
    if query.view == "both" and snapshot.rankings:
        base["rankings"] = analyze(snapshot, query)
    if sku not in graph.members:
        if catalog.in_pool.get(sku) is True and catalog.grant.evidence:
            profile = snapshot.knowledge.profiles.get(sku)
            markets = [m.market for m in profile.memberships if not m.field] if profile else []
            if markets:
                return Impact(**base, status="partial", uncovered_own=own,
                              summary=f"{targets[0].model} 属于{markets[0]}，可指定本品比较周量价与卖点。"
                                      "当前尚无已核定的自动选购关系。")
        return Impact(**base, status="unavailable", summary="竞品未进入当前选购图，无法判断选购关系。")

    matches, missing, no_link = [], [], []
    for key in own:
        if key not in graph.members:
            missing.append(key)
            continue
        incoming, outgoing = graph.edges.get((key, sku)), graph.edges.get((sku, key))
        if not incoming and not outgoing:
            no_link.append(key)
            continue
        direction = "mutual" if incoming and outgoing else "own_to_competitor" if incoming else "competitor_to_own"
        matches.append(Match(own=catalog.view(key).model_copy(update={"facts": ()}), direction=direction,
                             own_to_competitor=incoming, competitor_to_own=outgoing))
    coverage, summary = _summary(matches, own, missing, catalog)
    if query.view == "both" and not snapshot.rankings:
        summary += "未绑定品牌原榜。"
    partial = bool(missing or (query.view == "both" and not snapshot.rankings))
    alternatives = tuple(edge for (a, b), edge in graph.edges.items()
                         if a == sku and (b in own or b in catalog.grant.competitors))
    return Impact(**base, status="partial" if partial else "ok", summary=summary, coverage=coverage,
                  alternatives=alternatives,
                  matches=matches, uncovered_own=missing, no_link_own=no_link)


def impact(snapshot: Snapshot, query: ImpactQuery) -> Impact | Report | OwnCompetitors:
    snapshot.check_current()
    require(query.version in (None, snapshot.version), "数据版本已切换")
    if query.own is not None:
        result = read_own_competitors(snapshot, own=query.own, lookup=query.lookup,
                                      view=query.view, top_n=query.top_n)
        snapshot.check_current()
        return result
    if query.view == "rankings" or (query.view == "auto" and snapshot.choices is None):
        return analyze(snapshot, query)
    require(snapshot.choices is not None, "未绑定选购图")
    result = _choices(snapshot, query)
    snapshot.check_current()
    return result
