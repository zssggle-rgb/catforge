"""CI-03. Resolve a demand before paging, preserving local question and retail boundaries."""

from collections import Counter, defaultdict
from itertools import combinations, groupby
from typing import Literal

from pydantic import Field

from .catalog import Digest, ProductScope, Record, Text, canonical_hash, require
from .consumer_map import ConsumerMap, NeedGroup, NeedLink, NeedTotal, _basis, _market_size
from .demand import Audience, ContextItem, Criterion, Need, Target
from .market_size import MarketStudy, Totals, channel_sizes

Metric = Literal["units", "revenue", "both"]
RankDimension = Literal["audience", "scene", "concern"]


class PathFilter(Record):
    audience: Text | None = Field(None, max_length=128)
    scene: Text | None = Field(None, max_length=128)
    concern: Text | None = Field(None, max_length=128)
    value: Text | None = Field(None, max_length=128)


class Reach(Record):
    skus: tuple[Text, ...]
    channels: tuple[NeedTotal, ...]


class DimensionEntry(Record):
    dimension: Literal["audience", "scene", "task", "concern", "value"]
    code: Text | None
    name: Text
    questions: int
    links_sha256: Digest
    market_index: int


class DimensionFocus(NeedLink):
    code: Text
    model: Text
    factor: Text
    brands: dict[Text, int]
    unregistered: int


class Witness(NeedLink):
    key: Text
    model: Text
    brand: str | None
    factor: Text
    audience: Audience | None
    scene: ContextItem | None
    task: ContextItem | None
    criterion: Criterion | None
    concern: Target | None
    value: Target | None
    response_index: int | None


class Trace(Record):
    key: Text
    questions: int
    # A cumulative funnel, not independent marginal counts of tags.
    with_audience: int
    with_scene: int
    with_task: int
    with_concern: int
    complete: int
    complete_market: Reach
    example: Witness | None
    brands: dict[Text, int]
    unregistered: int
    # Filtered questions have a separate denominator from their parent group.
    matching: tuple[NeedLink, ...]
    filtered_market: Reach | None


class AdditionalCoverage(Record):
    rank: int
    additional_skus: tuple[Text, ...]
    current: Totals
    evidence_sha256: Digest
    evidence_examples: tuple[Text, ...]


class Increment(AdditionalCoverage):
    key: Text


class Ranking(Record):
    channel: Text
    metric: Literal["units", "revenue"]
    order: tuple[Increment, ...]
    tied_totals: tuple[AdditionalCoverage, ...]
    unranked: tuple[Text, ...]


class Pair(Record):
    left: Text
    right: Text
    shared: Reach
    left_only: Reach
    right_only: Reach
    union: Reach
    same_question_skus: tuple[Text, ...]


class DemandInsights(Record):
    method_version: Literal["1.1"] = "1.1"
    metric: Metric
    rank_dimension: RankDimension | None
    dimension_focus: DimensionFocus | None
    path_filter: PathFilter | None
    roster: tuple[Text, ...]
    questions: int
    grouped_questions: int
    complete_questions: int
    complete_skus: int
    dimensions: tuple[DimensionEntry, ...]
    dimension_markets: tuple[Reach, ...]
    filtered_union: Reach | None
    path_coverage: tuple[Trace, ...]
    market_examples: tuple[Ranking, ...]
    largest_pairs: tuple[tuple[Text, Text], ...]
    comparison: Pair | None
    clarification: str | None


def dimension_members(needs):
    """Marginal associations only. Never form a product of independent dimension labels."""
    rows = defaultdict(set)
    for ref, need in needs.items():
        for field, items in (("audience", need.audiences), ("scene", need.scenes), ("task", need.tasks)):
            for item in items:
                for tag in item.tags:
                    rows[field, tag.code, tag.name].add(ref)
        for standard in need.criteria:
            for response in standard.responses:
                for tag in response.common:
                    rows["concern", tag.code, tag.name].add(ref)
            for value in standard.groups:
                # A product group code belongs to one model. Only identical benefit
                # wording may be looked up together, never local codes across models.
                rows["value", None, value.name].add(ref)
    return rows


def _directory(rows, reach):
    indices, entries = {}, []
    for (dimension, code, name), refs in sorted(rows.items()):
        skus = tuple(sorted({s for s, _ in refs}))
        index = indices.setdefault(skus, len(indices))
        entries.append(DimensionEntry(dimension=dimension, code=code, name=name, questions=len(refs),
                                      links_sha256=canonical_hash(sorted(refs)), market_index=index))
    return entries, [reach(skus) for skus in indices]


def _matches(tag, requested):
    return not requested or requested in (tag.code, tag.name)


def _find_context(items, requested, code=None):
    return next((item for item in items if any(_matches(tag, requested) and
                 (code is None or tag.code == code) for tag in item.tags)), None)


