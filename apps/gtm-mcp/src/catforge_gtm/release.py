"""Read immutable factory archives only. Never import the factory or connect to its database."""

import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .category_pack import CategoryPack

from pydantic import Field, model_validator

from .catalog import Catalog, Digest, Grant, ProductScope, Record, Scope, Text, canonical_hash, read_facts, require, verified_lines
from .choices import ChoiceBinding, ChoiceScope, Choices, add_own_choices, load_choices
from .semantic import Domain, GraphBinding, Index, Membership, load_index
from .ranking import Board, Rankings
from .observations import Observations
from .retail import MarketBands, MetricWeekly, WeeklyEdition


class Audit(Record):
    directory: Path
    pairs_sha256: Digest
    # Optional, independently published candidate scope, never inferred from observed pairs.
    pools: dict[Text, frozenset[Text]] | None = None


class Binding(GraphBinding):
    brand: Text
    audit: Audit | None = None


class MonitorGrant(Grant):
    """Explicit opt-in for a pool with no authorized own SKU. Never invent an anchor."""
    own: frozenset[Text] = Field(max_length=0)
    competitors: frozenset[Text] = Field(min_length=1)
    evidence: Literal[True]
    monitor_only: Literal[True]


class Release(Record):
    mode: Literal["ranked", "products", "choices"] = "ranked"
    scope: Scope | ChoiceScope | ProductScope
    choices: ChoiceBinding | None = None
    grant: Grant | MonitorGrant
    supplemental_own: frozenset[Text] = frozenset()
    supplemental_pool_own: frozenset[Text] = frozenset()
    supplemental_competitors: frozenset[Text] = frozenset()
    expert_members: frozenset[Text] = frozenset()
    category_releases: dict[Text, Digest] = {}
    facts: Path
    facts_verify: Path
    rankings: list[Binding] = []
    knowledge: dict[Domain, GraphBinding] = {}
    field_dictionary: Path | None = None
    observations_sha256: Digest | None = None
    metric_weekly_sha256: Digest | None = None
    market_bands_sha256: Digest | None = None
    own_choices_sha256: Digest | None = None

    @model_validator(mode="after")
    def capabilities(self):
        if self.expert_members:
            require(self.mode == "choices" and self.own_choices_sha256 and self.metric_weekly_sha256
                    and self.grant.evidence and self.expert_members <= self.grant.own | self.grant.competitors
                    and self.expert_members.isdisjoint(self.supplemental_competitors | self.supplemental_own
                                                       | self.supplemental_pool_own), "专家新增清单与原清单冲突")
        if self.own_choices_sha256:
            require(self.mode == "choices" and self.metric_weekly_sha256 and self.grant.evidence,
                    "补充选购图需要选购权限及正式周表")
        if self.supplemental_own:
            require(self.mode == "choices" and self.metric_weekly_sha256 and self.grant.evidence
                    and self.supplemental_own <= self.grant.own, "补充本品需要明确授权及正式图包")
        if self.supplemental_pool_own:
            require(self.own_choices_sha256 and self.supplemental_pool_own <= self.grant.own
                    and self.supplemental_pool_own.isdisjoint(self.supplemental_own | self.supplemental_competitors),
                    "池内补充本品需要独立授权和已批准的选购关系")
        if self.supplemental_competitors:
            require(self.mode == "choices" and self.metric_weekly_sha256 and self.grant.evidence
                    and self.supplemental_competitors <= self.grant.competitors, "补充竞品需要明确授权及正式图包")
        if isinstance(self.grant, MonitorGrant):
            require(self.mode == "choices" and self.metric_weekly_sha256 and not self.rankings
                    and not self.category_releases, "仅监控品类必须绑定授权周表和选购图")
        require((self.mode == "choices") == bool(self.choices), "选购图与服务模式不符")
        if self.mode == "choices":
            require(isinstance(self.scope, (ChoiceScope, Scope)) and self.grant.competitors
                    and (not self.rankings or isinstance(self.scope, Scope)), "选购图需要期次和授权，原榜还需要算法")
            return self
        if self.mode == "ranked":
            require(isinstance(self.scope, Scope) and self.rankings and self.grant.competitors,
                    "竞品查询需要排名版本、榜单与竞品授权")
        else:
            require(not self.rankings, "纯产品版本不应绑定榜单")
        return self


