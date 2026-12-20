"""PR-04. Same-question supply is observable even without a same-edition price basis."""

from collections import Counter, defaultdict
from fractions import Fraction
from typing import Literal

from .catalog import Digest, Record, Text, canonical_hash, known, require
from .consumer_insights import Ranking, _rank
from .consumer_map import NeedLink, project_consumer_map
from .market_size import SizingFilter, Totals, price_basis_available
from .product_layout import LayoutProof, PositionOverlap, ProductLayout, project_product_layout
from .product_value import read_indexed_values
from .retail import WeeklyEdition
from .value_findings import ScopeSales


class Observation(Record):
    skus: tuple[Text, ...]
    current: Totals
    evidence_sha256: Digest
    evidence_examples: tuple[Text, ...]


class MemberKey(Record):
    model: Text
    role: Literal["own", "competitor"]
    market: Text | None
    band: Text | None
    series: Text | None
    series_ids: tuple[Text, ...]
    price_evidence: Text | None


class Group(Record):
    key: Digest
    market: Text | None
    band: Text | None
    value: Text
    need: Text
    own: int
    reference: int
    unresolved: tuple[Text, ...]
    partial: tuple[Text, ...]
    status: Literal["covered", "no_own_in_observed_band", "observed_gap", "data_unknown", "unbanded"]
    review: Literal["covered", "investigate", "check_data", "unbanded"]
    comparable: bool


class Case(Record):
    key: Digest
    own: LayoutProof | None
    reference: LayoutProof | None
    own_checks: dict[Text, Text]


class Check(Record):
    sku: Text
    affected: int
    sole_unknown: int
    reasons: tuple[Text, ...]


class Difference(Record):
    pair: PositionOverlap
    left_only: tuple[tuple[Text, Text], ...]
    right_only: tuple[tuple[Text, Text], ...]
    left_at_risk: tuple[tuple[Text, Text], ...]
    right_at_risk: tuple[tuple[Text, Text], ...]


class LayoutAnalysis(Record):
    method_version: Literal["1.1"] = "1.1"
    weekly_edition: WeeklyEdition
    comparable_bands: bool
    roster: dict[Text, MemberKey]
    section_keys: dict[Text, tuple[Digest, ...]]
    observations: tuple[Observation, ...]
    authorized_market: int
    own_supply: int
    reference_supply: int
    unlinked_demand: int
    unanswered: dict[Text, tuple[NeedLink, ...]]
    groups: tuple[Group, ...]
    priority: Ranking
    priority_union: int
    supply_union: int
    single_own: int
    checks: tuple[Check, ...]
    cases: tuple[Case, ...]
    overlap: Difference | None


class LayoutStudy(Record):
    layout: ProductLayout
    analysis: LayoutAnalysis


def section_key(item):
    if isinstance(item, str):
        return canonical_hash(item)
    if isinstance(item, PositionOverlap):
        return canonical_hash([item.market, item.band, item.own_skus])
    return canonical_hash([item.market, item.band, item.value, item.need])


def describe_overlap(layout, pair):
    def pairs(sku):
        return {(p.value, p.need) for p in layout.members[sku].pairs}

    left, right = pair.own_skus
    a, b = pairs(left), pairs(right)
    require(a & b == set(pair.combinations) and len(a | b) == pair.union_count, "重叠与机型组合不一致")
    others = {key for sku, m in layout.members.items() if m.role == "own" and sku not in pair.own_skus
              and (m.market, m.band) == (pair.market, pair.band) for key in pairs(sku)}
    return Difference(pair=pair, left_only=sorted(a - b), right_only=sorted(b - a),
                      left_at_risk=sorted(a - b - others), right_at_risk=sorted(b - a - others))


def _conditions(proof):
    if (proof.evidence_scope != "linked_parameters" or not known(proof.support) or not known(proof.standard)
            or not proof.prerequisites or not all(known(s) for s in proof.prerequisites)
            or any(word in proof.support for word in ("待核", "不支持", "未确认", "未知", "声明", "无法"))):
        return None
    return proof.standard, proof.prerequisites, proof.support


def _missing(member):
    return tuple(name for name, missing in (
        ("市场归属", not member.market), ("本周分档", not member.band),
        ("产品价值", not member.values), ("需求链接", not member.needs),
        ("同题直接回应", member.values and member.needs and not member.pairs)) if missing)


