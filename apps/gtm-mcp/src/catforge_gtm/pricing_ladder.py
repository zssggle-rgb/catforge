"""PS-03 portfolio pricing ladder using one verified MR-04 week and channel."""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from itertools import pairwise
from math import ceil, floor
from typing import Literal

from .catalog import ProductScope, Record, Text, Weekly, require
from .consumer_map import read_consumer_map
from .market_size import MarketStudy, SizingFilter, Totals, observed_totals, price_basis_available
from .portfolio import Portfolio, read_portfolio
from .product_layout import LayoutCombination, ProductLayout, project_product_layout
from .product_value import read_product_value_map
from .release import Snapshot
from .retail import WeeklyEdition, price_band

CENT = Decimal("0.01")


class PricingMember(Record):
    sku: Text
    model: Text
    brand: str | None
    role: Literal["own", "competitor"]
    in_brand_scope: bool
    market: str | None
    series: str | None
    series_evidence_ids: tuple[Text, ...]
    band: str | None
    transaction: Weekly | None
    price_cny: Decimal | None
    compare_transaction: Weekly | None
    compare_price_cny: Decimal | None
    channel_gap_cny: Decimal | None
    pairs: tuple[LayoutCombination, ...]


class PriceTier(Record):
    market: Text
    band: Text
    lower_cny: int | None
    upper_cny: int | None
    observed_market: Totals
    selected_own: tuple[Text, ...]
    market_members: tuple[Text, ...]


class PromotionReference(Record):
    minimum_cny: Decimal
    maximum_cny: Decimal
    basis: Literal["between_observed_adjacent_prices"] = "between_observed_adjacent_prices"


class AdjacentModels(Record):
    market: Text
    brand: str | None
    series: Text | None
    basis: Literal["confirmed_series", "brand_market_reference"]
    lower_sku: Text
    upper_sku: Text
    gap_cny: Decimal
    shared_value_needs: tuple[tuple[Text, Text], ...]
    lower_observed_only: tuple[tuple[Text, Text], ...]
    upper_observed_only: tuple[tuple[Text, Text], ...]
    coverage: Literal["both_linked", "unknown"]
    alternate_order: Literal["same", "ties_or_reverses", "unknown"]
    promotion_reference: PromotionReference | None


class SeriesRange(Record):
    market: Text
    brand: str | None
    series: Text | None
    priced_skus: tuple[Text, ...]
    lowest_observed_cny: Decimal
    highest_observed_cny: Decimal


class PricingLadder(Record):
    question_id: Literal["PS-03"] = "PS-03"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition
    week: Text
    channel: Text
    compare_channel: str | None
    brand: str | None
    source_methods: dict[Text, Text]
    price_period: str | None
    band_basis: str | None
    portfolio_observed: Totals
    market_observed: Totals
    members: dict[Text, PricingMember]
    tiers: tuple[PriceTier, ...]
    series_ranges: tuple[SeriesRange, ...]
    brand_market_ranges: tuple[SeriesRange, ...]
    adjacent: tuple[AdjacentModels, ...]
    values: dict[Text, Text]
    needs: dict[Text, Text]
    unknown_market: tuple[Text, ...]
    unknown_band: tuple[Text, ...]
    own_unknown_series: tuple[Text, ...]
    own_unpaired_prices: tuple[Text, ...]
    normal_and_promotion_checks: tuple[Text, ...]


def price_ratio(row):
    if row and row.quantity is not None and row.quantity > 0 and row.amount is not None and row.amount > 0:
        return Fraction(row.amount) / Fraction(row.quantity)
    return None


def _price(row):
    return row.amount / row.quantity if price_ratio(row) is not None else None


def _price_groups(members):
    series, brand_market = defaultdict(list), defaultdict(list)
    for row in members.values():
        if row.in_brand_scope and row.market and row.brand and row.band and row.price_cny is not None:
            brand_market[row.market, row.brand, None].append(row)
            if row.series:
                series[row.market, row.brand, row.series].append(row)
    return tuple({key: sorted(items, key=lambda row: (price_ratio(row.transaction), row.sku)) for key, items in groups.items()}
                 for groups in (series, brand_market))


