"""PR-03. Authorized value, product solutions and observed retail from one release."""

from collections import defaultdict
from itertools import combinations
from typing import Literal

from .catalog import MAX_OWN, Material, ProductScope, Record, Selector, Text, Weekly, canonical_hash, normalized, require
from .categories import RoutingError
from .definition import ProductDefinition, read_product_definitions
from .knowledge import Knowledge, read_products
from .market import MarketMember
from .market_size import (ChannelSize, Component, MarketStudy, SizingFilter, Windows, channel_sizes, composition,
                          read_market_study, sizing_available)
from .release import Snapshot
from .retail import WeeklyEdition
from .semantic import Definition, Edition


class SolutionProof(Record):
    solution_id: Text
    name: Text
    point_code: Text
    point_node: Text
    evidence_scope: Literal["manufacturer_only", "linked_parameters", "check_parameters"]
    quote: Text
    question_nodes: tuple[Text, ...]


class ValueProof(Record):
    source: Material
    quote: Text
    solutions: tuple[SolutionProof, ...]
    confidence: Literal["manufacturer_statement"] = "manufacturer_statement"


class ProductValueMember(Record):
    market: MarketMember
    role: Literal["own", "competitor"]
    coverage: Literal["mapped", "claim_review_missing", "no_confirmed_value"]
    values: dict[str, tuple[ValueProof, ...]]


class ValueRetail(Record):
    channel: ChannelSize
    bands: tuple[Component, ...]


class ValueSolution(Record):
    solution_id: Text
    name: Text
    skus: tuple[Text, ...]
    retail: tuple[ValueRetail, ...]


class ValueGroup(Record):
    definition: Definition
    skus: tuple[Text, ...]
    solutions: tuple[ValueSolution, ...]
    solution_unknown: tuple[Text, ...]
    multiple_solutions: int
    retail: tuple[ValueRetail, ...]


class ValueIntersection(Record):
    left: Text
    right: Text
    intersection: int
    union: int


class ProductValueMap(Record):
    question_id: Literal["PR-03"] = "PR-03"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    editions: dict[str, Edition]
    definition_method: Literal["1.0"] = "1.0"
    market_method: Literal["1.0"] = "1.0"
    sizing_method: Literal["1.0"] = "1.0"
    weekly_edition: WeeklyEdition
    windows: Windows
    price_period: Text | None
    band_basis: Text | None
    members: tuple[ProductValueMember, ...]
    values: tuple[ValueGroup, ...]
    intersections: tuple[ValueIntersection, ...]
    mapped: int
    multiple_values: int
    claim_review_missing: int
    no_confirmed_value: int
    retail: tuple[ValueRetail, ...]


def _point_index(product: Knowledge, definition: ProductDefinition):
    by_fact = defaultdict(list)
    questions = defaultdict(set)
    for question in product.questions:
        for path in question.paths:
            if path.point:
                questions[path.point].add(question.node)
    for point in definition.points.values():
        for quote in point.quotes:
            by_fact[quote.evidence_id].append((point, quote.excerpt, tuple(sorted(questions[point.code]))))
    return by_fact


def _solutions(claim, column, excerpt, by_fact):
    matched = {}
    phrase = normalized(excerpt).strip()
    for point, quote, questions in by_fact[column]:
        text = normalized(quote).strip()
        # Share the exact source column and an inclusive original quotation. Similar
        # headings or a different quote elsewhere in the column do not establish a link.
        if text != phrase and (min(len(text), len(phrase)) < 4 or (text not in phrase and phrase not in text)):
            continue
        title_key = " ".join(normalized(point.name).split())
        key = canonical_hash([claim.node, title_key])
        item = SolutionProof(solution_id=key, name=point.name, point_code=point.code, point_node=point.node,
                             evidence_scope=point.evidence_scope, quote=quote, question_nodes=questions)
        matched[item.point_node, item.quote] = item
    return tuple(matched[key] for key in sorted(matched))


