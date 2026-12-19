"""MR-05, join one authorized product to the MR-04 scopes it participates in."""

from collections import Counter
from decimal import Decimal
from typing import Literal

from .business_performance import Period, summarize_period
from .catalog import ProductScope, Record, Scope, Text, require
from .categories import RoutingError
from .choices import ChoiceScope
from .market import MarketMember, resolve_market_sku
from .market_size import (ChannelSize, CoverageCounts, MarketSlice, MarketStudy, SizingFilter, Windows, channel_sizes,
                          composition, coverage_counts, market_members, read_market_study, share)
from .release import Snapshot
from .retail import WeeklyEdition, monday, series
from .semantic import Edition


class ProductChannel(Record):
    channel: Text
    retail: Period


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
                          version: str | None = None) -> ProductPosition:
    study = read_market_study(snapshot, selection, version=version)
    return position_from_study(snapshot, study, sku, lookup=lookup, channel=channel)


def position_from_study(snapshot: Snapshot, study: MarketStudy, sku: str, *,
                        lookup: Literal["sku", "model"] = "sku", channel: str | None = None) -> ProductPosition:
    require(study.market_map.version == snapshot.version and study.weekly_edition == snapshot.weekly_edition,
            "单款市场位置需使用同版周成交与市场图")
    sku = resolve_market_sku(snapshot, sku, lookup)
    product = next(m for m in study.market_map.members if m.sku == sku)
    if channel and channel not in study.channels:
        raise RoutingError("周表未发布指定渠道。")
    transactions = series(snapshot, sku, channel, include_totals=False)
    weeks = set(study.windows.current)
    end = monday(study.windows.current[-1])
    channels = (channel,) if channel else study.channels
    periods = {name: summarize_period(transactions.channels.get(name, ()), end, len(weeks)) for name in channels}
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
                places.append(ProductPlace(market=product.market, field=field.code if field else None,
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
                           retail=tuple(ProductChannel(channel=name, retail=report) for name, report in periods.items()),
                           places=places)
