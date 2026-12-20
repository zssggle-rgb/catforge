"""PR-01: authorized brand value, product support, and registered series within one category."""

from collections import defaultdict
from typing import Literal

from .catalog import Material, ProductScope, Record, Text, canonical_hash, known, normalized, require
from .categories import RoutingError
from .market_size import SizingFilter
from .product_value import ProductValueMap, ProductValueMember, ValueProof, read_product_value_map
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
            or data.editions != snapshot.knowledge.versions or len(data.members) != len(allowed)
            or {m.market.sku for m in data.members} != allowed):
        raise RoutingError("需要同版授权产品价值地图。")
    members, names = {}, set()
    unknown_brand = 0
    for m in data.members:
        product = catalog.view(m.market.sku)
        require((m.market.model, m.market.brand, m.market.node) == (product.model, product.brand, product.node)
                and m.role == ("own" if product.sku in catalog.grant.own else "competitor"), "品牌成员或授权角色不符")
        declared = known(m.market.brand)
        if declared is None:
            unknown_brand += 1
        elif normalized(declared.strip()) == normalized(brand.strip()):
            sku = m.market.sku
            sources = {s.evidence_id: s for s in catalog.materials.get(sku, ())}
            require(all(sources.get(p.source.evidence_id) == p.source for proofs in m.values.values() for p in proofs),
                    "价值引文并非本款同版原文")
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


class ValueRosterMember(Record):
    sku: Text
    model: Text
    brand: Text
    role: Literal["own", "competitor"]
    series: SeriesRegistration
    coverage: Literal["mapped", "claim_review_missing", "no_confirmed_value"]
    values: dict[Text, tuple[ValueProof, ...]]


class ValueExample(Record):
    # Indices refer to the selected value's direct proof array in the global roster.
    sku: Text
    proof_index: int
    solution_index: int | None


class ValueBreadthRow(Record):
    value: BrandValueEntry
    supported: int
    upper_supported: int
    after_removal: int
    repeated: bool
    repeated_after_removal: bool
    common_to_mapped: bool
    broad_candidate: bool
    with_solution: int
    widest_solutions: tuple[Text, ...]
    examples: tuple[ValueExample, ...]


class ValueBreadth(Record):
    source_method: Literal["1.0"] = "1.0"
    roster: dict[Text, ValueRosterMember]
    authorized: int
    mapped: int
    unmapped_skus: tuple[Text, ...]
    unknown_series_skus: tuple[Text, ...]
    top_codes: tuple[Text, ...]
    common_codes: tuple[Text, ...]
    broad_codes: tuple[Text, ...]
    single_codes: tuple[Text, ...]
    rows: tuple[ValueBreadthRow, ...]


def _examples(value, roster):
    code = value.definition.code
    supports = {s.code: set() for s in value.solutions}
    candidates = []
    for sku in value.skus:
        proofs = roster[sku].values[code]
        require(proofs, "价值缺少本款引文")
        for i, proof in enumerate(proofs):
            source = proof.source
            require(any(isinstance(v, str) and proof.quote in v for v in (source.label, source.value, source.tag)),
                    "价值引文与原栏不符")
            candidates.append((3, "", sku, i, None))
            for j, point in enumerate(proof.solutions):
                key = canonical_hash([value.definition.node, " ".join(normalized(point.name).split())])
                a, b = normalized(proof.quote).strip(), normalized(point.quote).strip()
                require(point.solution_id == key and key in supports and (
                    a == b or min(len(a), len(b)) >= 4 and (a in b or b in a)), "本款方案标识或引文不符")
                supports[key].add(sku)
                priority = {"linked_parameters": 0, "check_parameters": 1, "manufacturer_only": 2}
                candidates.append((priority[point.evidence_scope], key, sku, i, j))
    require(len(supports) == len(value.solutions) and all(
        s.skus and tuple(sorted(supports[s.code])) == s.skus for s in value.solutions), "本款方案与支持名单不符")
    # Choose a traceable implementation, then another identifier if available.
    def order(item):
        rank, key, sku, i, j = item
        return rank, -len(supports.get(key, ())), key, sku, i, j

    first = min(candidates, key=order)
    alternatives = [c for c in candidates if c[1] and c[1] != first[1]]
    chosen = [first]
    if alternatives:
        chosen.append(min(alternatives, key=lambda c: (c[2] == first[2], order(c))))
    return tuple(ValueExample(sku=sku, proof_index=i, solution_index=j) for _, _, sku, i, j in chosen)


def summarize_value_breadth(data: BrandProductValue, value_code: str | None = None) -> ValueBreadth:
    """Keep both denominators at brand scope even for a selected value or a single member page."""
    roster = {}
    by_value = defaultdict(list)
    for sku, row in sorted(data.members.items()):
        m = row.member
        require(m.market.sku == sku and m.market.brand and normalized(m.market.brand.strip()) == normalized(data.brand)
                and bool(m.values) == (m.coverage == "mapped")
                and (row.series.status == "confirmed") == bool(row.series.name), "品牌成员、系列或价值覆盖不一致")
        roster[sku] = ValueRosterMember(sku=sku, model=m.market.model, brand=m.market.brand, role=m.role,
                                       series=row.series, coverage=m.coverage, values=m.values)
        for code in m.values:
            by_value[code].append(sku)
    n = len(roster)
    missing = tuple(sku for sku, row in roster.items() if not row.values)
    unknown = tuple(sku for sku, row in roster.items() if row.series.status != "confirmed")
    k = n - len(missing)
    require(n and missing == tuple(sorted(data.unmapped_skus)) and unknown == tuple(sorted(data.unknown_series_skus))
            and len(by_value) == len(data.values) and set(by_value) == {v.definition.code for v in data.values},
            "授权名单与品牌价值集合不一致")
    rows = []
    for value in data.values:
        code = value.definition.code
        require(tuple(by_value[code]) == value.skus, "价值与产品证据未对应")
        if value_code is not None and code != value_code:
            continue
        seen = {sku for s in value.solutions for sku in s.skus}
        require(tuple(s for s in value.skus if s not in seen) == value.missing_solution_skus, "方案待核名单不一致")
        m = len(value.skus)
        widest = max((len(s.skus) for s in value.solutions), default=0)
        rows.append(ValueBreadthRow(
            value=value, supported=m, upper_supported=m + n - k, after_removal=m - 1,
            repeated=m >= 2, repeated_after_removal=m >= 3, common_to_mapped=m >= 3 and m == k,
            broad_candidate=m >= 3 and (m - 1) * 2 > n - 1, with_solution=len(seen),
            widest_solutions=sorted(s.code for s in value.solutions if len(s.skus) == widest),
            examples=_examples(value, roster)))
    if value_code is not None and not rows:
        raise RoutingError("该主品牌在授权品类内没有此价值的直接证据。")
    rows.sort(key=lambda r: (-r.supported, -r.with_solution, r.value.definition.code))
    return ValueBreadth(
        roster=roster, authorized=n, mapped=k, unmapped_skus=missing, unknown_series_skus=unknown, rows=rows,
        top_codes=[r.value.definition.code for r in rows if r.supported == rows[0].supported],
        common_codes=[r.value.definition.code for r in rows if r.common_to_mapped],
        broad_codes=[r.value.definition.code for r in rows if r.broad_candidate],
        single_codes=[r.value.definition.code for r in rows if not r.repeated])
