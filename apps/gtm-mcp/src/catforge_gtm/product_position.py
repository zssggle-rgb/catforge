"""MR-05, join one authorized product to the MR-04 scopes it participates in."""

from collections import Counter
from decimal import Decimal
from typing import Literal

from pydantic import model_serializer

from .business_performance import Period, summarize_period
from .catalog import ProductScope, Record, Scope, Text, require
from .categories import RoutingError
from .choices import ChoiceScope
from .market import MarketMember, resolve_market_sku
from .market_size import (ChannelSize, CoverageCounts, MarketSlice, MarketStudy, SizingFilter, Windows, channel_sizes,
                          composition, coverage_counts, market_members, read_market_study, share)
from .position_comparison import PositionComparison, compare_place
from .release import Snapshot
from .retail import WeeklyEdition, monday, series
from .semantic import Edition


class ProductChannel(Record):
    channel: Text
    retail: Period
    previous: Period | None = None

    @model_serializer(mode="wrap")
    def serialize_channel(self, handler):
        value = handler(self)
        if "previous" not in self.model_fields_set:
            value.pop("previous", None)
        return value


class ProductPlace(Record):
    market: Text
    field: Text | None
    label: Text
    coverage: CoverageCounts
    size: ChannelSize
    units_share_pct: Decimal | None
    revenue_share_pct: Decimal | None
    units_rank: int | None
    revenue_rank: int | None
    ranked_units_skus: int
    ranked_revenue_skus: int
    comparison: PositionComparison | None = None

    @model_serializer(mode="wrap")
    def serialize_place(self, handler):
        value = handler(self)
        if self.comparison is None:
            value.pop("comparison", None)
        return value


class ProductPosition(Record):
    question_id: Literal["MR-05"] = "MR-05"
    method_version: Literal["1.0"] = "1.0"
    scope: Scope | ChoiceScope | ProductScope
    version: Text
    edition: Edition
    weekly_edition: WeeklyEdition
    windows: Windows
    product: MarketMember
    role: Literal["own", "competitor"]
    in_pool: bool | None
    retail: tuple[ProductChannel, ...]
    places: tuple[ProductPlace, ...]


def _rank(rows, complete, value, metric):
    valid = [getattr(row, metric) for row in rows if row.key in complete]
    return (1 + sum(peer > value for peer in valid) if value is not None else None), len(valid)


def read_product_position(snapshot: Snapshot, sku: str, selection: SizingFilter = SizingFilter(), *,
                          lookup: Literal["sku", "model"] = "sku", channel: str | None = None,
                          version: str | None = None, position_comparison: bool = False) -> ProductPosition:
    study = read_market_study(snapshot, selection, version=version)
    return position_from_study(snapshot, study, sku, lookup=lookup, channel=channel,
                               position_comparison=position_comparison)


def position_from_study(snapshot: Snapshot, study: MarketStudy, sku: str, *,
                        lookup: Literal["sku", "model"] = "sku", channel: str | None = None,
                        position_comparison: bool = False) -> ProductPosition:
    require(study.market_map.version == snapshot.version and study.weekly_edition == snapshot.weekly_edition,
            "单款市场位置需使用同版周成交与市场图")
    sku = resolve_market_sku(snapshot, sku, lookup)
    product = next((m for m in study.market_map.members if m.sku == sku), None)
    require(product is not None, "授权市场成员中缺少本款")
    if position_comparison:
        snapshot.check_current()
        allowed = (snapshot.catalog.grant.own | snapshot.catalog.grant.competitors) & snapshot.catalog.products.keys()
        roster = study.market_map.members
        item = snapshot.catalog.view(sku)
        require(study.market_map.scope == snapshot.scope and len(roster) == len(allowed)
                and {m.sku for m in roster} == allowed and (product.model, product.brand, product.node)
                == (item.model, item.brand, item.node), "本款身份或授权市场成员不一致")
    if channel and channel not in study.channels:
        raise RoutingError("周表未发布指定渠道。")
    transactions = series(snapshot, sku, channel, include_totals=False)
    weeks = set(study.windows.current)
    end = monday(study.windows.current[-1])
    channels = (channel,) if channel else study.channels
    periods = {name: summarize_period(transactions.channels.get(name, ()), end, len(weeks)) for name in channels}
    previous = {}
    if position_comparison and study.windows.previous:
        prior = monday(study.windows.previous[-1])
        previous = {name: summarize_period(transactions.channels.get(name, ()), prior, len(weeks))
                    for name in channels}
    complete = {}
    for name in channels:
        now = [row for row in study.observations if row.channel == name and row.week in weeks]
        quantities = Counter(row.sku for row in now if row.quantity is not None)
        amounts = Counter(row.sku for row in now if row.amount is not None)
        complete[name] = ({code for code, count in quantities.items() if count == len(weeks)},
                          {code for code, count in amounts.items() if count == len(weeks)})

    places = []
    if product.market:
        for field in (None, *product.fields):
            query = MarketSlice(market=product.market, fields=(field.code,) if field else ())
            members = market_members(study, query)
            coverage = coverage_counts(members)
            for size in channel_sizes(study, members):
                if size.channel not in periods:
                    continue
                retail = periods[size.channel]
                rows = composition(study, members, size, "sku")
                qty, amt = complete[size.channel]
                units_rank, ranked_units = _rank(rows, qty, retail.units, "units")
                revenue_rank, ranked_revenue = _rank(rows, amt, retail.revenue, "revenue")
                comparison = None
                if position_comparison:
                    comparison = compare_place(study, members, size, sku, retail, previous.get(size.channel))
                    require((units_rank, ranked_units, revenue_rank, ranked_revenue) == (
                        comparison.units.current.observed_rank, comparison.units.current.ranked_skus,
                        comparison.revenue.current.observed_rank, comparison.revenue.current.ranked_skus),
                        "单期排名与两期观察口径不一致")
                places.append(ProductPlace(market=product.market, field=field.code if field else None,
                                           comparison=comparison,
                                           label=field.name if field else product.market, coverage=coverage,
                                           size=size, units_share_pct=share(retail.units, size.current.units),
                                           revenue_share_pct=share(retail.revenue, size.current.revenue),
                                           units_rank=units_rank, revenue_rank=revenue_rank,
                                           ranked_units_skus=ranked_units, ranked_revenue_skus=ranked_revenue))
    return ProductPosition(scope=study.market_map.scope, version=study.market_map.version,
                           edition=study.market_map.edition, weekly_edition=study.weekly_edition,
                           windows=study.windows, product=product,
                           role="own" if sku in snapshot.catalog.grant.own else "competitor",
                           in_pool=snapshot.catalog.in_pool.get(sku),
                           retail=tuple(ProductChannel(channel=name, retail=report,
                                                       **({"previous": previous.get(name)} if position_comparison else {}))
                                        for name, report in periods.items()),
                           places=places)
