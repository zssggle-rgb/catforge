"""MR-03. One authorized membership set for category, market, field and SKU views."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from .catalog import ProductScope, Record, Scope, Selector, Text, canonical_hash, require
from .categories import RoutingError
from .choices import ChoiceScope
from .release import Snapshot
from .retail import mean, price_band
from .semantic import Edition, Membership, Profile


class MarketFilter(Record):
    market: Text | None = Field(None, description="基础市场全名。选战场或价格带前先查品类目录")
    fields: tuple[Text, ...] = Field((), max_length=2, description="同一基础市场的一个或两个战场编码")
    operation: Literal["intersection", "union", "left_only", "right_only"] = "intersection"
    coverage: Literal["all", "base_only", "unassigned", "conflict"] = "all"
    sku: Text | None = Field(None, max_length=256, description="单款反查，返回全部直接关联的战场及选购问题")
    lookup: Literal["sku", "model"] = "sku"
    channel: Text | None = Field(None, description="价格带依据指定渠道和分界业务期的周成交均价")
    band: Text | None = Field(None, description="该市场已发布的价格带标签，须传 channel")

    @model_validator(mode="after")
    def coherent(self):
        require(not self.fields or (self.market and len(set(self.fields)) == len(self.fields)), "请指定市场及不同战场")
        require(self.operation == "intersection" or len(self.fields) == 2, "集合比较需要两个战场")
        require(self.coverage == "all" or not self.fields, "请单独查询覆盖缺口")
        require(self.coverage not in ("unassigned", "conflict") or not self.market, "待核机型没有确定市场")
        require(not self.band or (self.channel and self.market), "按价格带查询须指定市场和渠道")
        require(self.lookup == "sku" or self.sku, "缺少完整型号")
        require(not self.sku or (not self.market and self.coverage == "all"), "单款反查不接受市场或覆盖筛选")
        return self


class EntryQuestion(Record):
    node: Text
    role: Text
    factor: Text
    question: Text


class Participation(Record):
    node: Text
    code: Text
    name: Text
    role: str | None
    basis: str | None
    questions: tuple[EntryQuestion, ...]


class MarketMember(Record):
    sku: Text
    model: Text
    brand: str | None
    node: Text
    source: Literal["graph", "supplement", "unassigned", "conflict"]
    market: Text | None = None
    market_node: Text | None = None
    evidence_id: str | None = None
    fields: tuple[Participation, ...] = ()
    price_cny: Decimal | None = None
    price_evidence: Text | None = None
    band: Text | None = None


class Battlefield(Record):
    code: Text
    name: Text
    node: Text
    example_sku: Text | None
    example: EntryQuestion | None
    count: int


class Segment(Record):
    name: Text
    spec_fields: tuple[Text, ...]
    specs: tuple[tuple[Text, ...], ...]
    cuts_cny: tuple[int, ...] | None
    labels: tuple[Text, ...] | None
    count: int
    priced: int | None
    supplement: int
    with_fields: int
    fields: tuple[Battlefield, ...]


class Overlap(Record):
    intersection: int
    union: int
    left_only: int
    right_only: int


class MarketMap(Record):
    question_id: Literal["MR-03"] = "MR-03"
    method_version: Literal["1.0"] = "1.0"
    scope: Scope | ChoiceScope | ProductScope
    version: Text
    edition: Edition
    coverage: Literal["authorized_subset"] = "authorized_subset"
    selection: MarketFilter
    authorized: int
    unassigned: int
    conflicts: int
    price_period: Text | None
    channels: tuple[Text, ...]
    band_basis: Text | None
    weekly_version: Text | None
    markets: tuple[Segment, ...]
    overlap: Overlap | None
    matches: int
    members: tuple[MarketMember, ...]


def _participation(profile: Profile, member: Membership) -> Participation:
    # The same question can have several criteria or selling points. Count it once per field.
    links = [r for r in profile.relations if r.name == "购买问题支持入场" and r.source == member.node]
    questions = {q.node: q for q in profile.questions}
    matched = {}
    for r in links:
        q = questions.get(r.target)
        require(q and q.market == member.market and r.evidence.get("field") == member.field
                and r.evidence.get("question") == q.number, "选购问题与战场不符")
        matched[q.node] = EntryQuestion(node=q.node, role=q.role, factor=q.factor, question=q.text)
    return Participation(node=member.node, code=member.field, name=member.name, role=member.role,
                         basis=member.basis, questions=[matched[k] for k in sorted(matched)])


def _member(snapshot: Snapshot, sku: str, channel: str | None) -> MarketMember:
    product = snapshot.catalog.view(sku)
    data = dict(sku=sku, brand=product.brand, model=product.model, node=product.node)
    profile = snapshot.knowledge.profiles.get(sku, Profile())
    bases, fields = {}, {}
    for item in profile.memberships:
        require(item.sku == sku, "市场成员归属错误")
        bucket, key = (fields, item.field) if item.field else (bases, item.node)
        if bucket.setdefault(key, item) != item:
            return MarketMember(**data, source="conflict")
    if not bases and not fields:
        return MarketMember(**data, source="unassigned")
    if len(bases) != 1:
        return MarketMember(**data, source="conflict")
    base, = bases.values()
    supplement = "battlefield" not in profile.covered
    if any(supplement or f.market != base.market for f in fields.values()):
        return MarketMember(**data, source="conflict")
    areas = [_participation(profile, fields[k]) for k in sorted(fields)]
    bands = snapshot.market_bands
    if channel and bands and base.market in bands.cuts:
        for w in snapshot.catalog.retail.get(sku, ()):
            if w.week == bands.period and w.channel == channel and w.quantity and w.amount:
                data.update(price_cny=mean(w.quantity, w.amount), price_evidence=w.evidence_id,
                            band=price_band(w, bands.cuts[base.market], bands.labels[base.market]))
    return MarketMember(**data, source="supplement" if supplement else "graph", market=base.market,
                        market_node=base.node, evidence_id=base.basis, fields=areas)


def _segment(snapshot, name, members, channel):
    index, basis = snapshot.knowledge, snapshot.market_bands
    counts, definitions, examples = defaultdict(int), {}, {}
    specs = {}
    nodes = set()
    for row in members:
        profile = index.profiles[row.sku]
        definition = profile.definitions.get(row.market_node)
        if definition:
            nodes.add(definition.node)
            require(len(nodes) == 1, "同名市场定义冲突")
            specs = definition.attributes
        for area in row.fields:
            counts[area.code] += 1
            entry = (area.name, area.node)
            require(definitions.setdefault(area.code, entry) == entry, "战场定义冲突")
            # The global editorial summary may describe other SKUs or rank the full catalog.
            # Use a real linked question from the caller's authorized set instead.
            if area.questions:
                examples.setdefault(area.code, (row.sku, area.questions[0]))
    fields = [Battlefield(code=k, name=v[0], node=v[1], count=counts[k],
                          example_sku=examples[k][0] if k in examples else None,
                          example=examples[k][1] if k in examples else None)
              for k, v in sorted(definitions.items())]
    return Segment(name=name, count=len(members), with_fields=sum(bool(m.fields) for m in members),
                   priced=sum(m.price_cny is not None for m in members) if channel else None,
                   supplement=sum(m.source == "supplement" for m in members), fields=fields,
                   spec_fields=specs.get("spec_fields") or (), specs=specs.get("specs") or (),
                   cuts_cny=basis.cuts.get(name) if basis else None, labels=basis.labels.get(name) if basis else None)


def _filter(rows, query, markets):
    if query.market:
        market = next((m for m in markets if m.name == query.market), None)
        if not market or not set(query.fields) <= {f.code for f in market.fields}:
            raise RoutingError("未找到授权市场或战场，请先查询品类目录。")
        rows = [m for m in rows if m.market == query.market]
        if query.band:
            if not market.cuts_cny or query.band not in market.labels:
                raise RoutingError("请使用本市场已发布的价格带标签。")
            if not market.priced:
                raise RoutingError("本市场该渠道没有可用于分档的同周成交均价。")
            rows = [m for m in rows if m.band == query.band]
    if query.coverage == "base_only":
        rows = [m for m in rows if m.market and not m.fields]
    elif query.coverage != "all":
        rows = [m for m in rows if m.source == query.coverage]
    if not query.fields:
        return rows, None
    sets = [{m.sku for m in rows if any(f.code == code for f in m.fields)} for code in query.fields]
    if len(sets) == 1:
        return [m for m in rows if m.sku in sets[0]], None
    a, b = sets
    groups = dict(intersection=a & b, union=a | b, left_only=a - b, right_only=b - a)
    overlap = Overlap(**{k: len(v) for k, v in groups.items()})
    return [m for m in rows if m.sku in groups[query.operation]], overlap


def available(snapshot: Snapshot) -> bool:
    grant = snapshot.catalog.grant
    return bool(grant.own and grant.evidence and "battlefield" in snapshot.knowledge.versions)


def resolve_market_sku(snapshot: Snapshot, sku: str, lookup: Literal["sku", "model"]) -> str:
    matches = [match for role in ("own", "competitor") for match in snapshot.catalog.matching(
        Selector(role=role, lookup=lookup, value=sku))]
    if len(matches) != 1:
        raise RoutingError("未找到唯一机型，请核对品类、完整型号或授权 SKU。")
    return matches[0]


def read_market_map(snapshot: Snapshot, selection: MarketFilter = MarketFilter(), *,
                    version: str | None = None) -> MarketMap:
    """Full authorized result for MR-04 and PR-06. Counts are independent of MCP pagination."""
    snapshot.check_current()
    if not available(snapshot) or version not in (None, snapshot.version):
        raise RoutingError("当前市场图不可用或版本已切换，请重新查询。")
    bands = snapshot.market_bands
    if selection.channel and (not bands or selection.channel not in bands.channels):
        raise RoutingError("该渠道没有同版价格带依据。")
    if selection.channel and (not snapshot.weekly_edition or bands.period not in snapshot.weekly_edition.weeks):
        raise RoutingError("周成交窗口未覆盖价格带业务期，请移除渠道和价格带条件查看市场目录。")
    catalog = snapshot.catalog
    allowed = (catalog.grant.own | catalog.grant.competitors) & catalog.products.keys()
    rows = [_member(snapshot, sku, selection.channel) for sku in sorted(allowed)]
    groups = defaultdict(list)
    for m in rows:
        if m.market:
            groups[m.market].append(m)
    markets = [_segment(snapshot, k, v, selection.channel) for k, v in sorted(groups.items())]
    markets.sort(key=lambda m: -m.count)
    if selection.sku:
        resolved = resolve_market_sku(snapshot, selection.sku, selection.lookup)
        selection = selection.model_copy(update={"sku": resolved, "lookup": "sku"})
        selected, overlap = [m for m in rows if m.sku == resolved], None
    else:
        selected, overlap = _filter(rows, selection, markets)
    result = MarketMap(scope=snapshot.scope, version=snapshot.version, edition=snapshot.knowledge.versions["battlefield"],
                       selection=selection, authorized=len(rows), markets=markets, matches=len(selected),
                       members=selected, overlap=overlap, unassigned=sum(m.source == "unassigned" for m in rows),
                       conflicts=sum(m.source == "conflict" for m in rows), channels=bands.channels if bands else (),
                       price_period=bands.period if bands else None,
                       weekly_version=snapshot.weekly_edition.version if snapshot.weekly_edition else None,
                       band_basis="band_basis:" + canonical_hash(bands.model_dump(mode="json")) if bands else None)
    snapshot.check_current()
    return result
