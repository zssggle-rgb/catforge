"""PR-06. Compare like-for-like declared capabilities within an authorized MR-03 price band."""

from collections import Counter, defaultdict
from typing import Annotated, Literal

from pydantic import Field

from .catalog import MAX_OWN, Material, ProductScope, Record, Selector, Text, canonical_hash, known, require
from .conditions import Check, Dimension, Drawer, check_condition
from .definition import ProductDefinition, read_product_definitions
from .knowledge import Knowledge, ParameterInfo, read_products
from .market import MarketFilter, MarketMap, MarketMember, read_market_map
from .retail import mean, price_band
from .semantic import Edition

InstallationCondition = Annotated[Dimension | Drawer, Field(discriminator="metric")]
DRAWER = Drawer(metric="drawer_removal_90")
MIN_OBSERVED = 3

# Codes from the refrigerator's T2 parameter dictionary. These describe choices and
# registration scope. They cannot order products by performance.
REGISTRATION_FIELDS = (
    "refrigerator_type", "refrigeration", "tem_control", "ice_maker", "energy_level",
    "power_consumption", "refrigerating_capacity",
)


class ReferenceMember(Record):
    sku: Text
    model: Text
    price_evidence: Text
    market_evidence: str | None


class RecordedConfiguration(Record):
    field: Text
    definition: ParameterInfo | None
    target: tuple[Material, ...]
    peer_counts: dict[str, int]
    unknown_peers: int
    status: Literal["descriptive", "not_comparable", "insufficient"]


class PeerCheck(Record):
    sku: Text
    check: Check


class Capability(Record):
    target: Check
    peer_checks: tuple[PeerCheck, ...]
    passed: int
    failed: int
    unknown: int
    benchmark: Literal["pass", "fail"] | None
    status: Literal["leading", "comparable", "lagging", "not_comparable", "insufficient"]
    confidence: Literal["conditional", "insufficient"]
    reason: Text


class ProductBenchmark(Record):
    question_id: Literal["PR-06"] = "PR-06"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    status: Literal["ok", "partial", "unavailable"]
    definition: ProductDefinition
    market: MarketMember
    market_edition: Edition
    channel: Text
    price_period: Text
    weekly_version: Text
    band_basis: Text
    peers: tuple[ReferenceMember, ...]
    same_market_without_band: int
    configurations: tuple[RecordedConfiguration, ...]
    capabilities: tuple[Capability, ...]


class NoBandTable(Record):
    """Separate profile result. Never pass a missing MR-03 release to PR-02 or PI-02."""

    question_id: Literal["PR-06"] = "PR-06"
    method_version: Literal["1.0"] = "1.0"
    status: Literal["unavailable"] = "unavailable"
    reason: Literal["no_band_table"] = "no_band_table"
    version: Text
    scope: ProductScope
    market_edition: Edition
    market: MarketMember
    channel: Text
    definition: ProductDefinition | None
    checks: tuple[Check, ...]


class BandMember(Record):
    sku: Text
    node: Text
    model: Text
    market: Text
    band: Text | None
    price_evidence: Text | None
    evidence_id: str | None


class ReferenceScope(Record):
    """All assigned members of the target market, before selecting a band."""

    question_id: Literal["MR-03"] = "MR-03"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    channel: Text
    price_period: Text
    weekly_version: Text
    band_basis: Text
    members: tuple[BandMember, ...]


def _verify_price(snapshot, member, channel):
    """Check the MR-03 assignment against this release, including omitted or stale prices."""
    bands = snapshot.market_bands
    price = (None, None, None)
    if channel and member.market in bands.cuts:
        rows = [w for w in snapshot.catalog.retail.get(member.sku, ())
                if w.channel == channel and w.week == bands.period]
        require(len(rows) <= 1 and all(w.sku == member.sku for w in rows), "分档周成交记录重复或机型错位")
        if rows and rows[0].quantity and rows[0].amount:
            row = rows[0]
            price = (mean(row.quantity, row.amount), row.evidence_id,
                     price_band(row, bands.cuts[member.market], bands.labels[member.market]))
    require(price == (member.price_cny, member.price_evidence, member.band), "分档周成交依据不一致")


