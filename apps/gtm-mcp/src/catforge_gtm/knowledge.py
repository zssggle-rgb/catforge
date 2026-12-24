"""One read path for T7 and T8. No ranking, scoring or model inference."""

from typing import Literal

from .catalog import MAX_OWN, Material, Product, ProductScope, Record, Selector, Text, require
from .release import Snapshot
from .semantic import Definition, Domain, Edition, Membership, Profile, Question, Relation

Section = Literal["materials", "semantics"]
ALL: frozenset[Section] = frozenset(("materials", "semantics"))


class ParameterInfo(Record):
    label: str | None = None
    meaning: str | None = None
    unit: str | None = None
    boundary: str | None = None
    status: str | None = None


class Knowledge(Record):
    identity: Product
    materials: tuple[Material, ...] = ()
    parameters: dict[str, ParameterInfo] = {}
    questions: tuple[Question, ...] = ()
    definitions: tuple[Definition, ...] = ()
    relations: tuple[Relation, ...] = ()
    memberships: tuple[Membership, ...] = ()
    covered: tuple[Domain, ...] = ()
    gaps: tuple[str, ...] = ()


class ReadResult(Record):
    version: Text
    scope: ProductScope
    editions: dict[Domain, Edition]
    sections: frozenset[Section]
    rankings_available: bool
    products: dict[str, Knowledge]


class MarketResult(Record):
    version: Text
    scope: ProductScope
    edition: Edition
    coverage: Literal["authorized_subset"] = "authorized_subset"
    members: tuple[Membership, ...]
    missing_skus: tuple[str, ...]


def _read(snapshot: Snapshot, sku: str, sections: frozenset[Section]) -> Knowledge:
    catalog, index = snapshot.catalog, snapshot.knowledge
    identity = catalog.view(sku).model_copy(update={"facts": ()})
    if not catalog.grant.evidence:
        return Knowledge(identity=identity, gaps=("evidence_hidden",))
    gaps = []
    materials, parameters = (), {}
    if "materials" in sections:
        materials = tuple(sorted(catalog.materials.get(sku, ()), key=lambda f: (
            f.source, f.raw_row_id or "", f.slot or 0, f.label or "")))
        if not materials:
            gaps.append("materials_missing")
        fields = {f.label for f in materials if f.kind == "parameter"}
        parameters = {k: v for k, v in index.parameters.items() if k in fields}
        if fields - parameters.keys():
            gaps.append("parameter_definitions_incomplete")
    profile = Profile()
    if "semantics" in sections:
        profile = index.profiles.get(sku, Profile())
        for domain in ("parsed", "claim", "audience", "scene", "task", "criterion", "battlefield"):
            if domain not in index.versions:
                gaps.append(domain + "_unbound")
            elif domain not in profile.covered:
                gaps.append(domain + "_missing")
        if "battlefield" in profile.covered and not profile.questions:
            gaps.append("questions_missing")
        if "audience" in profile.covered and "parsed" not in profile.covered:
            gaps.append("audience_support_unavailable")
    return Knowledge(
        identity=identity, materials=materials, parameters=parameters, gaps=gaps, covered=sorted(profile.covered),
        questions=sorted(profile.questions, key=lambda q: (len(q.number), q.number)),
        definitions=sorted(profile.definitions.values(), key=lambda d: (d.kind, d.code, d.node)),
        relations=profile.relations, memberships=sorted(profile.memberships, key=lambda m: m.field or ""),
    ).model_copy(deep=True)


def read_products(snapshot: Snapshot, selectors: list[Selector], *, version: str | None = None,
                  sections: frozenset[Section] = ALL) -> ReadResult:
    snapshot.check_current()
    require(version in (None, snapshot.version), "数据版本已切换")
    require(0 < len(selectors) <= MAX_OWN and sections <= ALL, "无效读取范围")
    # Resolve the whole request before returning any data. Keep caller order, not a graph traversal order.
    skus = dict.fromkeys(snapshot.catalog.resolve_sku(s) for s in selectors)
    result = ReadResult(version=snapshot.version, scope=snapshot.scope, sections=sections,
                        rankings_available=snapshot.rankings is not None, editions=snapshot.knowledge.versions,
                        products={sku: _read(snapshot, sku, sections) for sku in skus})
    snapshot.check_current()
    return result


def read_t7(snapshot: Snapshot, own: Selector, *, portfolio: tuple[Selector, ...] = (),
            version: str | None = None) -> ReadResult:
    require(own.role == "own" and all(s.role == "own" for s in portfolio), "组合仅限我品")
    return read_products(snapshot, [own, *portfolio], version=version)


def read_t8(snapshot: Snapshot, own: Selector, competitor: Selector, *, version: str | None = None) -> ReadResult:
    require(own.role == "own" and competitor.role == "competitor", "双款查询需要我品和竞品")
    # Do not join on the local question number. Both original sets must survive even with no overlap.
    return read_products(snapshot, [own, competitor], version=version)


def read_market_members(snapshot: Snapshot, *, market: str | None = None, field: str | None = None,
                        selectors: list[Selector] | None = None, version: str | None = None) -> MarketResult:
    snapshot.check_current()
    require(version in (None, snapshot.version), "数据版本已切换")
    require(bool(market) != bool(field), "请指定一个基础市场或战场")
    require(snapshot.catalog.grant.evidence and "battlefield" in snapshot.knowledge.versions, "当前市场依据不可用")
    if selectors is None:
        skus = sorted(snapshot.knowledge.profiles)
    else:
        require(0 < len(selectors) <= MAX_OWN, "无效读取范围")
        skus = list(dict.fromkeys(snapshot.catalog.resolve_sku(s) for s in selectors))
    members, missing = [], []
    for sku in skus:
        profile = snapshot.knowledge.profiles[sku]
        if "battlefield" not in profile.covered and (field or not profile.memberships):
            missing.append(sku)
        for member in profile.memberships:
            if (field and member.field == field) or (market and not member.field and member.market == market):
                members.append(member)
    result = MarketResult(version=snapshot.version, scope=snapshot.scope,
                          edition=snapshot.knowledge.versions["battlefield"], members=members, missing_skus=missing)
    snapshot.check_current()
    return result
