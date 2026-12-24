"""Bind one immutable category edition to an independently authorised weekly release."""
import hashlib
import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .catalog import Digest, Text, canonical_hash, require
from .category_grounding import Route, build_routes
from .decision_evidence import ValueSource, project_sources
from .purchase_context import PurchaseContext, purchase_context
from .release import Snapshot

LAYERS = frozenset("snapshot emerging basis differences roles facts comparisons grounding peers "
                   "purposes comparison needs claims markets values".split())


class Manifest(BaseModel):
    schema_name: Literal["category-expert-v1"] = Field(alias="schema")
    edition: Digest
    category_code: Literal["REFRIGERATOR"]
    project_id: Text
    version: Text
    files: dict[Text, Digest]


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

    def check_current(self):
        for path, before in self.stamps.items():
            require(before == _stamp(path), "品类包已变更，需重新装载")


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


def bind(snapshot: Snapshot, path: Path, digest: str) -> Snapshot:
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
    choices, rankings, broad, weeks = read_peers(catalog, cards, topics, graph("peers", "category-purpose-peers-v3"), edition)
    require(len(weeks) >= 4 and len(set(weeks)) == len(weeks), "主要跟踪观察窗口不完整")
    differences = read_differences(cards, graph("differences", "peer-contrast-v2"), routes)
    from .category_projection import attach_needs
    attach_needs(index, catalog, cards, graph("needs", "category-needs-v1"))
    check_path, check_digest = os.getenv("CATFORGE_PAIR_REVIEW"), os.getenv("CATFORGE_PAIR_REVIEW_SHA256")
    version = [snapshot.version, manifest.edition, digest, "decision-evidence-v2", index.parameters]
    if check_path is not None or check_digest is not None:
        from .category_recheck import apply_review

        require(check_path and check_digest, "比较复验路径和摘要应同时提供")
        apply_review(manifest, digest, cards, differences, _read(Path(check_path), check_digest, stamps))
        version.append(check_digest)
    pack = CategoryPack(manifest.edition, digest, stamps, cards, broad, differences, topics, drivers, weeks,
                        routes, check_digest, evidence, contexts)
    result = replace(snapshot, version=canonical_hash(version),
                     category_pack=pack, catalog=catalog, knowledge=index, choices=choices,
                     rankings=rankings, market_bands=None)
    result.check_current()
    return result


def configured(snapshots: dict[str, Snapshot]) -> dict[str, Snapshot]:
    path = os.getenv("CATFORGE_CATEGORY_PACK")
    digest = os.getenv("CATFORGE_CATEGORY_PACK_SHA256")
    if path is None and digest is None:
        require(not any(k in os.environ for k in ("CATFORGE_PAIR_REVIEW", "CATFORGE_PAIR_REVIEW_SHA256")),
                "比较复验需要同版图包")
        return snapshots
    code = "REFRIGERATOR"
    require(path and digest and code in snapshots, "图包路径、摘要及冰箱授权必须同时存在")
    try:
        current = snapshots[code]
        if current.category_pack:
            require(os.getenv("CATFORGE_PAIR_REVIEW_SHA256") == current.category_pack.check_digest
                    and (not current.category_pack.check_digest or
                         Path(os.getenv("CATFORGE_PAIR_REVIEW", "")) in current.category_pack.stamps),
                    "比较复验版本变更，需重新加载")
            require(current.category_pack.digest == digest and Path(path) in current.category_pack.stamps,
                    "图包已加载，禁止重复绑定")
            current.check_current()
            return snapshots
        return {**snapshots, code: bind(current, Path(path), digest)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise ValueError("冰箱品类包校验失败，禁止回退拼接") from exc