def _proofs(product, definition):
    claims = {d.node: d for d in product.definitions if d.kind == "common_selling_point"}
    materials = {m.evidence_id: m for m in product.materials}
    require(all(materials[m.evidence_id] == m for m in product.materials), "同一原文编号存在不同材料")
    memberships, expresses = {}, defaultdict(dict)
    for edge in product.relations:
        if edge.domain != "claim":
            continue
        if edge.name == "具有通用卖点":
            require(edge.source == product.identity.node and edge.target in claims and edge.target not in memberships,
                    "通用卖点归属错误或重复")
            memberships[edge.target] = set(edge.evidence["source_ids"])
        elif edge.name == "表达":
            require(edge.source in materials and edge.target in claims, "通用卖点缺少本款原文端点")
            excerpt = edge.evidence["quote"]
            source = materials[edge.source]
            require(isinstance(excerpt, str) and excerpt.strip() and
                    any(isinstance(v, str) and excerpt in v for v in (source.label, source.value, source.tag)),
                    "通用卖点引文与厂家原栏不符")
            expresses[edge.target][edge.source, excerpt] = True
    require(memberships.keys() == expresses.keys(), "通用卖点归属缺少对应原文")
    by_fact = _point_index(product, definition)
    for node in sorted(memberships):
        claim, sources = claims[node], expresses[node]
        require({column for column, _ in sources} == memberships[node], "通用卖点归属和原文范围不同")
        yield claim, tuple(ValueProof(source=materials[column], quote=excerpt,
                                     solutions=_solutions(claim, column, excerpt, by_fact))
                           for column, excerpt in sorted(sources))


def _retail(study, members):
    return tuple(ValueRetail(channel=ch, bands=composition(study, members, ch, "price_band"))
                 for ch in channel_sizes(study, members))


class ValueRetailIndex:
    """One authorized study per request. Positions preserve MR-04 evidence ordering."""

    def __init__(self, study: MarketStudy):
        self.study = study
        self._members = {m.sku: m for m in study.market_map.members}
        self._positions: dict[str, list[int]] = defaultdict(list)
        self.current: dict[tuple[str, str], list[Weekly]] = defaultdict(list)
        self._retail: dict[tuple[str, ...], tuple[ValueRetail, ...]] = {}
        now = set(study.windows.current)
        weeks = now.union(study.windows.previous)
        seen = set()
        for position, row in enumerate(study.observations):
            key = row.sku, row.week, row.channel
            require(row.sku in self._members and row.channel in study.channels and row.week in weeks and key not in seen,
                    "成交单元重复或超出授权窗口")
            seen.add(key)
            self._positions[row.sku].append(position)
            if row.week in now:
                self.current[row.channel, row.sku].append(row)

    def _subset(self, skus):
        require(all(s in self._members for s in skus), "成员超出授权范围")
        rows = self.study.observations
        positions = sorted(i for s in skus for i in self._positions.get(s, ()))
        subset = self.study.model_copy(update={"observations": tuple(rows[i] for i in positions)})
        return subset, tuple(self._members[s] for s in skus)

    def retail(self, skus) -> tuple[ValueRetail, ...]:
        key = tuple(sorted(set(skus)))
        if key not in self._retail:
            self._retail[key] = _retail(*self._subset(key))
        return self._retail[key]

    def channels(self, skus) -> tuple[ChannelSize, ...]:
        # Deltas need only the channel totals. Reuse an existing value or solution
        # with the exact same membership, otherwise skip band composition.
        key = tuple(sorted(set(skus)))
        if key in self._retail:
            return tuple(row.channel for row in self._retail[key])
        return channel_sizes(*self._subset(key))


def _groups(index, registry, mapped, schemes, unknown):
    for code, definition in sorted(registry.items()):
        solutions = []
        for key, matches in sorted(schemes[code].items()):
            sku_set = tuple(sorted(matches))
            name = min(matches.values())
            solutions.append(ValueSolution(solution_id=key, name=name, skus=sku_set, retail=index.retail(sku_set)))
        skus = tuple(sorted(mapped[code]))
        solutions.sort(key=lambda entry: (-len(entry.skus), entry.name, entry.solution_id))
        yield ValueGroup(definition=definition, skus=skus, solutions=solutions,
                         solution_unknown=tuple(sorted(unknown[code])),
                         multiple_solutions=sum(len(keys) > 1 for keys in mapped[code].values()),
                         retail=index.retail(skus))


def value_map_available(snapshot: Snapshot) -> bool:
    return sizing_available(snapshot) and {"claim", "parsed"} <= snapshot.knowledge.versions.keys()


def read_product_value_map(snapshot: Snapshot, selection: SizingFilter = SizingFilter(), *,
                           version: str | None = None) -> ProductValueMap:
    """Read the full map once for PR-01, PR-04 and other product range analyses."""
    return read_value_study(snapshot, selection, version=version)[0]


def read_value_study(snapshot: Snapshot, selection: SizingFilter = SizingFilter(), *,
                     version: str | None = None) -> tuple[ProductValueMap, MarketStudy]:
    data, index = read_indexed_values(snapshot, selection, version=version)
    return data, index.study