def _ordered_pairs(groups, basis):
    for (market, brand, series), items in groups.items():
        for low, high in pairwise(items):
            if basis == "brand_market_reference" and low.series and high.series:
                continue
            left, right = ({(pair.value, pair.need) for pair in row.pairs} for row in (low, high))
            known = bool(left and right)
            alt_low, alt_high = price_ratio(low.compare_transaction), price_ratio(high.compare_transaction)
            ordering = ("unknown" if alt_low is None or alt_high is None else
                        "ties_or_reverses" if alt_high <= alt_low else "same")
            # Reference interval uses cent increments strictly inside the observed price gap.
            first = (floor(price_ratio(low.transaction) * 100) + 1) * CENT
            last = (ceil(price_ratio(high.transaction) * 100) - 1) * CENT
            preview = PromotionReference(minimum_cny=first, maximum_cny=last) if known and first <= last else None
            yield AdjacentModels(market=market, brand=brand, series=series, basis=basis,
                                 lower_sku=low.sku, upper_sku=high.sku,
                                 gap_cny=(high.price_cny - low.price_cny).quantize(CENT, rounding=ROUND_HALF_UP),
                                 shared_value_needs=sorted(left & right), lower_observed_only=sorted(left-right) if known else (),
                                 upper_observed_only=sorted(right-left) if known else (),
                                 coverage="both_linked" if known else "unknown", alternate_order=ordering,
                                 promotion_reference=preview)


def _ranges(groups):
    return tuple(SeriesRange(market=market, brand=brand, series=series,
                             priced_skus=tuple(row.sku for row in group), lowest_observed_cny=group[0].price_cny,
                             highest_observed_cny=group[-1].price_cny)
                 for (market, brand, series), group in groups.items())