def _select_standard(need, basis, code, filters):
    """Keep a concern and value on the very same standard and an eligible local audience."""
    best = (None, None, None, None, None)
    score = None
    for criterion in need.criteria:
        person = next((a for a in need.audiences if any(_matches(t, filters.audience) for t in a.tags)
                       and (not criterion.local_audiences or a.local in criterion.local_audiences)), None)
        value = next((v for v in criterion.groups if not filters.value or filters.value == v.name), None)
        if filters.audience and not person or filters.value and not value:
            continue
        for i, response in enumerate(criterion.responses):
            concern = next((t for t in response.common if _matches(t, filters.concern)
                            and (basis == "task" or t.code == code)), None)
            if not concern and (filters.concern or basis == "concern"):
                continue
            # Do not attribute a standard restricted to another household to this person.
            if criterion.local_audiences and not person:
                continue
            priority = (bool(person and concern and value), bool(person and concern),
                        bool(concern and value), bool(concern), bool(response.quotes), bool(value))
            if score is None or priority > score:
                score = priority
                best = person, criterion, concern, value, i
    return best


def _witness(profile, need: Need, group: NeedGroup, filters: PathFilter):
    basis, code = group.key.split(":", 1)
    task = _find_context(need.tasks, None, code) if basis == "task" else None
    scene = _find_context(need.scenes, filters.scene)
    person, criterion, concern, value, index = _select_standard(need, basis, code, filters)
    if not criterion and basis == "task":
        person = next((a for a in need.audiences if any(_matches(t, filters.audience) for t in a.tags)), None)
    if ((filters.scene and not scene) or (filters.audience and not person) or
            (filters.concern and not concern) or (filters.value and not value) or
            (basis == "concern" and filters.audience and not criterion)):
        return None
    product = profile.product
    return Witness(sku=product.sku, model=product.model, brand=product.brand, key=group.key, node=need.node,
                   factor=need.factor, audience=person, task=task, scene=scene, criterion=criterion,
                   concern=concern, value=value, response_index=index)


def _depth(row):
    steps = (row.audience, row.scene, row.task, row.concern, row.value)
    return next((i for i, item in enumerate(steps) if item is None), 5)


def _priority(row):
    response = row.criterion.responses[row.response_index] if row.criterion else None
    return (_depth(row) == 5, bool(row.value and row.concern), bool(response and response.quotes),
            sum(x is not None for x in (row.audience, row.scene, row.task, row.concern, row.value)))


def trace_need_paths(result, group, needs, reach, path_filter):
    depths, complete, matches = Counter(), set(), []
    best = None
    for link in group.links:
        sku, node = link.sku, link.node
        need = needs[sku, node]
        basis, tags = _basis(need)
        require(group.key in {f"{basis}:{code}" for code in tags}, "需求分组与选购问题不一致")
        profile = result.members[sku]
        row = _witness(profile, need, group, PathFilter())
        depth = _depth(row)
        depths.update(range(1, depth + 1))
        if depth == 5:
            complete.add((sku, node))
        if path_filter:
            row = _witness(profile, need, group, path_filter)
            if not row:
                continue
            matches.append(link)
        if best is None or _priority(row) > _priority(best):
            best = row
    filtered = reach({link.sku for link in matches}) if path_filter else None
    brands = Counter(result.members[s].product.brand for s in (filtered.skus if filtered else group.skus))
    unknown = brands.pop(None, 0)
    trace = Trace(key=group.key, questions=len(group.links), with_audience=depths[1], with_scene=depths[2],
                  with_task=depths[3], with_concern=depths[4], complete=depths[5],
                  complete_market=reach({s for s, _ in complete}), example=best,
                  brands=dict(sorted(brands.items(), key=lambda item: (-item[1], item[0]))), unregistered=unknown,
                  matching=matches, filtered_market=filtered)
    return trace, complete


def _rank(groups, index, metric, denominator, reach):
    known, unknown = [], []
    for key, group in groups.items():
        value = getattr(group.channels[index].current, metric)
        if value is None or not getattr(denominator.current, metric):
            unknown.append(key)
        else:
            known.append((value, key))

    def coverage(skus):
        # Like PR-03, show current totals but bind the complete MR-04 comparison window.
        extra = reach(skus)
        row = extra.channels[index]
        return dict(additional_skus=extra.skus, current=row.current, evidence_sha256=row.evidence_sha256,
                    evidence_examples=row.evidence_examples)

    order, seen, tied_totals = [], set(), []
    for _, ties in groupby(sorted(known, key=lambda t: (-t[0], t[1])), key=lambda t: t[0]):
        rank, layer = len(order) + 1, set()
        for _, key in ties:
            extra = set(groups[key].skus) - seen
            order.append(Increment(key=key, rank=rank, **coverage(extra)))
            layer.update(extra)
        if len(order) > rank:
            tied_totals.append(AdditionalCoverage(rank=rank, **coverage(layer)))
        seen.update(layer)
    return Ranking(channel=denominator.channel, metric=metric, order=order, unranked=unknown, tied_totals=tied_totals)