def read_indexed_values(snapshot: Snapshot, selection: SizingFilter = SizingFilter(), *,
                        version: str | None = None) -> tuple[ProductValueMap, ValueRetailIndex]:
    """Project PR-05 and the channel comparisons from one unpaged, frozen MR-04 read."""
    if not value_map_available(snapshot):
        raise RoutingError("产品价值地图需要同版通用卖点、产品定义和正式周成交。")
    study = read_market_study(snapshot, selection, version=version)
    market = study.market_map
    own = snapshot.catalog.grant.own
    authorized = (own | snapshot.catalog.grant.competitors) & snapshot.catalog.products.keys()
    require(market.matches == market.authorized == len(market.members) == len(authorized)
            and {m.sku for m in market.members} == authorized and market.version == snapshot.version
            and market.scope == snapshot.scope and market.edition == snapshot.knowledge.versions["battlefield"]
            and market.weekly_version == study.weekly_edition.version and study.weekly_edition == snapshot.weekly_edition,
            "价值地图需要同版完整授权成员及周表")
    index = ValueRetailIndex(study)
    selectors = [Selector(value=m.sku, role="own" if m.sku in own else "competitor") for m in market.members]
    products, definitions = {}, {}
    for offset in range(0, len(selectors), MAX_OWN):
        batch = selectors[offset:offset + MAX_OWN]
        sources = read_products(snapshot, batch, version=market.version)
        require(sources.scope == market.scope and sources.version == market.version
                and sources.editions == snapshot.knowledge.versions, "产品原文与市场图版本不一致")
        products.update(sources.products)
        definitions.update(read_product_definitions(snapshot, batch, version=market.version))
    require(products.keys() == definitions.keys() == authorized, "产品定义未覆盖完整授权成员")

    registry, mapped, schemes, unknown = {}, defaultdict(dict), defaultdict(lambda: defaultdict(dict)), defaultdict(set)
    members, overlaps = [], defaultdict(int)
    for row in market.members:
        product = products[row.sku]
        definition = definitions[row.sku]
        identity = product.identity
        require(definition.version == market.version and definition.scope == market.scope
                and definition.product == identity and (identity.sku, identity.model, identity.brand, identity.node)
                == (row.sku, row.model, row.brand, row.node)
                and all(definition.editions.get(k) == snapshot.knowledge.versions[k] for k in ("parsed", "battlefield")),
                "产品定义与同版成员不一致")
        proofs = {}
        for claim, evidence in _proofs(product, definition):
            code = claim.code
            require(registry.setdefault(code, claim) == claim, "通用卖点代码冲突")
            proofs[code] = evidence
            keys = set()
            for proof in evidence:
                for option in proof.solutions:
                    names = schemes[code][option.solution_id]
                    names[row.sku] = min(names.get(row.sku, option.name), option.name)
                    keys.add(option.solution_id)
            mapped[code][row.sku] = keys
            if not keys:
                unknown[code].add(row.sku)
        for pair in combinations(sorted(proofs), 2):
            overlaps[pair] += 1
        coverage = ("mapped" if proofs else "no_confirmed_value" if "claim" in product.covered
                    else "claim_review_missing")
        members.append(ProductValueMember(market=row, role="own" if row.sku in own else "competitor",
                                          coverage=coverage, values=proofs))
    values = tuple(_groups(index, registry, mapped, schemes, unknown))
    result = ProductValueMap(
        version=market.version, scope=market.scope, editions=snapshot.knowledge.versions,
        weekly_edition=study.weekly_edition, windows=study.windows, price_period=market.price_period,
        band_basis=market.band_basis, members=members, values=values, retail=index.retail(authorized),
        mapped=sum(member.coverage == "mapped" for member in members),
        multiple_values=sum(len(member.values) > 1 for member in members),
        claim_review_missing=sum(member.coverage == "claim_review_missing" for member in members),
        no_confirmed_value=sum(member.coverage == "no_confirmed_value" for member in members),
        # Category catalogues can have thousands of entries. Only materialize observed
        # intersections in this edition. Keep the complete old matrix for legacy reads.
        intersections=[ValueIntersection(left=a, right=b, intersection=overlaps[a, b],
                                         union=len(mapped[a]) + len(mapped[b]) - overlaps[a, b])
                       for a, b in (sorted(overlaps) if snapshot.category_pack else combinations(sorted(mapped), 2))],
    )
    snapshot.check_current()
    return result, index
