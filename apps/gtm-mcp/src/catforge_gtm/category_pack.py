"""Bind one immutable category edition to an independently authorised weekly release."""
import hashlib
import json
import os
from copy import copy
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, StrictBool

from .catalog import Catalog, Digest, Product, Record, Text, Weekly, canonical_hash, require
from .category_grounding import Route, build_routes
from .decision_evidence import ValueSource, project_sources
from .evidence_scope import bind as bind_scope
from .purchase_context import PurchaseContext, purchase_context
from .purchase_outcomes import Outcome, bind_outcomes
from .release import Snapshot

LAYERS = frozenset("snapshot emerging basis differences roles facts comparisons grounding peers "
                   "purposes comparison needs claims markets values".split())


class Manifest(BaseModel):
    schema_name: Literal["category-expert-v1"] = Field(alias="schema")
    edition: Digest
    category_code: Text
    project_id: Text
    version: Text
    files: dict[Text, Digest]


class FilePin(Record):
    path: Path
    sha256: Digest


class Binding(Record):
    project_id: Text
    category_code: Text
    source_id: Text
    instance: Text
    parameter_source: Text
    edition: Digest
    pack: FilePin
    review: FilePin | None = None
    board: FilePin | None = None


class Registry(Record):
    schema_name: Literal["category-registry-v1"] = Field(alias="schema")
    entries: list[Binding] = Field(min_length=1)


def _stamp(path):
    stat = path.lstat()
    require(not path.is_symlink() and path.is_file(), "图包需要常规文件")
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@dataclass(frozen=True)
class CategoryPack:
    edition: str
    digest: str
    stamps: dict[Path, tuple[int, ...]]
    cards: dict
    broad: dict
    differences: dict
    topics: dict
    drivers: dict
    weeks: tuple[str, ...]
    routes: dict[str, list[Route]] = field(default_factory=dict)
    check_digest: str | None = None
    decision_sources: dict[str, tuple[ValueSource, ...]] = field(default_factory=dict)
    purchase_contexts: dict[str, PurchaseContext | None] = field(default_factory=dict)
    outcomes: dict[tuple[str, str], tuple[Outcome, ...]] = field(default_factory=dict)
    market_tracking: dict = field(default_factory=dict)
    board_digest: str | None = None
    query_catalog: Catalog | None = None

    def check_current(self):
        for path, before in self.stamps.items():
            require(before == _stamp(path), "品类包已变更，需重新装载")


class QueryMember(Record):
    model: Text
    brand: Text
    own: StrictBool
    in_pool: StrictBool
    evidence: Digest
    weekly: tuple[Weekly, ...]


def _query_catalog(catalog, update, weeks):
    """Extend only monitoring and product relations from the pinned, reviewed board."""
    monitored = update.get("query_members", {})
    comparison = update.get("comparison_members", {})
    if comparison:
        authorization = update.get("comparison_approval")
        proof = update.get("comparison_evidence")
        require(authorization and proof and not monitored.keys() & comparison.keys()
                and update.get("comparison_digest") == canonical_hash(
                    [update["scope"], authorization, proof, comparison]), "市场竞品核准或证据不符")
    members = {**monitored, **comparison}
    if not members:
        return catalog
    grant = catalog.grant
    require(grant.evidence and (not monitored or update.get("approval")) and
            not members.keys() & (grant.own | grant.competitors | catalog.products.keys()),
            "补充查询授权缺失或身份重叠")
    extended = copy(catalog)
    extended.products = dict(catalog.products)
    extended.retail = dict(catalog.retail)
    extended.in_pool = dict(catalog.in_pool)
    own, others = set(grant.own), set(grant.competitors)
    for sku, raw in members.items():
        row = QueryMember.model_validate(raw)
        require((not row.in_pool if sku in comparison else row.own or row.in_pool)
                and sku in update["tracking"]["main"]
                and all(w.sku == sku and w.week in weeks for w in row.weekly)
                and len({(w.week, w.channel) for w in row.weekly}) == len(row.weekly),
                "补充查询名单、周次或记录不符")
        (own if row.own else others).add(sku)
        extended.products[sku] = Product(sku=sku, model=row.model, brand=row.brand, node=row.evidence,
                                         source="market_comparison" if sku in comparison else "sku_pool")
        extended.in_pool[sku] = row.in_pool
        extended.retail[sku] = row.weekly
    extended.grant = grant.model_copy(update=dict(own=frozenset(own), competitors=frozenset(others)))
    return extended