def _complete_map(snapshot, channel, version):
    result = read_market_map(snapshot, MarketFilter(channel=channel), version=version)
    catalog = snapshot.catalog
    authorized = (catalog.grant.own | catalog.grant.competitors) & catalog.products.keys()
    require(result.selection == MarketFilter(channel=channel) and result.version == snapshot.version
            and result.scope == snapshot.scope and result.edition == snapshot.knowledge.versions["battlefield"]
            and result.matches == result.authorized == len(result.members) == len(authorized)
            and {m.sku for m in result.members} == authorized, "同档对照需要同版完整的授权市场成员")
    if channel:
        bands = snapshot.market_bands
        require(bands.facts == result.scope.fact_manifest_hash and bands.battle == result.edition.manifest_sha256
                and result.price_period == bands.period and result.weekly_version == snapshot.weekly_edition.version
                and result.channels == bands.channels and channel in result.channels
                and result.band_basis == "band_basis:" + canonical_hash(bands.model_dump(mode="json")),
                "分档依据或业务周不匹配")
    for m in result.members:
        item = catalog.view(m.sku)
        require((m.node, m.model, m.brand) == (item.node, item.model, item.brand)
                and (m.source in ("graph", "supplement")) == bool(m.market)
                and (m.band is None or (channel and m.market and m.price_evidence and m.price_cny)),
                "市场成员或分档证据不一致")
        _verify_price(snapshot, m, channel)
    return result


def _check_definition(definition, row, market_map):
    p = definition.product
    require(definition.scope == market_map.scope and definition.version == market_map.version
            and definition.editions.get("battlefield") == market_map.edition
            and (p.sku, p.node, p.model, p.brand) == (row.sku, row.node, row.model, row.brand),
            "产品定义与市场成员不一致")


def read_benchmark_profile(snapshot, selector: Selector, *, channel: str, version: str | None = None,
                           conditions: tuple[InstallationCondition, ...] = ()
                           ) -> tuple[ProductBenchmark | NoBandTable, ReferenceScope | None]:
    """One MCP view, two independent evidence paths on the same snapshot."""
    require(snapshot.scope.category_code == "REFRIGERATOR", "当前仅支持冰箱同档验证")
    require(len({c.metric for c in conditions}) == len(conditions), "同一安装条件重复")
    if snapshot.market_bands is not None:
        market_map = _complete_map(snapshot, channel, version)
        result, = _from_map(snapshot, [selector], market_map, conditions).values()
        members = tuple(BandMember(**m.model_dump(include=set(BandMember.model_fields))) for m in market_map.members
                        if m.market and m.market == result.market.market)
        return result, ReferenceScope(version=market_map.version, channel=market_map.selection.channel,
                                      price_period=market_map.price_period, weekly_version=market_map.weekly_version,
                                      band_basis=market_map.band_basis, members=members)

    # A missing release is not an empty reference group. Keep the requested
    # channel as context only. No alternate channel or week is queried.
    market_map = _complete_map(snapshot, None, version)
    sku = snapshot.catalog.resolve_sku(selector)
    row = next(m for m in market_map.members if m.sku == sku)
    definition, checks = None, ()
    if conditions:
        definition = read_product_definitions(snapshot, [selector], version=market_map.version)[sku]
        _check_definition(definition, row, market_map)
        product = read_products(snapshot, [selector], version=definition.version).products[sku]
        require(product.identity == definition.product, "产品原文与目标机型不一致")
        checks = tuple(check_condition(product, c) for c in conditions)
    snapshot.check_current()
    return NoBandTable(version=market_map.version, scope=market_map.scope, market_edition=market_map.edition,
                       market=row, channel=channel, definition=definition, checks=checks), None


def _parameter_rows(product: Knowledge):
    rows = defaultdict(list)
    for material in product.materials:
        if material.kind == "parameter":
            rows[material.label].append(material)
    return rows


def _registered_value(rows):
    values = {(type(value).__name__, str(value)) for m in rows if (value := known(m.value)) is not None}
    return next(iter(values))[1] if len(values) == 1 else None


def _configurations(target: Knowledge, peers: list[Knowledge]):
    target_rows = _parameter_rows(target)
    peer_rows = [_parameter_rows(peer) for peer in peers]
    for field in REGISTRATION_FIELDS:
        materials = tuple(target_rows[field])
        definition = target.parameters.get(field)
        counts = Counter()
        for rows in peer_rows:
            if (value := _registered_value(rows[field])) is not None:
                counts[value] += 1
        status = "insufficient"
        if _registered_value(materials) is not None:
            # A valid categorical registration describes configuration, while units or
            # test-standard gaps explicitly bar comparison even if both sides have values.
            # The dictionary cannot certify a shared energy standard or consumption test procedure.
            descriptive = (definition and definition.status == "已确认"
                           and field not in ("energy_level", "power_consumption")
                           and (field != "refrigerating_capacity" or known(definition.unit)))
            status = "descriptive" if descriptive else "not_comparable"
        yield RecordedConfiguration(field=field, definition=definition, target=materials, status=status,
                                    peer_counts=dict(sorted(counts.items())) if status == "descriptive" else {},
                                    unknown_peers=len(peers) - sum(counts.values()))


