"""PR-01: authorized brand value, product support, and registered series within one category."""

from collections import defaultdict
from typing import Literal

from .catalog import Material, ProductScope, Record, Text, known, normalized
from .categories import RoutingError
from .market_size import SizingFilter
from .product_value import ProductValueMap, ProductValueMember, read_product_value_map
from .release import Snapshot
from .semantic import Definition, Edition


class SeriesRegistration(Record):
    status: Literal["confirmed", "missing", "conflicting", "unverified"]
    name: Text | None = None
    evidence: tuple[Material, ...] = ()


def read_series(snapshot: Snapshot, sku: str) -> SeriesRegistration:
    # Product dimensions can be used when the owning release actually registers the field.
    # A sub-brand and a model prefix are not product-series registrations.
    field = "product_series"
    rows = tuple(row for row in snapshot.catalog.materials.get(sku, ())
                 if row.kind == "parameter" and row.label == field and known(row.value) is not None)
    if not rows:
        return SeriesRegistration(status="missing")
    if snapshot.knowledge.parameters.get(field, {}).get("status") != "已确认":
        return SeriesRegistration(status="unverified", evidence=rows)
    values = {normalized(v.strip()) for m in rows if isinstance(v := m.value, str)}
    if len(values) != 1 or not all(isinstance(m.value, str) for m in rows):
        return SeriesRegistration(status="conflicting", evidence=rows)
    return SeriesRegistration(status="confirmed", name=min(m.value.strip() for m in rows), evidence=rows)


class BrandValueMember(Record):
    member: ProductValueMember
    sub_brand: str | None
    series: SeriesRegistration


class SeriesValue(Record):
    name: Text
    skus: tuple[Text, ...]


class BrandSolution(Record):
    code: Text
    name: Text
    skus: tuple[Text, ...]


class BrandValueEntry(Record):
    definition: Definition
    skus: tuple[Text, ...]
    series: tuple[SeriesValue, ...]
    unknown_series_skus: tuple[Text, ...]
    basis: Literal["multiple_series", "one_series", "series_unresolved"]
    solutions: tuple[BrandSolution, ...]
    missing_solution_skus: tuple[Text, ...]
    confidence: Literal["manufacturer_statement"] = "manufacturer_statement"


class BrandProductValue(Record):
    question_id: Literal["PR-01"] = "PR-01"
    method_version: Literal["1.0"] = "1.0"
    source_method: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    brand: Text
    editions: dict[str, Edition]
    members: dict[Text, BrandValueMember]
    values: tuple[BrandValueEntry, ...]
    unknown_brand_count: int
    unmapped_skus: tuple[Text, ...]
    unknown_series_skus: tuple[Text, ...]
    longitudinal_evidence: Literal["single_snapshot"] = "single_snapshot"


def project_brand_product_value(snapshot: Snapshot, data: ProductValueMap, brand: str) -> BrandProductValue:
    """Project same-release PR-03 evidence. Preserve every matching authorized product."""
    snapshot.check_current()
    catalog = snapshot.catalog
    allowed = (catalog.grant.own | catalog.grant.competitors) & catalog.products.keys()
    scope_fields = set(ProductScope.model_fields)
    if (not snapshot.catalog.grant.evidence or data.version != snapshot.version
            or data.scope.model_dump(include=scope_fields) != snapshot.scope.model_dump(include=scope_fields)
            or {m.market.sku for m in data.members} != allowed):
        raise RoutingError("需要同版授权产品价值地图。")
    members, names = {}, set()
    unknown_brand = 0
    for m in data.members:
        declared = known(m.market.brand)
        if declared is None:
            unknown_brand += 1
        elif normalized(declared.strip()) == normalized(brand.strip()):
            sku = m.market.sku
            names.add(declared.strip())
            members[sku] = BrandValueMember(member=m, sub_brand=snapshot.catalog.view(sku).sub_brand,
                                            series=read_series(snapshot, sku))
    if not members:
        raise RoutingError("该品类的授权目录没有此主品牌，请核对登记名称。")
    values = []
    for value in data.values:
        skus = tuple(sku for sku in value.skus if sku in members)
        if not skus:
            continue
        series, labels, unknown = defaultdict(list), {}, []
        for sku in skus:
            registration = members[sku].series
            if registration.name is None:
                unknown.append(sku)
            else:
                key = normalized(registration.name)
                labels[key] = min(labels.get(key, registration.name), registration.name)
                series[key].append(sku)
        basis = "multiple_series" if len(series) > 1 else "one_series" if series and not unknown else "series_unresolved"
        solutions = [BrandSolution(code=s.solution_id, name=s.name, skus=matches) for s in value.solutions
                     if (matches := tuple(sku for sku in s.skus if sku in members))]
        values.append(BrandValueEntry(definition=value.definition, skus=skus, basis=basis,
                                      series=[SeriesValue(name=labels[k], skus=v) for k, v in sorted(series.items())],
                                      unknown_series_skus=unknown, solutions=solutions,
                                      missing_solution_skus=[s for s in value.solution_unknown if s in members]))
    snapshot.check_current()
    return BrandProductValue(
        scope=data.scope, version=data.version, brand=min(names), editions=data.editions, members=members,
        values=sorted(values, key=lambda v: (-len(v.skus), v.definition.code)), unknown_brand_count=unknown_brand,
        unmapped_skus=[sku for sku, row in members.items() if not row.member.values],
        unknown_series_skus=[sku for sku, row in members.items() if row.series.status != "confirmed"])


def read_brand_product_value(snapshot: Snapshot, brand: str, selection: SizingFilter = SizingFilter(), *,
                             version: str | None = None) -> BrandProductValue:
    data = read_product_value_map(snapshot, selection, version=version)
    return project_brand_product_value(snapshot, data, brand)