def _reason(m, group, own):
    if m.sku in own:
        return "有同题直接回应"
    if not m.market or not group.market:
        return "基础市场待核"
    if m.market != group.market:
        return "不同基础市场"
    if not m.band or not group.band:
        return "同档不可核"
    if m.band != group.band:
        return "本周档位不同"
    if m.sku in group.partial:
        return "相关价值或需求已有记录，缺本题完整回应"
    return "、".join(_missing(m)) + "待核" if _missing(m) else "该组合未见直接回应，仍需核规格"


def _checks(layout, groups):
    affected, sole = Counter(), Counter()
    for g in groups:
        if g.review != "check_data":
            continue
        pending = set(g.unresolved) | set(g.partial)
        affected.update(pending)
        if len(pending) == 1:
            sole.update(pending)
    rows = []
    for sku, m in layout.members.items():
        if m.role != "own":
            continue
        reasons = _missing(m)
        if reasons or affected[sku]:
            rows.append(Check(sku=sku, affected=affected[sku], sole_unknown=sole[sku],
                              reasons=reasons or ("本题标准和原文",)))
    return tuple(sorted(rows, key=lambda r: (-r.affected, -r.sole_unknown, len(r.reasons), r.sku)))


def rank_cells(layout, index, consumer, proofs):
    study = index.study
    channel = study.channels.index(layout.channel)
    members = layout.members
    cache, ids, observations = {}, {}, []

    def reach(skus):
        key = tuple(sorted(set(skus)))
        if key not in cache:
            cache[key] = ScopeSales(skus=key, channels=index.channels(key))
        return cache[key]

    def observe(skus):
        scope = reach(skus)
        if scope.skus not in ids:
            row = scope.channels[channel]
            ids[scope.skus] = len(observations)
            observations.append(Observation(skus=scope.skus, current=row.current, evidence_sha256=row.evidence_sha256,
                                            evidence_examples=row.evidence_examples))
        return ids[scope.skus]

    authorized = observe(members)
    denominator = reach(members).channels[channel]
    require(denominator == consumer.category_channels[channel], "布局与需求图周成交分母不一致")
    owners = {sku for sku, m in members.items() if m.role == "own"}
    linked = {sku for sku, m in members.items() if m.pairs}
    answered = {(sku, p.need, node) for sku, m in members.items() for p in m.pairs for node in p.question_nodes}
    unanswered = {g.key: tuple(link for link in g.links if (link.sku, g.key, link.node) not in answered)
                  for g in consumer.groups}
    unanswered = {k: v for k, v in unanswered.items() if v}
    missing = observe(link.sku for links in unanswered.values() for link in links)
    own_supply, reference_supply = observe(linked & owners), observe(linked - owners)
    supply_union = observe(linked)
    groups, candidates, standards = [], {}, {}
    for cell in layout.coverage:
        own, ref = observe(cell.own), observe(cell.market_reference)
        all_sales = observations[observe((*cell.own, *cell.market_reference))].current
        require((all_sales.units, all_sales.revenue, all_sales.observed_cells, all_sales.expected_cells)
                == (cell.observed_units, cell.observed_revenue, cell.observed_cells, cell.expected_cells),
                "同档组合量额与成员不符")
        partial = tuple(s for s in cell.own_scope if s not in cell.own and s not in cell.unresolved and
                        (cell.value in members[s].values or cell.need in members[s].needs))
        # Only a common, directly supported standard can justify priority.
        conditions = [{scope for p in proofs[s, cell.value, cell.need] if (scope := _conditions(p))}
                      for s in cell.market_reference]
        common = set.intersection(*conditions) if conditions else set()
        comparable = bool(common)
        sales = observations[ref].current
        review = ("covered" if cell.own else "check_data" if cell.unresolved or partial or not comparable
                  or not sales.units or not sales.revenue else "investigate")
        group = Group(key=section_key(cell), market=cell.market, band=cell.band, value=cell.value, need=cell.need,
                      own=own, reference=ref, unresolved=cell.unresolved, partial=partial,
                      status=cell.status, review=review, comparable=comparable)
        groups.append(group)
        if common:
            standards[group.key] = common
        if review == "investigate":
            candidates[group.key] = reach(cell.market_reference)

    # Never assign an unknown price to a synthetic band, even if the whole edition lacks cuts.
    unbanded = defaultdict(set)
    for sku in layout.unknown_band:
        m = members[sku]
        for p in m.pairs:
            unbanded[m.market, p.value, p.need].add(sku)
    for (market, value, need), skus in unbanded.items():
        groups.append(Group(key=canonical_hash([market, None, value, need]), market=market, band=None,
                            value=value, need=need, own=observe(skus & owners), reference=observe(skus - owners),
                            unresolved=(), partial=(), status="unbanded", review="unbanded", comparable=False))

    by_key = {g.key: g for g in groups}
    require(len(by_key) == len(groups), "布局组合重复")
    # CI-03 calculates all tied increments from one prior union, including the tie's deduplicated total.
    priority = _rank(candidates, channel, "revenue", denominator, reach)
    ordered = sorted(priority.order, key=lambda r: (r.rank, -observations[by_key[r.key].reference].current.units, r.key))
    priority = priority.model_copy(update={"order": tuple(ordered)})
    priority_union = observe(s for group in candidates.values() for s in group.skus)
    checks = _checks(layout, groups)

    def example(skus, group, *, reference=False):
        def score(p):
            sale = observations[observe((p.sku,))].current
            return (not (sale.units and sale.revenue), not bool(_conditions(p)), -(sale.revenue or 0),
                    p.sku, p.question_node, p.criterion, p.point_node, p.evidence_id)
        return min((p for sku in skus for p in proofs[sku, group.value, group.need]
                    if not reference or not group.comparable or _conditions(p) in standards[group.key]),
                   key=score, default=None)

    def order(g):
        sale = observations[g.reference].current
        return (not (sale.units and sale.revenue), -(sale.revenue or 0), -(sale.units or 0),
                not observations[g.own].skus, g.key)

    def case(g):
        own, ref = observations[g.own].skus, observations[g.reference].skus
        reasons = {s: _reason(members[s], g, own) for s in sorted(owners)}
        return Case(key=g.key, own=example(own, g), reference=example(ref, g, reference=True), own_checks=reasons)

    selected = [by_key[ordered[0].key]] if ordered else []
    for review in ("check_data", "covered", "unbanded"):
        first = min((g for g in groups if g.review == review), key=order, default=None)
        if first:
            selected.append(first)
    if not any(observations[g.own].skus for g in selected):
        example_own = min((g for g in groups if not g.band and observations[g.own].skus), key=order, default=None)
        if example_own:
            selected.append(example_own)
    cases = tuple(case(g) for g in selected)
    overlap = min(layout.overlaps, key=lambda o: (-Fraction(len(o.combinations), o.union_count), o.own_skus),
                  default=None)
    roster = {sku: MemberKey(model=m.model, role=m.role, market=m.market, band=m.band, series=m.series,
                             series_ids=tuple(r.evidence_id for r in m.series_sources), price_evidence=m.price_evidence)
              for sku, m in members.items()}
    keys = {name: tuple(section_key(row) for row in getattr(layout, name))
            for name in ("coverage", "members", "overlaps")}
    return LayoutAnalysis(weekly_edition=study.weekly_edition, roster=roster, section_keys=keys,
                          comparable_bands=price_basis_available(study, study.market_map.members, layout.channel),
                          observations=observations, authorized_market=authorized, groups=groups, cases=cases, checks=checks,
                          priority=priority, priority_union=priority_union, supply_union=supply_union,
                          own_supply=own_supply, reference_supply=reference_supply,
                          single_own=sum(bool(g.band) and len(observations[g.own].skus) == 1 for g in groups),
                          unanswered=unanswered, unlinked_demand=missing,
                          overlap=describe_overlap(layout, overlap) if overlap else None)


def read_layout_study(snapshot, channel, *, week=None, version=None):
    product, index = read_indexed_values(snapshot, SizingFilter(week=week), version=version)
    consumer = project_consumer_map(snapshot, index.study)
    proofs = {}
    layout = project_product_layout(snapshot, index.study, product, consumer, channel, index=index, proofs=proofs)
    analysis = rank_cells(layout, index, consumer, proofs)
    snapshot.check_current()
    return LayoutStudy(layout=layout, analysis=analysis)
