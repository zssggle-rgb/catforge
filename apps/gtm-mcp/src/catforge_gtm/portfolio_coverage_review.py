"""PI-03: conditional coverage loss against all remaining own products."""

from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from pydantic import Field, model_validator

from .catalog import Record, Text, canonical_hash, require
from .layout_findings import _conditions
from .market_size import MarketStudy, Windows, price_basis_available
from .portfolio_plan import PlanSources, Role
from .retail import price_band


class PortfolioTrial(Record):
    remove_skus: tuple[Text, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def distinct(self):
        require(len(set(self.remove_skus)) == len(self.remove_skus), "联合移除不能重复点名")
        return self


class Member(Record):
    sku: Text
    model: Text
    brand: Text | None
    role: Role


class Link(Record):
    sku: Text
    value: Text
    need: Text
    nodes: tuple[Text, ...]
    evidence_ids: tuple[Text, ...]
    fields: tuple[Text, ...]
    audiences: tuple[Text, ...]
    scenes: tuple[Text, ...]


class Coverage(Record):
    kind: Literal["band", "combination", "field", "audience", "scene"]
    market: Text
    band: Text
    value: Text | None
    need: Text | None
    label: Text
    skus: tuple[Text, ...]


class Counterpart(Record):
    sku: Text
    model: Text
    brand: str | None
    evidence_id: Text
    revenue: Decimal


class FieldMatch(Record):
    code: Text
    position: Literal["competitor_overrepresented", "own_not_observed"]
    share_gap_pp: Decimal | None
    evidence_sha256: Text
    reference_skus: tuple[Text, ...]
    question_nodes: tuple[Text, ...]


class Standard(Record):
    standard: Text
    prerequisites: tuple[Text, ...]
    support: Text
    evidence_ids: tuple[Text, ...]


class Opportunity(Record):
    market: Text
    band: Text
    need: Text
    value: Text
    need_key: Text
    value_code: Text
    direction: Literal["coordinate", "verify", "test_new"]
    other_own: tuple[Counterpart, ...]
    unresolved: tuple[Text, ...]
    partial: tuple[Text, ...]
    comparable: bool
    standards: tuple[Standard, ...]
    competitors: tuple[Counterpart, ...]
    fields: tuple[FieldMatch, ...]
    observed_revenue: Decimal


class Support(Record):
    coverage: int
    skus: tuple[Text, ...]


class Action(Record):
    removed: tuple[Member, ...]
    status: Literal["protect", "verify", "test_swap", "observe", "unavailable"]
    exposed_units: Decimal | None
    exposed_revenue: Decimal | None
    comparable_decrease: Decimal | None
    overlap_reviews: tuple[int, ...]
    lost: tuple[int, ...] | None
    retained: tuple[Support, ...]
    other_bands: tuple[Support, ...]
    unresolved: tuple[Text, ...]
    replacement_requirements: tuple[int, ...] | None
    after_assumed_transfer: tuple[int, ...] | None


class PortfolioCoverageReview(Record):
    method_version: Literal["1.0"] = "1.0"
    version: Text
    weekly_version: Text
    channel: Text
    price_period: Text | None
    band_basis: Text | None
    comparable_bands: bool
    contribution_analysis_id: Text
    windows: Windows
    remove_skus: tuple[Text, ...] | None
    own_count: int
    eligible_skus: tuple[Text, ...]
    unknown_brand: tuple[Text, ...]
    links: tuple[Link, ...]
    coverage: tuple[Coverage, ...]
    opportunities: tuple[Opportunity, ...]
    actions: tuple[Action, ...]
    limitations: tuple[Text, ...]


def _pair_links(study, sources):
    questions = {m.sku: {field.code: {q.node for q in field.questions} for field in m.fields}
                 for m in study.market_map.members}
    selected = sources.plan.business.selection.market
    for sku, m in sources.layout.members.items():
        if selected and m.market != selected:
            continue
        for pair in m.pairs:
            proofs = sources.proofs[sku, pair.value, pair.need]
            nodes = set(pair.question_nodes)
            require(nodes and {p.question_node for p in proofs} == nodes
                    and all((p.sku, p.model, p.value, p.need) == (sku, m.model, pair.value, pair.need) for p in proofs),
                    "价值和需求未按同款选购节点绑定")
            yield Link(sku=sku, value=pair.value, need=pair.need, nodes=sorted(nodes),
                       evidence_ids=sorted({p.evidence_id for p in proofs}),
                       fields=sorted(code for code, group in questions[sku].items() if nodes & group),
                       audiences=sorted({tag for p in proofs for tag in p.audiences}),
                       scenes=sorted({tag for p in proofs for tag in p.scenes}))


def index_coverage(plan, layout, links):
    # One membership per SKU per task. A field or audience tag on another
    # question of the same SKU is never sufficient.
    index = defaultdict(set)
    for role in plan.roles:
        m = role.market_position
        if not m.band:
            continue
        index["band", m.market, m.band, "", "", m.band].add(m.sku)
        for pair in m.pairs:
            link = links[m.sku, pair.value, pair.need]
            key = m.market, m.band, pair.value, pair.need
            label = layout.values[pair.value] + " × " + layout.needs[pair.need]
            index["combination", *key, label].add(m.sku)
            for kind, tags in (("field", link.fields), ("audience", link.audiences), ("scene", link.scenes)):
                for tag in tags:
                    index[kind, *key, tag].add(m.sku)
    return tuple(Coverage(kind=kind, market=market, band=band, value=value or None, need=need or None,
                          label=label, skus=sorted(index[key]))
                 for key in sorted(index) for kind, market, band, value, need, label in [key])


def _observations(study, sources, available):
    plan, layout = sources.plan, sources.layout
    segments = {m.name: m for m in study.market_map.markets}
    rows = {r.sku: r for r in study.observations if r.week == plan.layout_week and r.channel == plan.channel}
    for m in layout.members.values():
        segment = segments.get(m.market)
        txn = rows.get(m.sku)
        band = price_band(txn, segment.cuts_cny, segment.labels) if (
            available and txn and segment and segment.cuts_cny and segment.labels) else None
        require(m.band == band and m.price_evidence == (txn.evidence_id if txn else None),
                "本期布局价档与同一渠道末周成交不符")
    return rows


def _competitive(sources, rows):
    matches = defaultdict(list)
    for field in sources.strength.battlefields:
        selected = next(r for r in field.channels if r.channel == sources.plan.channel)
        for cell in selected.price_cells:
            scoped = [sources.layout.members[sku] for sku in field.member_skus
                      if sources.layout.members[sku].band == cell.band]
            own = sorted(m.sku for m in scoped if m.role == "own")
            rivals = sorted(m.sku for m in scoped if m.role == "competitor")
            require(tuple(own) == cell.own_skus and tuple(rivals) == cell.competitor_skus
                    and canonical_hash(sorted(rows[m.sku].evidence_id for m in scoped)) == cell.evidence_sha256,
                    "同战场价格单元的成员、角色或周证据不一致")
            if cell.position in ("competitor_overrepresented", "own_not_observed"):
                matches[field.market, cell.band].append((field, cell))
    return matches


def _standards(row, proofs, qualified):
    # Apply the PR-04 common-standard rule. For the rivals we actually
    # cite, support must also come from the same battlefield question.
    standards = {}
    for sku in row.market_reference:
        options = defaultdict(set)
        for proof in proofs[sku, row.value, row.need]:
            if sku in qualified and proof.question_node not in qualified[sku]:
                continue
            if scope := _conditions(proof):
                options[scope].add(proof.evidence_id)
        standards[sku] = options
    if not standards or not qualified:
        return
    for scope in sorted(set.intersection(*(set(o) for o in standards.values()))):
        yield Standard(standard=scope[0], prerequisites=scope[1], support=scope[2],
                       evidence_ids=sorted(set.union(*(standards[sku][scope] for sku in qualified))))


def opportunities(study: MarketStudy, sources: PlanSources, rows, links):
    plan, layout = sources.plan, sources.layout
    members = {m.sku: m for m in study.market_map.members}
    selected = {m.identity.sku for m in plan.roles}
    competitive = _competitive(sources, rows)
    questions = {(m.sku, f.code): {q.node for q in f.questions} for m in members.values() for f in m.fields}

    def reference(sku):
        m, r = members[sku], rows[sku]
        return Counterpart(sku=sku, model=m.model, brand=m.brand, evidence_id=r.evidence_id, revenue=r.amount)

    for row in layout.coverage:
        if plan.business.selection.market and row.market != plan.business.selection.market or selected.intersection(row.own):
            continue
        fields, linked = [], defaultdict(set)
        for field, cell in competitive[row.market, row.band]:
            names, nodes = [], set()
            for sku in sorted(set(cell.competitor_skus).intersection(row.market_reference)):
                link = links[sku, row.value, row.need]
                common = questions[sku, field.code].intersection(link.nodes)
                if common:
                    names.append(sku)
                    nodes.update(common)
                    linked[sku].update(common)
            if names:
                fields.append(FieldMatch(code=field.code, position=cell.position, share_gap_pp=cell.share_gap_pp,
                                         evidence_sha256=cell.evidence_sha256, reference_skus=names,
                                         question_nodes=sorted(nodes)))
        # A sibling brand is a route to check before development. It never
        # changes role into a competitor and cannot silently fill this brand's gap.
        others = tuple(reference(s) for s in sorted(row.own))
        if not linked and not others:
            continue
        unresolved = sorted(selected.intersection(row.unresolved))
        partial = sorted(s for s in selected.intersection(row.own_scope) if s not in unresolved and
                         (row.value in layout.members[s].values or row.need in layout.members[s].needs))
        standards = tuple(_standards(row, sources.proofs, linked))
        rivals = tuple(reference(s) for s in sorted(linked))
        yield Opportunity(market=row.market, band=row.band, need=layout.needs[row.need],
                          need_key=row.need, value_code=row.value,
                          value=layout.values[row.value], other_own=others, unresolved=unresolved,
                          comparable=bool(standards), standards=standards, partial=partial,
                          direction="coordinate" if others else
                          "verify" if unresolved or partial or not standards else "test_new",
                          competitors=rivals, fields=fields,
                          observed_revenue=sum(r.revenue for r in (*others, *rivals)))


def _gap_rank(gap):
    return ({"coordinate": 0, "test_new": 1, "verify": 2}[gap.direction],
            -gap.observed_revenue, gap.market, gap.band, gap.need, gap.value)


def _coverage_identity(c):
    return c.kind, c.market, c.value, c.need, c.label


def evaluate_change(coverage, affected, alternatives, remove):
    """Compare the entire removal set at once, independently of pair overlaps."""
    lost, retained, other = [], [], []
    for i in sorted({i for s in remove for i in affected[s]}):
        cell = coverage[i]
        survivors = sorted(set(cell.skus) - remove)
        if survivors:
            retained.append(Support(coverage=i, skus=survivors))
        else:
            lost.append(i)
            if cell.kind == "combination":
                different = sorted(alternatives[_coverage_identity(cell)] - remove)
                if different:
                    other.append(Support(coverage=i, skus=different))
    return tuple(lost), tuple(retained), tuple(other)


def hypothetical_replacement(lost: tuple[int, ...], assumed: frozenset[int]) -> tuple[int, ...]:
    """An unverified capability can narrow a what-if only, never the observed loss."""
    return tuple(i for i in lost if i not in assumed)


def _actions(plan, coverage, remove_skus, available):
    roles = {r.identity.sku: r for r in plan.roles}
    affected, alternatives, reviews = defaultdict(set), defaultdict(set), defaultdict(list)
    for i, cell in enumerate(coverage):
        for sku in cell.skus:
            affected[sku].add(i)
        alternatives[_coverage_identity(cell)].update(cell.skus)
    for i, review in enumerate(plan.replacement_reviews):
        for sku in review.weak_skus:
            reviews[sku].append(i)
    targets = [remove_skus] if remove_skus else [(s,) for s in roles]
    require(all(s in roles for group in targets for s in group), "移除对象不在当前品牌和市场的授权本品内")
    for group in targets:
        chosen = [roles[s] for s in group]
        removed = [Member(sku=r.identity.sku, model=r.identity.model, brand=r.identity.brand, role=r.role)
                   for r in chosen]
        places = [r.market_position for r in chosen]
        uncertain = sorted(s for s, r in roles.items() if not available or any(
            (not m.market or not r.identity.market or m.market == r.identity.market)
            and (not m.band or not r.market_position.band or m.band == r.market_position.band)
            and (not r.market_position.pairs or not r.market_position.band) for m in places))
        lost, kept, other = evaluate_change(coverage, affected, alternatives, set(group))
        paired = sorted({i for s in group for i in reviews[s]})
        change = [r.contribution.matched_change for r in chosen]
        decrease = sum(max(-d.revenue_delta, Decimal(0)) for d in change) if all(change) else None
        # Exposure describes what was traded, never what will be lost.
        current = [r.contribution.current for r in chosen]
        complete = all(t.units_cells == t.revenue_cells == t.expected_cells for t in current)
        protected = any(r.role == "core_sales_candidate" for r in chosen)
        status = ("unavailable" if not available else "protect" if protected or lost else
                  "verify" if uncertain or not all(change) or any(r.role == "verify" for r in chosen) else
                  "test_swap" if len(group) == 1 and paired else "observe")
        yield Action(removed=removed, status=status, exposed_units=sum(t.units for t in current) if complete else None,
                     exposed_revenue=sum(t.revenue for t in current) if complete else None, comparable_decrease=decrease,
                     overlap_reviews=paired, lost=lost if available else None, retained=kept, other_bands=other,
                     unresolved=uncertain, replacement_requirements=lost if available else None,
                     after_assumed_transfer=hypothetical_replacement(lost, frozenset(s.coverage for s in other))
                     if available else None)


def rank_actions(plan, coverage, actions):
    def rank(row):
        order = {"protect": 0, "verify": 1, "test_swap": 2, "observe": 3, "unavailable": 4}[row.status]
        key = tuple(r.sku for r in row.removed)
        if row.status == "test_swap":
            overlaps = [plan.replacement_reviews[i].overlap for i in row.overlap_reviews]
            similarity = max(Fraction(len(o.combinations), o.union_count) for o in overlaps)
            return order, -row.comparable_decrease, -similarity, key
        lost = [coverage[i] for i in row.lost or ()]
        return order, -sum(c.kind == "band" for c in lost), -sum(c.kind == "combination" for c in lost), \
            -(row.exposed_revenue or 0), key
    return tuple(sorted(actions, key=rank))


def review_coverage(study: MarketStudy, sources: PlanSources, analysis_id: str,
                    trial: PortfolioTrial | None = None) -> PortfolioCoverageReview:
    plan, layout = sources.plan, sources.layout
    market = plan.business.selection.market
    scope = [m for m in layout.members.values() if m.role == "own" and (not market or m.market == market)]
    available = price_basis_available(study, tuple(m for m in study.market_map.members if not market or m.market == market),
                                       plan.channel)
    rows = _observations(study, sources, price_basis_available(study, study.market_map.members, plan.channel))
    links = {(p.sku, p.value, p.need): p for p in _pair_links(study, sources)}
    coverage = index_coverage(plan, layout, links) if available else ()
    gaps = sorted(opportunities(study, sources, rows, links), key=_gap_rank) if available else []
    remove = trial.remove_skus if trial else None
    actions = rank_actions(plan, coverage, _actions(plan, coverage, remove, available))
    roles = plan.roles
    selected = {r.identity.sku for r in roles}
    cited = {(other.sku, gap.value_code, gap.need_key)
             for gap in gaps for other in (*gap.other_own, *gap.competitors)}
    limits = ["主销仅在两期可比且有同题定位的候选中比较。首见有量不等于上市，缺报不作零，零基期只看绝对差。",
              "历史量额仅表示涉及规模。覆盖交集不能证明替代，未验证新品不抵扣现有缺口。",
              "客群和场景仅指同题材料标签。库存、可售、系列、毛利和资源须另核。"]
    if not available:
        limits.insert(0, "本版缺少该渠道的价格带分界，暂不能确认撤款后由谁承接。仅保留同版授权组合事实。")
    elif not plan.business.windows.previous or len(plan.business.windows.current) == 1:
        limits.insert(0, "缺完整对照期或仅一周观察，不提退出或试换。")
    return PortfolioCoverageReview(
        version=plan.version, weekly_version=plan.weekly_edition.version, channel=plan.channel,
        price_period=plan.price_period, band_basis=layout.band_basis, comparable_bands=available,
        contribution_analysis_id=analysis_id, windows=plan.business.windows, remove_skus=remove,
        own_count=len(scope), unknown_brand=sorted(m.sku for m in plan.business.members if not m.brand),
        eligible_skus=sorted(r.identity.sku for r in roles if r.role != "verify"),
        links=tuple(link for key, link in links.items() if link.sku in selected or key in cited),
        coverage=coverage, opportunities=gaps, actions=actions, limitations=limits)