def _read(path, digest, stamps, *, parse=True):
    before = _stamp(path)
    with path.open("rb") as f:
        if parse:
            raw = f.read()
            actual = hashlib.sha256(raw).hexdigest()
        else:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
    require(actual == digest and before == _stamp(path), "品类包文件校验失败")
    stamps[path] = before
    return json.loads(raw) if parse else None


def bind(snapshot: Snapshot, path: Path, digest: str, *, review: FilePin | None = None,
         board: FilePin | None = None) -> Snapshot:
    """Never follow references to build directories. Keep projections, not graph layers."""
    from .category_projection import build_projection, read_peers, read_differences
    from .category_claims import attach_claims
    from .category_roles import attach_roles

    stamps = {}
    manifest = Manifest.model_validate(_read(path, digest, stamps))
    require(set(manifest.files) == {name + ".json" for name in LAYERS}, "图层不完整")
    scope = snapshot.scope
    require((scope.project_id, scope.category_code) == (manifest.project_id, manifest.category_code)
            and snapshot.catalog.grant.evidence, "品类包授权不符")

    def layer(key, parse=True):
        file = key + ".json"
        return _read(path.with_name(file), manifest.files[file], stamps, parse=parse)

    root = layer("snapshot")
    require(root["schema"] == "category-snapshot-v1" and root["edition"] == manifest.edition
            and all(root["scope"][k] == getattr(manifest, k)
                    for k in ("project_id", "category_code", "version")), "品类图版本不符")
    for key in LAYERS - {"snapshot", "markets", "values"}:
        require(root["assets"][key]["files"]["graph"] == manifest.files[key + ".json"], "图层来源不符")
    for key in sorted(LAYERS - {"snapshot", "markets", "values", "peers", "roles", "basis",
                                "differences", "claims", "emerging"}):
        layer(key, False)

    def graph(key, schema):
        obj = layer(key)
        require(obj["scope"] == root["scope"] and obj["schema"] == schema, "品类图层混版")
        return obj

    # Evaluate the large layers sequentially. The weekly series and the grant always
    # come from the installed service, never from the unfiltered graph.
    markets = graph("markets", "category-segments-v1")
    products = root["products"]
    require(len({"evidence_scope" in row for row in products.values()}) == 1, "证据范围版本不一致")
    require(set(markets["members"]) == set(products) | set(root["coverage"]["market_only"])
            and len(markets["members"]) == root["coverage"]["roster"]
            and len(products) == root["coverage"]["profiles"], "图包成员不一致")
    grant = snapshot.catalog.grant
    allowed = grant.own | grant.competitors
    require(allowed <= markets["members"].keys(), "授权名单未覆盖")
    markets.pop("weekly", None)
    drivers = {k: v["name"] for k, v in graph("values", "category-values-v1")["drivers"].items()}
    roles = graph("roles", "market-core-base-v1")
    basis = graph("basis", "driver-basis-v2")
    basis["profiles"] = {s: bind_scope(profile, products[s]) for s, profile in basis["profiles"].items()}
    catalog, index, cards, topics, edition = build_projection(
        snapshot, root, markets, drivers, roles["products"], basis, digest)
    attach_claims(index, catalog, basis, graph("claims", "checked-claims-v2"))
    attach_roles(cards, roles["markets"], graph("emerging", "emerging-supply-v1")["groups"],
                 allowed, topics, basis["catalogue"])
    routes = {s: build_routes(s, basis["profiles"][s], drivers) for s in cards}
    evidence = {s: project_sources(s, basis["profiles"][s], products[s], drivers,
                                   catalog.materials[s], index.parameters) for s in cards}
    contexts = {s: purchase_context(s, basis["profiles"][s], products[s], rows) for s, rows in evidence.items()}
    del markets, roles, basis
    peers = graph("peers", "category-purpose-peers-v3")
    market_tracking = {}
    query_catalog = catalog
    if board:
        from .category_projection import checked_board
        update = _read(board.path, board.sha256, stamps)
        query_catalog = _query_catalog(catalog, update, snapshot.weekly_edition.weeks)
        access = query_catalog.grant
        checked_board(update, peers, digest, manifest.edition, access.own | access.competitors, access.own)
        peers["published"] = update["tracking"]
        peers["board_digest"] = board.sha256
    choices, rankings, broad, weeks = read_peers(query_catalog, cards, topics, peers, edition, market_tracking)
    del peers
    require(len(weeks) >= 4 and len(set(weeks)) == len(weeks), "主要跟踪观察窗口不完整")
    differences = read_differences(cards, graph("differences", "peer-contrast-v2"), routes)
    from .category_projection import attach_needs
    attach_needs(index, catalog, cards, graph("needs", "category-needs-v1"))
    check_digest = review.sha256 if review else None
    version = [snapshot.version, manifest.edition, digest, "decision-evidence-v3",
               index.parameter_source, index.parameters]
    if board:
        version.append(board.sha256)
    if review:
        from .category_recheck import apply_review

        apply_review(manifest, digest, cards, differences, _read(review.path, review.sha256, stamps))
        version.append(check_digest)
    pack = CategoryPack(manifest.edition, digest, stamps, cards, broad, differences, topics, drivers, weeks,
                        routes, check_digest, evidence, contexts, bind_outcomes(root, cards, evidence),
                        market_tracking, board.sha256 if board else None,
                        query_catalog if query_catalog is not catalog else None)
    result = replace(snapshot, version=canonical_hash(version),
                     category_pack=pack, catalog=catalog, knowledge=index, choices=choices,
                     rankings=rankings, market_bands=None)
    result.check_current()
    return result


