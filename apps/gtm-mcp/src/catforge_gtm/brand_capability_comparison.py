"""PR-02. Named brands share a denominator only inside each published common stratum."""

from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal

from .benchmark import (DRAWER, MIN_OBSERVED, REGISTRATION_FIELDS, InstallationCondition,
                        _registered_value, read_product_benchmarks)
from .brand_capability import project_brand_capability
from .brand_value import SeriesRegistration, project_brand_product_value
from .catalog import MAX_OWN, Record, Selector, Text, normalized, require
from .categories import RoutingError
from .conditions import Check, check_condition
from .knowledge import read_products
from .product_value import read_indexed_values

Direction = Literal["left", "right", "equal", "uncertain", "insufficient"]
Grade = Literal["leading", "comparable", "lagging", "insufficient", "not_comparable"]


class Reference(Record):
    status: Grade
    passed: int
    failed: int
    unknown: int


class Registration(Record):
    value: Text
    unit: str | None
    evidence_ids: tuple[Text, ...]


class Member(Record):
    sku: Text
    node: Text
    model: Text
    brand: Text
    role: Literal["own", "competitor"]
    series: SeriesRegistration
    market: Text | None
    band: Text | None
    price_evidence: Text | None
    checks: dict[Text, Check]
    # None means the edition has no price table, not an empty PR-06 cohort.
    reference: dict[Text, Reference] | None
    configurations: dict[Text, Registration]


class Counts(Record):
    n: int
    passed: int
    failed: int
    unknown: int
    known: int
    threshold: int
    known_rate: Decimal | None


class Bounds(Record):
    left: Counts
    right: Counts
    low_pp: Decimal | None
    high_pp: Decimal | None
    direction: Direction


class Removal(Record):
    sku: Text
    after: Bounds
    effect: Literal["lost_threshold", "reversed", "disappeared", "unchanged", "new_direction"]


class Cell(Record):
    market: Text
    band: Text
    metric: Text
    registered_value: Text | None = None
    left_skus: tuple[Text, ...]
    right_skus: tuple[Text, ...]
    bounds: Bounds
    sensitive: tuple[Removal, ...]
    stable: bool


class Range(Record):
    metric: Text
    cells: tuple[Cell, ...]
    stable_count: int
    scope: Literal["left", "right", "local", "opposed", "equal", "uncertain", "no_common_band"]
    priority: int | None
    counterexample: int | None


class Series(Record):
    name: Text
    skus: tuple[Text, ...]
    evaluated: int
    leading: tuple[Text, ...]
    lagging: tuple[Text, ...]
    unresolved: tuple[Text, ...]


class Result(Record):
    metric: Text
    counts: Counts
    failures: tuple[Text, ...]
    grades: dict[Grade, int] | None
    series: tuple[Series, ...]
    leading_examples: tuple[Text, ...]
    leading_skus: tuple[Text, ...]
    lagging_skus: tuple[Text, ...]


class Population(Record):
    brand: Text
    skus: tuple[Text, ...]
    unknown_series: tuple[Text, ...]
    common: tuple[Text, ...] | None
    exclusive: tuple[Text, ...] | None
    unpriced: tuple[Text, ...] | None
    results: tuple[Result, ...]


class Comparison(Record):
    basis: Literal["no_band_table", "named", "all_other_models"]
    flagship_identification: Literal["unavailable"] = "unavailable"
    conditions: tuple[InstallationCondition, ...]
    unknown_brand_count: int
    sides: tuple[Population, ...]
    roster: dict[Text, Member]
    ranges: tuple[Range, ...]
    configurations: tuple[Cell, ...]


