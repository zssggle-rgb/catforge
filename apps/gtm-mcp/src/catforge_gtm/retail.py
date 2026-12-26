"""Channel-week observations, never interpolated or joined to monitored offers."""

import re
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import Field, PositiveInt, model_validator

from .catalog import (Catalog, Digest, Material, Product, ProductScope, Record, Text, Weekly,
                      known, normalized, require, weekly_fact)


def monday(week: str) -> date:
    match = re.fullmatch(r"(?:20)?([0-9]{2})W([0-9]{2})", week)
    require(match, "周次应为 YYWww")
    return date.fromisocalendar(2000 + int(match[1]), int(match[2]), 1)


def mean(quantity, amount):
    if not quantity or amount is None:
        return None
    return (amount / quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def price_band(row: Weekly, cuts: tuple[int, ...], labels: tuple[str, ...]) -> str | None:
    if not cuts or not row.quantity or not row.amount:
        return None
    # Use the exact ratio. A value on a cut belongs to the higher band.
    return labels[sum(row.amount >= cut * row.quantity for cut in cuts)]


class WeeklyEdition(Record):
    version: Digest
    weeks: tuple[Text, ...] = Field(min_length=1)
    release_sha256: Digest
    input_sha256: Digest
    weekly_sha256: Digest


class MarketBands(Record):
    """Published market boundaries. Never learn thresholds from the caller's subset."""

    facts: Digest
    battle: Digest
    summary_sha256: Digest
    config_sha256: Digest
    period: Text
    channels: tuple[Text, ...] = Field(min_length=1)
    cuts: dict[Text, tuple[PositiveInt, ...]]
    labels: dict[Text, tuple[Text, ...]]

    @model_validator(mode="after")
    def ordered(self):
        require(self.cuts.keys() == self.labels.keys() and len(set(self.channels)) == len(self.channels),
                "价格带范围不符")
        for name, values in self.cuts.items():
            require(list(values) == sorted(set(values)) and len(self.labels[name]) == len(values) + 1
                    and len(set(self.labels[name])) == len(self.labels[name]), "价格带分界或标签错误")
        return self


class ManufacturerClaim(Record):
    slot: int = Field(gt=0, strict=True)
    title: str | None
    description: str | None
    tag: str | None
    row_id: int = Field(gt=0, strict=True)
    period: Text
    evidence_id: Digest

    def material(self):
        require(known(self.title) or known(self.description), "缺少厂家卖点原文")
        return Material(kind="selling_point", source="public.model_point_comparison",
                        raw_row_id=str(self.row_id), evidence_id="source_claim:" + self.evidence_id,
                        period=self.period, label=known(self.title), value=known(self.description),
                        tag=known(self.tag), slot=self.slot)


class SupplementalProfile(Record):
    market: Text
    node: Text = Field(pattern=r"^market:.+")
    evidence_id: Digest
    profile_sha256: Digest
    priority_review: bool = Field(strict=True)
    attributes: dict[Text, Text]


class MetricIdentity(Record):
    model_code: Text
    model_name: Text
    brand_name: Text
    own: bool = Field(strict=True)
    in_pool: bool | None = Field(default=None, strict=True)
    claims: tuple[ManufacturerClaim, ...] = ()
    profile: SupplementalProfile | None = None


class MetricWeekly(Record):
    edition: WeeklyEdition
    roster: tuple[MetricIdentity, ...]
    nodes: tuple[dict, ...]
    pool_pairs: frozenset[tuple[Text, Text]] | None = None

    def supplemental(self, expected: frozenset[str], competitors: frozenset[str] = frozenset(),
                     pool_own: frozenset[str] = frozenset(), expert: frozenset[str] = frozenset()):
        result = {}
        for row in self.roster:
            if not row.claims:
                require(row.profile is None, "补充画像缺少厂家证据")
                continue
            permitted = (row.own and row.in_pool is False and row.model_code in expected) or (
                row.in_pool is True and row.profile is not None
                and row.model_code in (pool_own if row.own else competitors))
            if row.model_code in expert:
                permitted = row.profile is None and row.in_pool is not None and (row.own or row.in_pool)
            require(self.pool_pairs is not None and permitted and row.model_code not in result
                    and len({(c.row_id, c.period) for c in row.claims}) == 1
                    and len({c.slot for c in row.claims}) == len(row.claims), "厂家补充范围或来源冲突")
            claims = tuple(c.material() for c in row.claims)
            if row.profile:
                claims += tuple(Material(kind="parameter", label=k, value=v, source="metric_profile",
                                         raw_row_id=row.model_code,
                                         evidence_id=f"parameter:{row.model_code}:P.{k}")
                                for k, v in row.profile.attributes.items())
            product = Product(sku=row.model_code, model=row.model_name, brand=row.brand_name,
                              source=claims[0].source, row_ids=(claims[0].raw_row_id,),
                              node="sku:" + row.model_code, facts=claims)
            result[row.model_code] = (product, claims)
        require(result.keys() == expected | competitors | pool_own | expert, "缺少补充机型资料")
        return result

    def bind(self, catalog: Catalog, scope: ProductScope):
        grant = catalog.grant
        allowed = grant.own | grant.competitors
        require(grant.evidence and len(self.roster) == len(allowed)
                and {r.model_code for r in self.roster} == allowed, "周成交名单与授权不一致")
        for r in self.roster:
            if r.in_pool is not None:
                require(r.own or r.in_pool, "名单外竞品")
                catalog.in_pool[r.model_code] = r.in_pool
            p = catalog.view(r.model_code)
            require(r.own == (p.sku in grant.own) and normalized(p.model.strip()) == normalized(r.model_name.strip())
                    and normalized(r.brand_name.strip()) in {normalized(b.strip()) for b in (p.brand, p.sub_brand) if b},
                    "周成交型号、品牌或角色不一致")
        weeks = self.edition.weeks
        days = [monday(w) for w in weeks]
        require(days == sorted(set(days)), "周成交窗口重复或倒序")
        rows = defaultdict(list)
        seen = set()
        for node in self.nodes:
            row = weekly_fact(node, scope)
            key = row.sku, row.week, row.channel
            require(row.sku in allowed and row.week in weeks and key not in seen, "周成交越界或重复")
            seen.add(key)
            rows[row.sku].append(row)
        # An absent SKU/week must stay absent, even when the choice graph has a legacy value.
        catalog.retail = {sku: tuple(group) for sku, group in rows.items()}


class Point(Record):
    week: Text
    units: Decimal | None
    revenue: Decimal | None
    average_cny: Decimal | None
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    missing_channels: tuple[Text, ...] = ()
    change_units: Decimal | None = None
    growth_rate: Decimal | None = Field(
        default=None, description="销量周环比，单位 %，40.00 表示增长 40%。缺相邻周、销量不全或前周为零时为 null。")
    previous_evidence_ids: tuple[Text, ...] = ()


class Series(Record):
    sku: Text
    observations: tuple[Weekly, ...]
    totals: tuple[Point, ...]
    channels: dict[Text, tuple[Point, ...]]


class Difference(Record):
    week: Text
    channel: Text
    own_minus_other_units: Decimal | None
    other_minus_own_cny: Decimal | None
    own_growth_rate: Decimal | None = None
    other_growth_rate: Decimal | None = None
    evidence_ids: tuple[Text, Text]


def _points(rows, expected):
    grouped = {}
    for row in rows:
        grouped.setdefault(monday(row.week), []).append(row)
    previous = None
    result = []
    for day, group in sorted(grouped.items()):
        missing = sorted(expected - {r.channel for r in group})
        qty = None if missing or any(r.quantity is None for r in group) else sum(r.quantity for r in group)
        amt = None if missing or any(r.amount is None for r in group) else sum(r.amount for r in group)
        prior = result[-1] if previous and (day - previous).days == 7 else None
        change = rate = None
        if prior is not None and qty is not None and prior.units is not None:
            change = qty - prior.units
            if prior.units > 0:
                rate = (change * 100 / prior.units).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        result.append(Point(week=group[0].week, units=qty, revenue=amt, average_cny=mean(qty, amt),
                            evidence_ids=[r.evidence_id for r in group], missing_channels=missing, change_units=change,
                            growth_rate=rate, previous_evidence_ids=prior.evidence_ids if prior else ()))
        previous = day
    return tuple(result)


def series(snapshot, sku, channel=None, *, include_totals: bool = True):
    require(snapshot.catalog.grant.evidence, "未授权周表资料")
    snapshot.catalog.view(sku)
    rows = [r for r in snapshot.catalog.retail.get(sku, ()) if channel is None or r.channel == channel]
    rows.sort(key=lambda r: (monday(r.week), r.channel))
    channels = sorted({r.channel for r in rows})
    require(len({(monday(r.week), r.channel) for r in rows}) == len(rows), "重复渠道周")
    return Series(sku=sku, observations=rows, totals=_points(rows, set(channels)) if include_totals else (),
                  channels={c: _points([r for r in rows if r.channel == c], {c}) for c in channels})


def compare_series(own: Series, other: Series) -> tuple[Difference, ...]:
    rates = {(s.sku, monday(p.week), c): p.growth_rate
             for s in (own, other) for c, points in s.channels.items() for p in points}
    right = {(monday(r.week), r.channel): r for r in other.observations}
    differences = []
    for row in own.observations:
        peer = right.get((monday(row.week), row.channel))
        if peer is None:
            continue
        a, b = mean(row.quantity, row.amount), mean(peer.quantity, peer.amount)
        differences.append(Difference(
            week=row.week, channel=row.channel, evidence_ids=(row.evidence_id, peer.evidence_id),
            own_growth_rate=rates[own.sku, monday(row.week), row.channel],
            other_growth_rate=rates[other.sku, monday(peer.week), peer.channel],
            own_minus_other_units=None if None in (row.quantity, peer.quantity) else row.quantity - peer.quantity,
            other_minus_own_cny=None if None in (a, b) else
            (peer.amount / peer.quantity - row.amount / row.quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))
    return tuple(differences)
