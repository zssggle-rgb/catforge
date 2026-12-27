"""Category routing and evidence-bounded monitoring on an immutable collection."""
from dataclasses import replace
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .catalog import Record, Selector, Text, normalized, require
from .release import Snapshot
from .retail import Point, mean, series

MONITOR = "query_monitored_products"
LABELS = {"AC": "空调", "REFRIGERATOR": "冰箱", "TV": "彩电", "ELECTRIC_WATER_HEATER": "电热水器",
          "RANGE_HOOD": "油烟机", "FREEZER": "冰柜", "WASHER": "洗衣机"}


class RoutingError(ValueError):
    """Only fixed, safe scope errors cross the transport boundary."""


class CategoryInput(Record):
    @field_validator("category_code", mode="before")
    @classmethod
    def normalize_category(cls, value):
        if not isinstance(value, str):
            return value
        raw = value.strip()
        return next((k for k, label in LABELS.items() if raw == label), raw.upper())

    category_code: Text | None = Field(default=None, max_length=64,
                                       description="品类代码。可先用 query_monitored_products 列出当前可用范围。")


class MonitorFields(Record):
    product: Text | None = Field(default=None, max_length=256, description="可选，授权 SKU 编码或完整型号")
    lookup: Literal["sku", "model"] = "sku"
    channel: Text | None = Field(default=None, max_length=128)
    offset: int = Field(default=0, ge=0, strict=True)
    limit: int = Field(default=10, ge=1, le=50, strict=True)
    version: Text | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.category_code is None and (self.product or self.channel or self.version or self.offset):
            raise ValueError("请先指定品类")
        return self


class MonitorRequest(MonitorFields, CategoryInput):
    pass


class ExpertMonitorRequest(MonitorRequest):
    """Local expert only. Never extend the public monitoring contract."""
    identity_prompt: Text | None = Field(default=None, max_length=1800)

    @model_validator(mode="after")
    def identity_only(self):
        if self.identity_prompt is not None and self.model_fields_set != {"identity_prompt"}:
            raise ValueError("机型确认不能混入成交查询条件")
        return self


class Subject(Record):
    sku: Text
    model: Text
    brand: str | None
    category_code: Text
    version: Text
    role: Literal["own", "competitor"]


class SubjectMatches(Record):
    matches: tuple[Subject, ...]
    brands: tuple[Text, ...]

    def text(self):
        return f"授权机型候选 {len(self.matches)} 条，仅供核对原文。"


def query_access(snapshots):
    """Use the approved supplementary roster only on monitor and CR-05 routes."""
    result = dict(snapshots)
    for code, snap in snapshots.items():
        catalog = getattr(getattr(snap, "category_pack", None), "query_catalog", None)
        if catalog is not None and catalog is not snap.catalog:
            result[code] = replace(snap, catalog=catalog)
    return result


def expert_monitor(snapshots, query: ExpertMonitorRequest):
    """Return literal candidates including collisions, never a guessed SKU or sales facts."""
    if query.identity_prompt is None:
        return monitor(snapshots, query)
    text = normalized(query.identity_prompt)
    snapshots = query_access(snapshots)
    matches, brands = [], set()
    for code, snap in snapshots.items():
        catalog = snap.catalog
        grant = catalog.grant
        if not grant.evidence:
            continue
        for sku in sorted((grant.own | grant.competitors) & catalog.products.keys()):
            product = catalog.products[sku]
            if product.brand and normalized(product.brand) in text:
                brands.add(product.brand)
            if normalized(product.model) not in text:
                continue
            for role, ids in (("own", grant.own), ("competitor", grant.competitors)):
                if sku in ids:
                    matches.append(Subject(sku=sku, model=product.model, brand=product.brand,
                                           category_code=code, version=snap.version, role=role))
    return SubjectMatches(matches=matches, brands=sorted(brands))


class CategoryInfo(Record):
    category_code: Text
    name: Text
    own_count: int
    competitor_count: int
    weeks: tuple[Text, ...]
    channels: tuple[Text, ...]
    version: Text
    weekly_version: Text
    analysis: Literal["monitor_only", "monitor_and_compare"]


class ChannelWeek(Record):
    channel: Text
    week: Text
    reported_skus: int
    amount_skus: int
    units: Decimal | None
    revenue: Decimal | None
    weighted_price: Decimal | None


class Monitored(Record):
    sku: Text
    model: Text
    brand: str | None
    own: bool
    in_pool: bool | None = None
    channels: dict[Text, tuple[Point, ...]]


class MonitorResult(Record):
    categories: tuple[CategoryInfo, ...]
    summary: Text
    observations: tuple[ChannelWeek, ...] = ()
    products: tuple[Monitored, ...] = ()
    matches: int = 0
    next_offset: int | None = None
    basis: Literal["authorized_reported_only"] = "authorized_reported_only"

    def text(self):
        lines = [self.summary]
        for item in self.categories:
            lines.append(f"{item.name}（{item.category_code}）本品 {item.own_count} 款，竞品 {item.competitor_count} 款。")
        for row in self.observations:
            qty = f"{row.units} 台" if row.units is not None else "销量缺报"
            lines.append(f"{row.week} {row.channel}，{row.reported_skus} 款有销量记录，合计 {qty}。")
        for product in self.products:
            role = "本品" if product.own else "非本品"
            membership = "" if product.in_pool is None else ("，在价格监控池" if product.in_pool else "，未入价格监控池")
            lines.append(f"{product.sku}　{product.brand or ''} {product.model}（{role}{membership}）")
            if len(self.products) == 1:
                for channel, points in product.channels.items():
                    for p in points:
                        qty = "销量未知" if p.units is None else f"{p.units} 台"
                        price = "均价未知" if p.average_cny is None else f"均价 {p.average_cny} 元"
                        lines.append(f"{p.week} {channel}，{qty}，{price}。")
        return "\n".join(lines)