def build_pricing_ladder(study: MarketStudy, portfolio: Portfolio, layout: ProductLayout,
                        *, compare_channel: str | None = None) -> PricingLadder:
    edition = study.weekly_edition
    market_map = study.market_map
    scope = ProductScope.model_validate(market_map.scope.model_dump(include=set(ProductScope.model_fields)))
    channel = layout.channel
    require(study.windows.current == (layout.week,) and study.windows == portfolio.windows
            and edition == portfolio.weekly_edition and edition.version == layout.weekly_version
            and market_map.version == portfolio.version == layout.version and scope == portfolio.scope == layout.scope,
            "价格体系依赖同品类、同周、同版布局和组合")
    require(compare_channel is None or compare_channel in study.channels and compare_channel != channel,
            "对照渠道须为其他已发布渠道")
    source = next((entry for entry in portfolio.channels if entry.channel == channel), None)
    require(source is not None, "缺少指定渠道的组合结果")
    market = {row.sku: row for row in market_map.members}
    require(len(market) == market_map.authorized == len(market_map.members)
            and market.keys() == layout.members.keys(), "布局和市场成员不一致")
    scope_models = {member.sku: member for member in portfolio.members}
    require(len(scope_models) == len(portfolio.members) and scope_models.keys() <= market.keys(), "组合超出品类成员范围")
    rows = [row for row in study.observations if row.week == layout.week]
    ledger = {(row.sku, row.channel): row for row in rows}
    require(len(ledger) == len(rows) and all(row.sku in market for row in rows), "成交重复或超出授权市场")
    bands = price_basis_available(study, market_map.members, channel)
    segments = {s.name: s for s in market_map.markets if bands and s.cuts_cny and s.labels}
    members = {}
    by_tier = defaultdict(list)
    for sku, node in layout.members.items():
        selected = sku in scope_models
        require(node.sku == sku and node.model == market[sku].model and node.market == market[sku].market
                and selected == (node.role == "own" and (portfolio.brand is None or market[sku].brand == portfolio.brand)),
                "授权本品角色不一致")
        txn, compare = ledger.get((sku, channel)), ledger.get((sku, compare_channel))
        segment = segments.get(node.market)
        expected_band = price_band(txn, segment.cuts_cny, segment.labels) if segment and txn else None
        require(node.band == expected_band and node.price_evidence == (txn.evidence_id if txn else None),
                "布局与同版渠道成交或价带不一致")
        current, other = _price(txn), _price(compare)
        delta = (current - other).quantize(CENT, rounding=ROUND_HALF_UP) if current is not None and other is not None else None
        members[sku] = PricingMember(sku=sku, model=node.model, brand=market[sku].brand, role=node.role,
                                     in_brand_scope=selected, market=node.market, series=node.series,
                                     series_evidence_ids=tuple(item.evidence_id for item in node.series_sources),
                                     band=node.band, transaction=txn, price_cny=current, compare_transaction=compare,
                                     compare_price_cny=other, channel_gap_cny=delta, pairs=node.pairs)
        if node.market and node.band:
            by_tier[node.market, node.band].append(sku)

    tiers = []
    for segment in segments.values():
        for i, band in enumerate(segment.labels or ()):
            cohort = tuple(by_tier[segment.name, band])
            cuts = segment.cuts_cny or ()
            tiers.append(PriceTier(market=segment.name, band=band, lower_cny=cuts[i-1] if i else None,
                                   upper_cny=cuts[i] if i < len(cuts) else None,
                                   observed_market=observed_totals([ledger[sku, channel] for sku in cohort if (sku, channel) in ledger], len(cohort)),
                                   selected_own=tuple(sku for sku in cohort if sku in scope_models), market_members=cohort))
    checks = ("常规价按本款现行有效价单和同档价差核定，观察成交带作为参考。",
              "双方同题依据完整且有价差时，活动参考区间取两款观察价之间的分级价位。核准后还需符合实际权益、成本及价序。",
              "保留各渠道同款的可比条件。无法核定系列、价带或功能差异时保留待核，并复核实际到手价。")
    series, brand_market = _price_groups(members)
    adjacent = (*_ordered_pairs(series, "confirmed_series"), *_ordered_pairs(brand_market, "brand_market_reference"))
    return PricingLadder(version=layout.version, scope=scope, weekly_edition=edition, week=layout.week,
                         channel=channel, compare_channel=compare_channel, brand=portfolio.brand,
                         source_methods={"MR-04": study.method_version, "BA-04": portfolio.method_version,
                                         "PR-04": layout.method_version},
                         price_period=layout.price_period, band_basis=layout.band_basis,
                         portfolio_observed=source.own.current, market_observed=source.market.current,
                         members=members, tiers=tiers, series_ranges=_ranges(series),
                         brand_market_ranges=_ranges(brand_market), adjacent=adjacent,
                         values=layout.values, needs=layout.needs, unknown_market=layout.unknown_market,
                         unknown_band=layout.unknown_band,
                         own_unknown_series=tuple(sku for sku in scope_models if not layout.members[sku].series),
                         own_unpaired_prices=tuple(sku for sku in scope_models if members[sku].channel_gap_cny is None),
                         normal_and_promotion_checks=checks)


def read_pricing_ladder(snapshot: Snapshot, study: MarketStudy, *, channel: str, brand: str | None = None,
                        compare_channel: str | None = None) -> PricingLadder:
    selection = SizingFilter(week=study.windows.current[-1])
    product = read_product_value_map(snapshot, selection, version=study.market_map.version)
    consumer = read_consumer_map(snapshot, selection, version=study.market_map.version)
    portfolio = read_portfolio(snapshot, study, brand=brand, channel=channel)
    layout = project_product_layout(snapshot, study, product, consumer, channel)
    return build_pricing_ladder(study, portfolio, layout, compare_channel=compare_channel)