def _capability(target: Check, peers: tuple[PeerCheck, ...], band: str | None):
    counts = Counter(p.check.status for p in peers)
    passed, failed, unknown = (counts[k] for k in ("pass", "fail", "unknown"))
    status, reason, benchmark = "insufficient", "证据不足", None
    if band is None:
        status, reason = "not_comparable", "本款缺少同档归属，无法建立参考组"
    elif target.status == "unknown":
        reason = "本款原文存在冲突" if target.reason == "conflicting" else "本款缺少同条件可核原文"
    elif passed + failed < max(MIN_OBSERVED, (len(peers) + 1) // 2):
        reason = "同条件可判断的参考款少于三款或不足参考组半数"
    elif passed == failed:
        status, reason = "not_comparable", "参考组已知证据没有多数结论"
    else:
        benchmark = "pass" if passed > failed else "fail"
        status = "comparable" if target.status == benchmark else "leading" if target.status == "pass" else "lagging"
        reason = "按同一明确条件对照参考组已知结果的多数"
    return Capability(target=target, peer_checks=peers, passed=passed, failed=failed, unknown=unknown,
                      benchmark=benchmark, status=status, reason=reason,
                      confidence="conditional" if benchmark else "insufficient")


def read_product_benchmarks(snapshot, selectors: list[Selector], *, channel: str, version: str | None = None,
                            conditions: tuple[InstallationCondition, ...] = ()) -> dict[str, ProductBenchmark]:
    """Reuse one MR-03 read and one T2 read for all selected products in the authorized cohort."""
    require(snapshot.scope.category_code == "REFRIGERATOR", "当前仅支持冰箱同档验证")
    require(len({c.metric for c in conditions}) == len(conditions), "同一安装条件重复")
    return _from_map(snapshot, selectors, _complete_map(snapshot, channel, version), conditions)


def _from_map(snapshot, selectors, market_map, conditions):
    channel = market_map.selection.channel
    definitions = read_product_definitions(snapshot, selectors, version=market_map.version)
    members = {row.sku: row for row in market_map.members}
    cohorts = defaultdict(list)
    unpriced = Counter()
    for row in members.values():
        if row.market and row.band is None:
            unpriced[row.market] += 1
        if row.band is not None:
            cohorts[row.market, row.band].append(row)
    eligible = dict.fromkeys(definitions)
    for sku in definitions:
        row = members[sku]
        _check_definition(definitions[sku], row, market_map)
        eligible.update(dict.fromkeys(p.sku for p in cohorts.get((row.market, row.band), ())))
    own = snapshot.catalog.grant.own
    identities = [Selector(value=sku, role="own" if sku in own else "competitor") for sku in eligible]
    products = {}
    for start in range(0, len(identities), MAX_OWN):
        batch = read_products(snapshot, identities[start:start + MAX_OWN], version=market_map.version)
        require(batch.scope == market_map.scope and batch.editions["battlefield"] == market_map.edition,
                "参考款图谱期次不一致")
        products.update(batch.products)
    criteria = conditions or (DRAWER,)
    results = {}
    for sku, definition in definitions.items():
        row = members[sku]
        peers = [p for p in cohorts.get((row.market, row.band), ()) if p.sku != sku]
        results[sku] = _benchmark(market_map, channel, row, peers, unpriced[row.market], definition, products, criteria)
    snapshot.check_current()
    return results


def _benchmark(market_map: MarketMap, channel, row, peers, unpriced, definition, products, criteria):
    capabilities = []
    target = products[row.sku]
    for condition in criteria:
        checks = tuple(PeerCheck(sku=p.sku, check=check_condition(products[p.sku], condition)) for p in peers)
        capabilities.append(_capability(check_condition(target, condition), checks, row.band))
    status = "unavailable" if row.band is None else "ok" if all(c.benchmark for c in capabilities) else "partial"
    return ProductBenchmark(
        version=market_map.version, scope=market_map.scope, status=status, definition=definition, market=row,
        market_edition=market_map.edition, channel=channel, price_period=market_map.price_period,
        weekly_version=market_map.weekly_version, band_basis=market_map.band_basis, same_market_without_band=unpriced,
        peers=tuple(ReferenceMember(sku=p.sku, model=p.model, price_evidence=p.price_evidence,
                                    market_evidence=p.evidence_id) for p in peers),
        configurations=tuple(_configurations(target, [products[p.sku] for p in peers])), capabilities=tuple(capabilities),
    )