def select(snapshots: dict[str, Snapshot], query) -> Snapshot:
    """Never infer a category from an unauthorized SKU, substring or brand."""
    target = query.category_code
    if target is not None and target not in snapshots:
        raise RoutingError("当前服务没有开放此品类，请先查询品类目录。")
    matches = set()
    for role, value in (("own", getattr(query, "own", None)), ("own", getattr(query, "sibling", None)),
                        ("competitor", getattr(query, "competitor", None))):
        if not value:
            continue
        selector = Selector(role=role, value=value, lookup=query.lookup)
        choices = {k for k, s in snapshots.items() if s.catalog.matching(selector)}
        if target and choices and target not in choices:
            raise RoutingError("机型与指定品类不一致，不能跨品类分析。")
        if not target and len(choices) > 1:
            raise RoutingError("多个品类存在相同型号，请指定 category_code。")
        matches.update(choices if not target else {target})
    if len(matches) > 1:
        raise RoutingError("两个机型不属于同一品类。")
    if not target and not matches and query.version:
        target = next((k for k, s in snapshots.items() if s.version == query.version), None)
    code = target or next(iter(matches), next(iter(snapshots)))
    snap = snapshots[code]
    if query.version and query.version != snap.version:
        raise RoutingError("版本与当前品类不符，请重新查询。")
    if not snap.catalog.grant.own:
        raise RoutingError("该品类没有获准分析的本品，请用 query_monitored_products 查询授权机型和周量价。")
    return snap


def _info(code, snap):
    grant = snap.catalog.grant
    allowed = grant.competitors | grant.own
    require(snap.weekly_edition and grant.evidence, "未授权周表")
    channels = sorted({r.channel for sku in allowed for r in snap.catalog.retail.get(sku, ())})
    return CategoryInfo(category_code=code, name=LABELS.get(code, code), version=snap.version,
                        own_count=len(grant.own), competitor_count=len(grant.competitors), channels=channels,
                        weeks=snap.weekly_edition.weeks, weekly_version=snap.weekly_edition.version,
                        analysis="monitor_and_compare" if grant.own else "monitor_only")


def _aggregate(snap, info, channel):
    grant = snap.catalog.grant
    records = [r for sku in sorted(grant.competitors | grant.own) for r in snap.catalog.retail.get(sku, ())]
    for key in info.channels:
        if channel and key != channel:
            continue
        for week in info.weeks:
            rows = [r for r in records if r.channel == key and r.week == week]
            quantities = {r.sku: r.quantity for r in rows if r.quantity is not None}
            amounts = {r.sku: r.amount for r in rows if r.amount is not None}
            qty = sum(quantities.values()) if quantities else None
            amount = sum(amounts.values()) if amounts else None
            yield ChannelWeek(channel=key, week=week, reported_skus=len(quantities), amount_skus=len(amounts),
                              units=qty, revenue=amount,
                              weighted_price=mean(qty, amount) if quantities.keys() == amounts.keys() else None)


def monitor(snapshots, query: MonitorRequest):
    snapshots = query_access(snapshots)
    code = query.category_code
    if code is None:
        return MonitorResult(categories=[_info(k, s) for k, s in snapshots.items()],
                             summary="以下为已开放品类和获准的机型数。指定品类可查机型及渠道周量价。")
    if code not in snapshots:
        raise RoutingError("该品类未开放。")
    snap = snapshots[code]
    info = _info(code, snap)
    if query.version and query.version != snap.version:
        raise RoutingError("版本已变化，请重新查询品类。")
    if query.channel and query.channel not in info.channels:
        raise RoutingError("所选渠道没有可用的周成交记录，请检查品类目录。")
    catalog = snap.catalog
    if query.product:
        codes = [sku for role in ("own", "competitor") for sku in
                 catalog.matching(Selector(role=role, value=query.product, lookup=query.lookup))]
        if len(codes) > 1:
            raise RoutingError("完整型号有歧义，请使用 SKU 编码。")
    else:
        codes = sorted(catalog.grant.own | catalog.grant.competitors)
    stop = query.offset + query.limit
    rows = []
    for sku in codes[query.offset:stop]:
        item = catalog.view(sku)
        rows.append(Monitored(sku=sku, brand=item.brand, model=item.model, own=sku in catalog.grant.own,
                              in_pool=catalog.in_pool.get(sku),
                              channels=series(snap, sku, query.channel).channels))
    note = "仅统计本次授权机型的实报周量价，缺报保留未知。本品身份与价格监控入池状态分别列示。"
    if not catalog.grant.own:
        note += "该品类没有获准分析的本品，暂不提供本品分析。"
    if not codes:
        note += "在本品类的授权范围内未找到该机型。"
    return MonitorResult(categories=[info], products=rows, matches=len(codes), summary=note,
                         observations=() if query.product else tuple(_aggregate(snap, info, query.channel)),
                         next_offset=stop if stop < len(codes) else None)