@dataclass(frozen=True)
class Snapshot:
    scope: ProductScope
    version: str
    catalog: Catalog
    rankings: Rankings | None
    knowledge: Index
    watched: tuple[tuple[Path, str], ...] = ()
    sample: bool = False
    choices: Choices | None = None
    observations: Observations | None = None
    weekly_edition: WeeklyEdition | None = None
    market_bands: MarketBands | None = None
    category_pack: "CategoryPack | None" = None

    def check_current(self):
        if self.category_pack:
            self.category_pack.check_current()
        for path, digest in self.watched:
            require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "入口已切换，请重新加载")


def checked(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected, "文件摘要错误")
    return data


def table(data: bytes):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    require(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames), "逐对表头无效")
    for row in reader:
        require(None not in row and None not in row.values(), "逐对表列数错误")
        yield row


def verify_audit(directory: Path, audit: Audit, manifest: dict, fact_nodes: str, published: dict) -> dict:
    hashes = manifest["source_sha256"]
    summary = json.loads(checked(directory / "运行摘要.json", hashes["运行摘要.json"]))
    require(all(summary[k] == v for k, v in manifest["scope"].items())
            and summary["version"] == manifest["algorithm"]
            and summary["input_hashes"]["fact_nodes"] == fact_nodes, "逐对表版本错误")
    overview = list(table(checked(directory / "本品汇总.csv", hashes["本品汇总.csv"])))
    anchors = {r["本品SKU"]: r for r in overview}
    require(anchors.keys() == published.keys() and len(anchors) == len(overview) == summary["anchors"],
            "逐对名单错误")
    if audit.pools is not None:
        require(audit.pools.keys() == anchors.keys(), "候选范围缺少本品")
    full = table(checked(directory / "逐款竞品全榜.csv", hashes["逐款竞品全榜.csv"]))
    results = {sku: [] for sku in anchors}
    statuses = Counter()
    for row in table(checked(directory / "逐对候选核验.csv", audit.pairs_sha256)):
        sku = row["本品SKU"]
        require(sku in anchors and row["本品型号"] == anchors[sku]["本品型号"], "逐对型号错误")
        if row["结论"] == "认定":
            require(row == next(full, None), "逐对表与全榜不符")
        results[sku].append(row)
        statuses[row["结论"]] += 1
    require(next(full, None) is None and statuses == Counter(summary["statuses"])
            and statuses.total() == summary["candidates"], "逐对表与摘要不符")
    for sku, rows in results.items():
        counts = Counter(row["结论"] for row in rows)
        require(len(rows) == int(anchors[sku]["候选"])
                and all(counts[k] == int(anchors[sku][k]) for k in ("认定", "待核", "排除")),
                "逐款状态数量错误")
        top = [r for r in rows if r["结论"] == "认定" and int(r["名次"]) <= manifest["top_n"]]
        require(sorted(top, key=lambda r: r["候选SKU"]) == sorted(published[sku], key=lambda r: r["候选SKU"]),
                "逐对表与入图榜单不符")
    return results