def compare_group_coverage(groups, links, reach, *, explicit):
    """Only re-price the selected pair. Keep every tied maximum as a drill-down key."""
    pairs = [(a, b, len(set(groups[a].skus).intersection(groups[b].skus))) for a, b in combinations(groups, 2)]
    maximum = max((size for _, _, size in pairs), default=0)
    leaders = [(a, b) for a, b, size in pairs if size and size == maximum]
    if not explicit and not leaders:
        return leaders, None
    left, right = tuple(groups) if explicit else leaders[0]
    a, b = set(groups[left].skus), set(groups[right].skus)
    same = {sku for sku, _ in links[left] & links[right]}
    return leaders, Pair(left=left, right=right, shared=reach(a & b), left_only=reach(a - b),
                         right_only=reach(b - a), union=reach(a | b), same_question_skus=sorted(same))


def analyze_demand(result: ConsumerMap, study: MarketStudy, groups, *, metric: Metric = "both",
                   path_filter: PathFilter | None = None, rank_dimension: RankDimension | None = None,
                   explicit=False, clarification=None):
    catalog = {m.sku: m for m in study.market_map.members}
    require(result.version == study.market_map.version and result.weekly_edition == study.weekly_edition
            and study.market_map.scope.model_dump(include=set(ProductScope.model_fields)) == result.scope.model_dump()
            and result.windows == study.windows and result.members.keys() == catalog.keys()
            and result.category_channels == channel_sizes(study, tuple(catalog.values())),
            "需求地图与成交成员、周版或分母不一致")
    cells = {(r.channel, r.week, r.sku) for r in study.observations}
    require(len(cells) == len(study.observations) and all(s in catalog and c in study.channels
            and w in study.windows.current + study.windows.previous for c, w, s in cells), "成交重复或超出窗口")
    denominators = {c.channel: c for c in result.category_channels}
    cache = {}

    def reach(skus):
        key = tuple(sorted(skus))
        if key not in cache:
            cache[key] = Reach(skus=key, channels=tuple(_market_size(study, catalog, denominators, key)))
        return cache[key]

    needs = {(sku, n.node): n for sku, p in result.members.items() for n in p.needs}
    grouped, complete, traces, selected, links = set(), set(), [], {}, {}
    for g in result.groups:
        grouped.update((link.sku, link.node) for link in g.links)
    for g in groups:
        trace, full = trace_need_paths(result, g, needs, reach, path_filter)
        traces.append(trace)
        complete.update(full)
        selected[g.key] = trace.filtered_market or g
        links[g.key] = {(link.sku, link.node) for link in (trace.matching if path_filter else g.links)}
    if path_filter and not any(g.skus for g in selected.values()):
        clarification = "没有同题匹配这些条件的已核记录，请确认场景、客群或选择标准的登记全名。"
    rows = dimension_members(needs)
    dimensions, markets = _directory(rows, reach)
    if rank_dimension:
        # A single-dimension question includes orphan needs without a task or fallback group.
        require(not path_filter and not explicit and groups == result.groups, "单维排序须使用完整品类")
        selected, links = {}, {}
        for entry in dimensions:
            if entry.dimension == rank_dimension:
                require(entry.code and entry.code not in selected, "通用维度编码或名称冲突")
                selected[entry.code] = markets[entry.market_index]
                links[entry.code] = rows[rank_dimension, entry.code, entry.name]
    leaders, pair = compare_group_coverage(selected, links, reach, explicit=explicit)
    filtered = reach({s for g in selected.values() for s in g.skus}) if path_filter else None
    rankings = [_rank(selected, i, m, c, reach) for i, c in enumerate(result.category_channels)
                for m in ("units", "revenue")]
    focus = None
    if rank_dimension and selected:
        code = next((r.order[0].key for r in rankings if r.order and metric in ("both", r.metric)), next(iter(selected)))
        sku, node = min(links[code])
        brands = Counter(result.members[s].product.brand for s in selected[code].skus)
        unknown = brands.pop(None, 0)
        focus = DimensionFocus(code=code, sku=sku, node=node, model=result.members[sku].product.model,
                               factor=needs[sku, node].factor, brands=dict(brands), unregistered=unknown)
    return DemandInsights(metric=metric, path_filter=path_filter, roster=tuple(result.members), questions=len(needs),
                          rank_dimension=rank_dimension, dimension_focus=focus,
                          grouped_questions=len(grouped), complete_questions=len(complete),
                          complete_skus=len({sku for sku, _ in complete}), path_coverage=traces,
                          dimensions=dimensions, dimension_markets=markets, filtered_union=filtered,
                          market_examples=rankings, largest_pairs=leaders, comparison=pair, clarification=clarification)