def _pin(name):
    path, digest = os.getenv(name), os.getenv(name + "_SHA256")
    if path is None and digest is None:
        return None
    require(path and digest, "路径和摘要应成对提供")
    return FilePin(path=path, sha256=digest)


def _attach(current: Snapshot, pin: FilePin, review: FilePin | None, board: FilePin | None = None) -> Snapshot:
    pack = current.category_pack
    if pack is None:
        return bind(current, pin.path, pin.sha256, review=review, board=board)
    require(pack.digest == pin.sha256 and pin.path in pack.stamps
            and pack.board_digest == (board.sha256 if board else None)
            and (not board or board.path in pack.stamps)
            and pack.check_digest == (review.sha256 if review else None)
            and (not review or review.path in pack.stamps), "换版须从原始授权快照加载")
    current.check_current()
    return current


def load_registry(snapshots: dict[str, Snapshot], registry: FilePin) -> dict[str, Snapshot]:
    """Validate a candidate collection off to the side. No change to the active collection on failure."""
    stamps = {}
    rows = Registry.model_validate(_read(registry.path, registry.sha256, stamps)).entries
    codes = {r.category_code for r in rows}
    require(len(rows) == len(codes) and codes <= snapshots.keys(), "品类重复或越权")
    require(all(k in codes or not s.category_pack for k, s in snapshots.items()), "回退须重新装载授权快照")
    result = snapshots.copy()
    for row in rows:
        old = snapshots[row.category_code]
        require(all(getattr(old.scope, k) == getattr(row, k)
                    for k in ("project_id", "category_code", "instance", "source_id"))
                and old.knowledge.parameter_source == row.parameter_source, "授权实例或参数来源错位")
        require(row.pack.path.is_absolute() and (not row.review or row.review.path.is_absolute()),
                "图包和复核包须用明确路径")
        require(not row.board or row.board.path.is_absolute(), "竞品榜路径无效")
        candidate = _attach(old, row.pack, row.review, row.board)
        require(candidate.category_pack.edition == row.edition, "图谱版次错误")
        if old is not candidate:
            candidate = replace(candidate, watched=(*candidate.watched, (registry.path, registry.sha256)))
        else:
            require((registry.path, registry.sha256) in old.watched, "目录换版须重新加载")
        result[row.category_code] = candidate
    for code in codes:
        result[code].check_current()
    return snapshots if all(result[k] is snapshots[k] for k in codes) else result


def configured(snapshots: dict[str, Snapshot]) -> dict[str, Snapshot]:
    try:
        registry = _pin("CATFORGE_CATEGORY_REGISTRY")
        pack = _pin("CATFORGE_CATEGORY_PACK")
        review = _pin("CATFORGE_PAIR_REVIEW")
        if registry:
            require(not pack and not review, "多品类清单与旧单包配置互斥")
            return load_registry(snapshots, registry)
        if not pack:
            require(not review, "比较复验需要同版图包")
            return snapshots
        code = Manifest.model_validate(_read(pack.path, pack.sha256, {})).category_code
        require(code in snapshots, "缺少品类授权")
        current = snapshots[code]
        loaded = _attach(current, pack, review)
        return snapshots if current is loaded else {**snapshots, code: loaded}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise ValueError("品类包校验失败，禁止回退拼接") from exc