def read_graph(path: Path, manifest: dict, rankings: Rankings) -> dict:
    hashes = manifest["output_sha256"]
    audit = json.loads(checked(path / "review.json", hashes["review.json"]))
    anchors = audit["anchors"]
    products = rankings.catalog.products
    require(anchors and len(anchors) == manifest["counts"]["anchors"]
            and all(products[sku].node == node and products[sku].brand == manifest["scope"]["brand"]
                    for sku, node in anchors.items()), "品牌或本品身份不符")
    rows = {sku: [] for sku in anchors}
    counts, ties = {}, defaultdict(list)
    owners = {uid: sku for sku, uid in anchors.items()}
    for edge in verified_lines(path / "edges.jsonl", hashes["edges.jsonl"]):
        for item in edge["evidence"]:
            if item["relation"] == "有竞品榜":
                sku = owners[edge["from"]]
                require(sku not in counts and edge["to"] == audit["lists"][sku]
                        and item["top_n"] == manifest["top_n"], "竞品榜入口错误")
                counts[sku] = item["published"]
            if item["relation"] != "入选本款竞品榜":
                continue
            row = item["detail"]
            sku, peer = row["本品SKU"], row["候选SKU"]
            require(anchors[sku] == edge["from"] and products[peer].node == audit["skus"][peer] == edge["to"]
                    and item["period"] == manifest["scope"]["period"] and item["algorithm"] == manifest["algorithm"]
                    and item["rank"] == int(row["名次"]) <= manifest["top_n"] and row["结论"] == "认定",
                    "竞品边与原榜不符")
            rows[sku].append(row)
            ties[sku, item["rank"]].append(item["tied"])
    require(counts == {k: len(v) for k, v in rows.items()} and sum(counts.values()) == manifest["counts"]["pairs"]
            and all(set(group) == {len(group)} for group in ties.values()), "竞品数量或并列错误")
    return rows


def check_receipt(receipt: dict, scope: ProductScope, digest: str):
    require(receipt["status"] == "verified" and receipt["manifest_sha256"] == digest
            and receipt["brain_id"] == scope.instance and receipt["source"] == scope.source_id
            and receipt["pages_missing_before"] == receipt["links_missing_before"] == 0
            and not receipt.get("differences"), "图谱验收回执与实例、来源或版本不符")