def _counts(n, passed, failed):
    known = passed + failed
    require(0 <= known <= n and min(passed, failed) >= 0, "达标分区与成员总数不同")
    return Counts(n=n, passed=passed, failed=failed, unknown=n-known, known=known,
                  threshold=max(MIN_OBSERVED, (n+1)//2), known_rate=Decimal(passed)/known if known else None)


def _total(states):
    totals = Counter(states)
    require(totals.keys() <= {"pass", "fail", "unknown"}, "安装判断状态错误")
    return _counts(totals.total(), totals["pass"], totals["fail"])


def coverage_bounds(left: Counts, right: Counts) -> Bounds:
    """Use integer cross-products for both signs. Reporting precision cannot decide a tie."""
    bottom = left.passed * right.n - (right.passed + right.unknown) * left.n
    top = (left.passed + left.unknown) * right.n - right.passed * left.n
    divisor = left.n * right.n
    outcome = ("insufficient" if left.known < left.threshold or right.known < right.threshold else
               "left" if bottom > 0 else "right" if top < 0 else "equal" if bottom == top == 0 else "uncertain")
    return Bounds(left=left, right=right, direction=outcome,
                  low_pp=Decimal(100*bottom)/divisor if divisor else None,
                  high_pp=Decimal(100*top)/divisor if divisor else None)


def remove_one(bounds, side, status):
    """Each trial starts from the original pair, including when removing an unknown."""
    require(side in ("left", "right") and status in ("pass", "fail", "unknown"), "移除条件不正确")
    c = getattr(bounds, side)
    after = _counts(c.n-1, c.passed-(status == "pass"), c.failed-(status == "fail"))
    return coverage_bounds(after, bounds.right) if side == "left" else coverage_bounds(bounds.left, after)


def pair_cells(market, band, metric, left, right, *, value=None):
    require(left and right and not left.keys() & right.keys(), "共同档成员缺失或重复")
    bounds = coverage_bounds(_total(left.values()), _total(right.values()))
    before = bounds.direction
    changes = []
    for side, states in (("left", left), ("right", right)):
        # Removing two distinct SKUs with the same status has identical arithmetic.
        trials = {status: remove_one(bounds, side, status) for status in set(states.values())}
        for sku, state in sorted(states.items()):
            after = trials[state]
            if before == after.direction:
                continue
            effect = ("lost_threshold" if after.direction == "insufficient" else
                      "new_direction" if before not in ("left", "right") else
                      "reversed" if after.direction in ("left", "right") else "disappeared")
            changes.append(Removal(sku=sku, after=after, effect=effect))
    changes.sort(key=lambda r: (r.effect == "lost_threshold", r.sku))
    return Cell(market=market, band=band, metric=metric, registered_value=value,
                left_skus=sorted(left), right_skus=sorted(right), bounds=bounds, sensitive=changes,
                stable=not changes and before in ("left", "right"))


def _distance(c):
    return c.n < MIN_OBSERVED, max(0, c.threshold - c.known)


def _priority(cell):
    b = cell.bounds
    if b.direction in ("left", "right"):
        return (0 if cell.sensitive else 1, -(b.low_pp if b.direction == "left" else -b.high_pp))
    if b.direction == "insufficient":
        return (2, min(_distance(c) for c in (b.left, b.right) if c.known < c.threshold))
    return (3 if b.direction == "uncertain" else 4, 0)


def summarize(metric, cells):
    directions = {c.bounds.direction for c in cells}
    stable = sum(c.stable for c in cells)
    scope = ("no_common_band" if not cells else "opposed" if {"left", "right"} <= directions else
             cells[0].bounds.direction if stable == len(cells) >= 2 else
             "local" if directions & {"left", "right"} else "equal" if directions == {"equal"} else "uncertain")
    first = min(range(len(cells)), key=lambda i: _priority(cells[i]), default=None)
    contrary = None
    if scope == "opposed":
        contrary = next(i for i, c in enumerate(cells) if c.bounds.direction in ("left", "right")
                        and c.bounds.direction != cells[first].bounds.direction)
    return Range(metric=metric, cells=cells, scope=scope, stable_count=stable, priority=first, counterexample=contrary)


def _order(result):
    stable = [c.bounds.low_pp if c.bounds.direction == "left" else -c.bounds.high_pp
              for c in result.cells if c.stable]
    return (result.scope != "opposed", not any(c.sensitive for c in result.cells),
            -result.stable_count, -min(stable, default=0), result.metric)


def _results(rows, metric, has_table):
    states = {r.sku: r.checks[metric].status for r in rows}
    statuses = {r.sku: r.reference[metric].status for r in rows} if has_table else {}
    members, names = defaultdict(list), {}
    for row in rows:
        if row.series.status == "confirmed":
            k = normalized(row.series.name)
            members[k].append(row.sku)
            names.setdefault(k, row.series.name)
    series = []
    for k, skus in sorted(members.items()):
        unresolved = [s for s in skus if statuses.get(s) not in ("leading", "comparable", "lagging")]
        series.append(Series(name=names[k], skus=skus, evaluated=len(skus)-len(unresolved),
                             leading=[s for s in skus if statuses.get(s) == "leading"],
                             lagging=[s for s in skus if statuses.get(s) == "lagging"], unresolved=unresolved))
    return Result(metric=metric, counts=_total(states.values()),
                  failures=[s for s, status in states.items() if status == "fail"],
                  grades=dict(Counter(statuses.values())) if has_table else None, series=series,
                  leading_examples=[s.name for s in series if s.leading],
                  leading_skus=[s for s, status in statuses.items() if status == "leading"],
                  lagging_skus=[s for s, status in statuses.items() if status == "lagging"])


def _compare_configurations(rows, metric):
    def states(side, value):
        return {m.sku: ("unknown" if metric not in m.configurations else
                        "pass" if m.configurations[metric].value == value else "fail") for m in side}

    values = {r.configurations[metric].value for side in rows for r in side if metric in r.configurations}
    for value in sorted(values):
        yield value, [states(side, value) for side in rows]


def _assemble(roster, brands, conditions, unknown_brand_count, has_table, configuration=None):
    names = tuple(c.metric for c in conditions)
    sides, by_band = [], []
    for brand in brands:
        rows = sorted((m for m in roster.values() if m.brand == brand), key=lambda m: m.sku)
        index = defaultdict(list)
        for m in rows:
            if m.band:
                index[m.market, m.band].append(m)
        by_band.append(index)
        sides.append(rows)
    common = sorted(by_band[0].keys() & by_band[1].keys()) if len(brands) == 2 and has_table else []
    populations = []
    for brand, rows, index in zip(brands, sides, by_band):
        shared = {r.sku for key in common for r in index[key]}
        named = has_table and len(brands) == 2
        populations.append(Population(
            brand=brand, skus=[r.sku for r in rows], unknown_series=[r.sku for r in rows if not r.series.name],
            common=sorted(shared) if named else None,
            exclusive=[r.sku for r in rows if r.band and r.sku not in shared] if named else None,
            unpriced=[r.sku for r in rows if not r.band] if has_table else None,
            results=[_results(rows, key, has_table) for key in names]))
    cells, fields = defaultdict(list), []
    for market, band in common:
        pair = [idx[market, band] for idx in by_band]
        for metric in names:
            states = [{r.sku: r.checks[metric].status for r in side} for side in pair]
            cells[metric].append(pair_cells(market, band, metric, *states))
        for field in ((configuration,) if configuration else REGISTRATION_FIELDS):
            for value, states in _compare_configurations(pair, field):
                fields.append(pair_cells(market, band, field, *states, value=value))
    ranges = [summarize(k, cells[k]) for k in names] if has_table and len(brands) == 2 else []
    basis = "no_band_table" if not has_table else "named" if len(brands) == 2 else "all_other_models"
    return Comparison(basis=basis, conditions=conditions, unknown_brand_count=unknown_brand_count,
                      sides=populations, roster=roster, ranges=sorted(ranges, key=_order), configurations=fields)


def _registrations(profile, field):
    result = {}
    for row in profile.configurations:
        if (field and row.field != field) or row.status != "descriptive":
            continue
        value = _registered_value(row.target)
        require(row.definition and row.definition.status == "已确认" and value is not None,
                "PR-06 配置登记不可核")
        result[row.field] = Registration(value=value, unit=row.definition.unit,
                                         evidence_ids=[r.evidence_id for r in row.target])
    return result


def _members(snapshot, profiles, source, channel, conditions, configuration):
    selectors = [Selector(value=s, role=m.member.role) for profile in profiles for s, m in profile.members.items()]
    targets, checks = {}, {}
    require(len({s.value for s in selectors}) == len(selectors), "对照双方机型交叉")
    for start in range(0, len(selectors), MAX_OWN):
        batch = selectors[start:start+MAX_OWN]
        if snapshot.market_bands:
            targets.update(read_product_benchmarks(snapshot, batch, channel=channel,
                                                    version=source.version, conditions=conditions))
        else:
            # The missing table is not a price-band observation. Only use T2 original claims.
            data = read_products(snapshot, batch, version=source.version)
            require(data.version == source.version and data.scope == snapshot.scope
                    and data.editions == source.editions, "本款原文并非同版")
            for sku, product in data.products.items():
                require(product.identity == snapshot.catalog.view(sku).model_copy(update={"facts": ()}),
                        "本款条件证据归属不一致")
                checks[sku] = tuple(check_condition(product, c) for c in conditions)
    members = {}
    for brand in profiles:
        if targets:
            subset = {s: targets[s] for s in brand.members}
            result = project_brand_capability(brand, subset)
            require(result.channel == channel and result.weekly_version == source.weekly_edition.version
                    and result.price_period == source.price_period and result.band_basis == source.band_basis
                    and tuple(c.condition for c in result.capabilities) == conditions, "同档基准版本或条件不符")
        for sku, entry in sorted(brand.members.items()):
            market, ref, configs = entry.member.market, None, {}
            if targets:
                profile = targets[sku]
                require(profile.market.market == market.market and profile.market.brand == market.brand
                        and profile.market.model == market.model, "同档成员归属不一致")
                market = profile.market
                checks[sku] = tuple(c.target for c in profile.capabilities)
                ref = {}
                for c in profile.capabilities:
                    require(c.passed + c.failed + c.unknown == len(profile.peers) and
                            len({p.sku for p in profile.peers} - {sku}) == len(profile.peers), "PR-06 分母不一致")
                    ref[c.target.condition.metric] = Reference(status=c.status, passed=c.passed,
                                                              failed=c.failed, unknown=c.unknown)
                configs = _registrations(profile, configuration)
            members[sku] = Member(sku=sku, node=market.node, model=market.model, brand=brand.brand,
                                  role=entry.member.role, series=entry.series, market=market.market,
                                  band=market.band, price_evidence=market.price_evidence,
                                  checks={c.condition.metric: c for c in checks[sku]},
                                  reference=ref, configurations=configs)
    return members


def read_comparison(snapshot, query):
    if snapshot.scope.category_code != query.category_code or query.category_code != "REFRIGERATOR":
        raise RoutingError("当前品牌条件对照仅支持已授权冰箱。")
    conditions = query.conditions or (DRAWER,)
    require(len({c.metric for c in conditions}) == len(conditions), "同一安装条件重复")
    names = [query.brand] + ([query.compare_brand] if query.compare_brand else [])
    require(len({normalized(n.strip()) for n in names}) == len(names), "请给出两个不同的主品牌")
    source, index = read_indexed_values(snapshot, version=query.version)
    if query.channel not in index.study.channels:
        raise RoutingError("请指定本版已发布渠道。")
    profiles = [project_brand_product_value(snapshot, source, name) for name in names]
    members = _members(snapshot, profiles, source, query.channel, conditions, query.configuration)
    comparison = _assemble(members, [p.brand for p in profiles], conditions, profiles[0].unknown_brand_count,
                           snapshot.market_bands is not None, query.configuration)
    snapshot.check_current()
    return source, comparison
