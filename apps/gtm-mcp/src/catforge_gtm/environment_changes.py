"""BA-03 separates reporting coverage, fixed-member mix and the last two weeks."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from .catalog import Digest, Record, Text, Weekly, canonical_hash, require
from .market_size import Totals, Windows, comparable_skus, observed_totals, share
from .retail import monday


class Delta(Record):
    units: Decimal | None
    revenue: Decimal | None


class Bucket(Record):
    status: Literal["matched", "current_only", "previous_only", "partial", "absent"]
    members: int
    members_sha256: Digest
    evidence_sha256: Digest
    previous: Totals
    current: Totals


class Reporting(Record):
    groups: tuple[Bucket, ...]
    observed_delta: Delta
    matched_delta: Delta
    reporting_delta: Delta
    conflicts: tuple[Literal["units", "revenue"], ...]


def difference(now, prior):
    return now - prior if None not in (now, prior) else None


def _delta(a, b):
    return Delta(units=difference(b.units, a.units), revenue=difference(b.revenue, a.revenue))


def reporting_effect(members, rows, matched, windows, observed):
    previous, current = set(windows.previous), set(windows.current)
    before = {r.sku for r in rows if r.week in previous}
    after = {r.sku for r in rows if r.week in current}
    sets = {"matched": matched, "current_only": after - before, "previous_only": before - after,
            "partial": (before & after) - matched, "absent": members - (before | after)}
    require(sum(map(len, sets.values())) == len(members) and matched <= before & after, "报送名单不一致")
    groups = []
    for status, keys in sets.items():
        points = [r for r in rows if r.sku in keys]
        groups.append(Bucket(status=status, members=len(keys), members_sha256=canonical_hash(sorted(keys)),
                             evidence_sha256=canonical_hash([r.evidence_id for r in points]),
                             previous=observed_totals([r for r in points if r.week in previous],
                                                      len(keys) * len(previous)),
                             current=observed_totals([r for r in points if r.week in current],
                                                     len(keys) * len(current))))
    raw = _delta(observed.previous, observed.current)
    fixed = _delta(groups[0].previous, groups[0].current)
    effects, conflicts = {}, []
    for name in ("units", "revenue"):
        a, b = getattr(raw, name), getattr(fixed, name)
        effects[name] = difference(a, b)
        if effects[name] is not None:
            # Empty buckets have no contribution to a known total. Their
            # displayed values remain null, including a row missing this metric.
            residual = sum((getattr(g.current, name) or 0) - (getattr(g.previous, name) or 0) for g in groups[1:])
            require(residual == effects[name], "观察与同款变动未对平")
            if a * b < 0:
                conflicts.append(name)
    return Reporting(groups=groups, observed_delta=raw, matched_delta=fixed,
                     reporting_delta=Delta(**effects), conflicts=conflicts)


Direction = Literal["expansion", "resilient", "lagging", "contraction", "flat", "same_scope", "unknown"]


def group_direction(delta, weight_delta, same_scope):
    if delta is None or weight_delta is None:
        return "unknown"
    if same_scope:
        return "same_scope"
    if not delta or not weight_delta:
        return "flat"
    if delta > 0:
        return "expansion" if weight_delta > 0 else "lagging"
    return "resilient" if weight_delta > 0 else "contraction"


class Comparison(Record):
    group_skus: int
    group_sha256: Digest
    scope_skus: int
    scope_sha256: Digest
    previous: Decimal | None
    current: Decimal | None
    scope_previous: Decimal | None
    scope_current: Decimal | None
    revenue_delta: Decimal | None
    weight_delta_pp: Decimal | None
    direction: Direction
    evidence_sha256: Digest


class WindowContrast(Record):
    prior_week: Text
    last_week: Text
    short: Comparison
    common_long: Comparison
    common_short: Comparison
    reversed_metrics: tuple[Literal["revenue_delta", "weight_delta_pp"], ...]
    common_reversed_metrics: tuple[Literal["revenue_delta", "weight_delta_pp"], ...]
    short_only_expansion: bool
    membership_changed: bool


@dataclass(frozen=True)
class Ledger:
    rows: tuple[Weekly, ...]
    matched: set[str]
    current: set[str]


def ledger(rows, windows):
    weeks = set(windows.current)
    keys = comparable_skus([r for r in rows if r.week in weeks], [r for r in rows if r.week not in weeks], windows)
    return Ledger(tuple(r for r in rows if r.sku in keys), keys, weeks)


def period_ledgers(snapshot, study, members, channels):
    """Read an adjacent week only from this authorized in-memory snapshot."""
    current, previous = study.windows.current, study.windows.previous
    end = monday(current[-1])
    prior = next((w for w in study.weekly_edition.weeks if monday(w) == end - timedelta(days=7)), None)
    short = Windows(previous=(prior,), current=(current[-1],)) if prior else None
    long_weeks = set(current + previous)
    short_weeks = set(short.current + short.previous) if short else set()
    raw, recent = defaultdict(list), defaultdict(list)
    for sku in sorted(members):
        for row in snapshot.catalog.retail.get(sku, ()):
            if row.channel not in channels or row.week not in long_weeks | short_weeks:
                continue
            require(row.sku == sku, "周成交与授权成员不符")
            if row.week in long_weeks:
                raw[row.channel].append(row)
            if row.week in short_weeks:
                recent[row.channel].append(row)
    result = {}
    for name in channels:
        for rows in (raw[name], recent[name]):
            rows.sort(key=lambda r: (r.sku, r.week))
            require(len(rows) == len({(r.sku, r.week) for r in rows}), "同款渠道周成交重复")
        require(raw[name] == [r for r in study.observations if r.channel == name and r.sku in members],
                "经营环境与市场周行不一致")
        result[name] = (raw[name], ledger(raw[name], study.windows), ledger(recent[name], short) if short else None)
    return result, short


def _comparison(source, keys, group):
    rows = [r for r in source.rows if r.sku in keys]
    inside = keys & group

    def total(part, current):
        return sum(r.amount for r in rows if r.sku in part and (r.week in source.current) == current) if part else None

    a, b = total(inside, False), total(inside, True)
    x, y = total(keys, False), total(keys, True)
    delta, weight = difference(b, a), difference(share(b, y), share(a, x))
    return Comparison(group_skus=len(inside), group_sha256=canonical_hash(sorted(inside)), scope_skus=len(keys),
                      scope_sha256=canonical_hash(sorted(keys)), previous=a, current=b, scope_previous=x,
                      scope_current=y, revenue_delta=delta, weight_delta_pp=weight,
                      direction=group_direction(delta, weight, keys == inside),
                      evidence_sha256=canonical_hash([r.evidence_id for r in rows if r.sku in inside]))


def _reversals(a, b):
    delta, weight = a
    return tuple(k for k, n in (("revenue_delta", delta), ("weight_delta_pp", weight))
                 if n and getattr(b, k) and n * getattr(b, k) < 0)


def window_contrast(group, long, recent, short_windows, movement, direction):
    if recent is None:
        return None
    both = long.matched & recent.matched
    short = _comparison(recent, recent.matched, group)
    common_long = _comparison(long, both, group)
    common_short = _comparison(recent, both, group)
    return WindowContrast(prior_week=short_windows.previous[0], last_week=short_windows.current[0], short=short,
                          common_long=common_long, common_short=common_short,
                          reversed_metrics=_reversals((movement.revenue_delta, movement.share_delta_pp), short),
                          common_reversed_metrics=_reversals((common_long.revenue_delta,
                                                              common_long.weight_delta_pp), common_short),
                          short_only_expansion=short.direction == "expansion" and direction not in ("expansion", "unknown"),
                          membership_changed=long.matched != recent.matched)