def load_release(file: Path) -> Snapshot:
    root = file.parent
    watched = []

    def watch(path):
        raw = path.read_bytes()
        watched.append((path, hashlib.sha256(raw).hexdigest()))
        return raw

    release = Release.model_validate_json(watch(file))
    scope = release.scope
    check_receipt(json.loads(watch(root / release.facts_verify)), scope, scope.fact_manifest_hash)
    metrics = None
    if release.metric_weekly_sha256:
        raw = checked(root / "metric-weekly.json", release.metric_weekly_sha256)
        metrics = MetricWeekly.model_validate_json(raw)
    extras = metrics.supplemental(release.supplemental_own, release.supplemental_competitors,
                                  release.supplemental_pool_own, release.expert_members) if metrics else {}
    catalog = read_facts(root / release.facts, scope, release.grant, supplemental=extras,
                         supplemental_competitors=release.supplemental_competitors | release.expert_members)
    if metrics:
        metrics.bind(catalog, scope)
    observations = None
    if release.observations_sha256:
        raw = (root / "observations.json").read_bytes()
        require(hashlib.sha256(raw).hexdigest() == release.observations_sha256, "补充资料摘要不符")
        observations = Observations.model_validate_json(raw)
        require(not metrics or not (observations.weekly or "weekly" in observations.windows),
                "已绑定正式周成交，不接受补充周表")
        observations.bind(catalog, scope)
    rankings = Rankings(catalog) if release.rankings else None
    facts = json.loads(watch(root / release.facts / "manifest.json"))
    require(canonical_hash(facts) == scope.fact_manifest_hash, "事实版本已切换")
    knowledge = load_index(root, release.knowledge, release.field_dictionary, scope, catalog, watch, check_receipt)
    bands = None
    if release.market_bands_sha256:
        bands = MarketBands.model_validate_json(checked(root / "market-bands.json", release.market_bands_sha256))
        require(metrics and "battlefield" in knowledge.versions and scope.fact_manifest_hash == bands.facts
                and knowledge.versions["battlefield"].manifest_sha256 == bands.battle
                and getattr(scope, "period", None) == bands.period, "价格带与市场图或业务期不符")
    for row in metrics.roster if metrics else ():
        if row.profile:
            item = knowledge.profiles[row.model_code]
            require(not item.memberships, "重复补充市场")
            item.memberships.append(Membership(sku=row.model_code, node=row.profile.node, market=row.profile.market,
                                               basis=row.profile.evidence_id))
    for binding in release.rankings:
        path = root / binding.package
        current = json.loads(watch(root / binding.current))
        manifest = json.loads(watch(path / "manifest.json"))
        receipt = json.loads(watch(root / binding.verify))
        check_receipt(receipt, scope, binding.manifest_sha256)
        require(receipt.get("is_current") is True and receipt["entry"] == current.get("entry")
                and manifest["schema_version"] == 1
                and manifest["batch_key"] == canonical_hash(
                    [scope.project_id, scope.category_code, binding.graph, manifest["version"]])
                and current["manifest_sha256"] == binding.manifest_sha256 == canonical_hash(manifest)
                and current["graph"] == manifest["graph"] == binding.graph
                and current["version"] == manifest["version"] and current["batch"] == manifest["batch_key"]
                and manifest["fact_manifest_hash"] == scope.fact_manifest_hash
                and manifest["algorithm"] == scope.algorithm
                and manifest["scope"] == dict(project_id=scope.project_id, category_code=scope.category_code,
                                              period=scope.period, snapshot=scope.snapshot, brand=binding.brand)
                and manifest["approved_review_sha256"] == canonical_hash(manifest["source_sha256"]),
                "竞品包与当前入口或指定范围不符")
        audit = binding.audit
        board = Board(graph=binding.graph, version=current["version"], batch=current["batch"],
                      manifest_sha256=binding.manifest_sha256, top_n=manifest["top_n"],
                      pairs_sha256=audit.pairs_sha256 if audit else None)
        rows = read_graph(path, manifest, rankings)
        if audit:
            rows = verify_audit(root / audit.directory, audit, manifest, facts["output_sha256"]["nodes"], rows)
        for sku, group in rows.items():
            pool = audit.pools[sku] if audit and audit.pools is not None else None
            rankings.add(sku, board, group, pool)
    choices = (load_choices(root, release.choices, scope, catalog, watch, check_receipt)
               if release.choices else None)
    if metrics and metrics.pool_pairs is not None:
        require(choices and metrics.pool_pairs <= choices.edges.keys(), "监控池引用了未批准的选购关系")
        allowed = release.grant.own | release.grant.competitors
        choices = Choices(choices.edition, choices.members & allowed,
                          {k: v for k, v in choices.edges.items() if k in metrics.pool_pairs})
    if release.own_choices_sha256:
        data = watch(root / "own-choices.json")
        require(hashlib.sha256(data).hexdigest() == release.own_choices_sha256 and metrics.pool_pairs is not None,
                "补充选购图摘要或范围不符")
        choices = add_own_choices(choices, catalog, scope, metrics, release, json.loads(data))
    if choices:
        require({v.manifest_sha256 for v in knowledge.versions.values()} <= {
            json.loads(watch(root / path))["manifest_sha256"] for path in release.choices.upstream.values()
        }, "产品知识与选购图不在同一版本")
    snapshot = Snapshot(scope, watched[0][1], catalog, rankings, knowledge, tuple(watched), choices=choices,
                        observations=observations, weekly_edition=metrics.edition if metrics else None,
                        market_bands=bands)
    snapshot.check_current()
    return snapshot


def load_collection(file: Path) -> dict[str, Snapshot]:
    primary = load_release(file)
    require(primary.catalog.grant.own, "默认品类需要获准的本品")
    loaded = {primary.scope.category_code: primary}
    children = Release.model_validate_json(checked(file, primary.version)).category_releases
    for code, digest in children.items():
        require(re.fullmatch("[A-Z][A-Z_]{0,63}", code) and code not in loaded, "品类目录冲突")
        path = file.parent / code / "release.json"
        require(not path.parent.is_symlink() and not path.is_symlink(), "不支持链接目录")
        meta = Release.model_validate_json(checked(path, digest))
        require(not meta.category_releases and meta.scope.category_code == code
                and meta.scope.project_id == primary.scope.project_id
                and meta.scope.source_id == primary.scope.source_id, "品类来源不匹配")
        snap = load_release(path)
        require(snap.version == digest, "品类版本已切换")
        loaded[code] = snap
    if children:
        require(all(s.weekly_edition and s.catalog.grant.evidence and s.choices for s in loaded.values()),
                "缺少品类上游资料")
    return loaded
