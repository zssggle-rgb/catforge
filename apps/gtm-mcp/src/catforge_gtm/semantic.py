"""Only read verified exports. The factory and its profile sources stay outside the service."""

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, get_args

from pydantic import Field, JsonValue

from .catalog import Catalog, Digest, Material, ProductScope, Record, Text, canonical_hash, known, require, verified_lines

Domain = Literal["parsed", "claim", "audience", "scene", "task", "criterion", "industry", "battlefield"]


class GraphBinding(Record):
    graph: Text
    current: Path
    verify: Path
    package: Path
    manifest_sha256: Digest


class Edition(Record):
    graph: Text
    version: Text
    entry: Text
    manifest_sha256: Digest
    review_status: Text


class Definition(Record):
    domain: Domain
    node: Text
    kind: Text
    code: Text
    title: Text
    attributes: dict[str, JsonValue]


class Relation(Record):
    domain: Domain
    source: Text
    target: Text
    name: Text
    evidence: dict[str, JsonValue]


class Standard(Record):
    position: int = Field(gt=0)
    criterion: Text
    standard: Text
    common: tuple[str, ...]
    point: str | None
    response: str | None
    prerequisites: tuple[str, ...]
    support: str | None
    quote: str | None
    evidence_ids: tuple[str, ...]
    fields: tuple[str, ...]
    conditional: tuple[str, ...]


class Question(Record):
    node: Text
    number: Text
    role: Text
    factor: Text
    text: Text
    market: str | None
    assignment: Text
    role_evidence: tuple[dict[str, str], ...]
    paths: tuple[Standard, ...]


class Membership(Record):
    sku: Text
    node: Text
    market: Text
    field: str | None = None
    name: str | None = None
    role: str | None = None
    basis: str | None = None
    questions: str | None = None


@dataclass
class Profile:
    definitions: dict[str, Definition] = field(default_factory=dict)
    questions: list[Question] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    memberships: list[Membership] = field(default_factory=list)
    covered: set[Domain] = field(default_factory=set)


@dataclass
class Index:
    versions: dict[Domain, Edition] = field(default_factory=dict)
    profiles: dict[str, Profile] = field(default_factory=dict)
    parameters: dict[str, dict] = field(default_factory=dict)
    parameter_source: str | None = None


def split(value):
    return tuple(value.split(" | ")) if known(value) else ()


def question(node: str, sku: str, number: str, data: dict) -> Question:
    row = data["detail"]
    require((row["SKU"], row["问题编号"]) == (sku, number), "问题归属错误")
    paths = []
    for p in data["paths"]:
        require(all(p[k] == row[k] for k in ("SKU", "问题编号", "因素名称", "购买问题", "基础市场", "角色")),
                "选择依据与本款问题不符")
        paths.append(Standard(
            position=p["题内序号"], criterion=p["关注点编号"], standard=p["选择标准"],
            common=split(p["通用关注点"]), point=known(p["卖点编号"]), response=known(p["直接卖点"]),
            prerequisites=split(p["比较前提"]), support=known(p["支持范围"]), quote=known(p["厂家引文"]),
            evidence_ids=split(p["原文依据"]), fields=split(p["战场编码"]), conditional=split(p["条件归属"]),
        ))
    require({p.position for p in paths} == set(range(1, int(row["选择标准数"]) + 1)), "题内标准缺失")
    return Question(node=node, number=number, role=row["角色"], factor=row["因素名称"], text=row["购买问题"],
                    market=known(row["基础市场"]), assignment=row["去向"], role_evidence=data["role_evidence"], paths=paths)


# Do not export common-node global counts, other products' examples or factory review files.
KINDS = {
    "parsed": {"sku_parsed_selling_point"},
    "claim": {"common_selling_point"},
    "audience": {"common_audience"},
    "scene": {"sku_parsed_scene", "common_scene"},
    "task": {"sku_parsed_task", "common_task"},
    "criterion": {"sku_purchase_standard", "common_criterion"},
    "industry": {"assertion", "attribute_definition"},
    "battlefield": {"base_market", "value_battlefield", "sku_product_group", "sku_battlefield_question",
                    "sku_candidate_value_driver", "market_price_comparison"},
}
SHARED = {"common_selling_point", "common_audience", "common_scene", "common_task", "common_criterion",
          "base_market", "value_battlefield"}
LOCAL = {"sku_parsed_selling_point", "sku_parsed_scene", "sku_parsed_task", "sku_purchase_standard",
         "sku_battlefield_question", "sku_product_group", "sku_candidate_value_driver"}
COLUMNS = {
    "base_market": "name spec_fields specs",
    "sku_parsed_selling_point": "name statement interpretation prominence dimension review_status evidence",
    "sku_parsed_task": "本款任务 任务含义 厂家任务引文 原场景 原直接卖点 本任务比较前提 来源性质 unassigned_reason direct_gap",
    "sku_parsed_scene": "本款场景 含义 厂家场景引文 来源性质 unassigned_reason",
    "sku_purchase_standard": "native gaps key no_direct unassigned",
    "sku_product_group": "编号 角色 顾客利益 卖点明细",
    "sku_candidate_value_driver": "编号 名称 客户需求 比较指标 选择假设 证据范围 验证状态 选购依据 差异化依据 关联参数 直接回应卖点 比较前提卖点",
    "value_battlefield": "基础市场 战场编码 价值战场 优先问题",
}
LINKS = {
    "parsed": {"有解析卖点", "提炼自", "关联本款参数"},
    "claim": {"具有通用卖点", "表达"},
    "audience": {"厂家原文定位客群", "面向目标客群", "直接支撑客群购买理由"},
    "scene": {"有解析场景", "归入通用场景"},
    "task": {"有解析任务", "归入通用任务"},
    "criterion": {"有本款选择标准", "归入通用关注点"},
    "battlefield": {"本款购买问题", "本款价值主张", "支撑与配套卖点", "产品分组卖点", "候选价值驱动因素",
                    "使用场景", "用户任务", "同题目标客群", "采用本款选择标准", "本题回应产品分组",
                    "比较前提", "直接回应购买问题", "所属基础市场", "参与价值战场", "购买问题支持入场", "有条件待核",
                    "回应产品分组", "直接回应卖点", "比较前提卖点"},
}
EVIDENCE = ("question criterion position point local group driver field role code audience audience_id item "
            "scene_id task_id key evidence_id source_ids ref excerpt quote reason confidence field_meaning "
            "field_boundary field_status row_id slot fact_id scope source_quote point_id question_id").split()


def pick(row, fields):
    return {k: known(row[k]) for k in fields if k in row}


def verify_excerpt(material: Material, ev: dict):
    table = material.source.rsplit(".", 1)[-1]
    address = f"{material.raw_row_id}:{material.slot}"
    quote = ev["excerpt"] if ev["relation"] == "提炼自" else ev["quote"]
    require(material.slot is not None and ev["evidence_id"] in (f"{table}:{address}", f"{material.source}:{address}")
            and ev.get("source_table", material.source) == material.source
            and str(ev.get("row_id", material.raw_row_id)) == material.raw_row_id
            and ev.get("slot", material.slot) == material.slot and ev.get("ref", f"E{material.slot}") == f"E{material.slot}"
            and quote and any(quote in (v or "") for v in (material.label, material.value, material.tag) if isinstance(v, str)),
            "厂家引文与事实栏目不符")


def load_package(root, binding, scope, watch, check_receipt):
    d = root / binding.package
    manifest = json.loads(watch(d / "manifest.json"))
    current = json.loads(watch(root / binding.current))
    receipt = json.loads(watch(root / binding.verify))
    check_receipt(receipt, scope, binding.manifest_sha256)
    prefix = f"sources/{scope.project_id}-{binding.graph}-"
    batch = canonical_hash([scope.project_id, scope.category_code, binding.graph, manifest["version"]])
    require(receipt["is_current"] is True and receipt["current_entry"] == prefix + "current"
            and receipt["entry"] == current["entry"] and current["entry"].startswith(prefix + batch + "-batch-")
            and current["manifest_sha256"] == binding.manifest_sha256 == canonical_hash(manifest)
            and current["batch"] == manifest["batch_key"] == batch and manifest["schema_version"] == 1
            and current["graph"] == manifest["graph"] == binding.graph and current["version"] == manifest["version"]
            and current["review_status"] == manifest["review_status"]
            and manifest["fact_manifest_hash"] == scope.fact_manifest_hash
            and all(manifest["scope"][k] == getattr(scope, k) for k in ("project_id", "category_code", "snapshot")),
            "产品知识包与当前入口或事实版本不符")
    return manifest, Edition(**pick(current, Edition.model_fields))


def load_index(root, bindings, dictionary, scope: ProductScope, catalog: Catalog, watch, check_receipt):
    index, manifests = Index(), {}
    for domain, binding in bindings.items():
        manifests[domain], index.versions[domain] = load_package(root, binding, scope, watch, check_receipt)
        require(KINDS[domain].intersection(manifests[domain]["nodes"]), "产品知识绑定域与图类型不符")
    if "audience" in manifests and "parsed" in manifests:
        audience = manifests["audience"]
        require(audience.get("parsed_manifest") == manifests["parsed"]
                and audience.get("parsed_entry") == index.versions["parsed"].entry, "客群图引用了不同版本的解析卖点")
    for manifest in manifests.values():
        for key, dep in manifest.get("upstream", {}).items():
            version = index.versions.get(key)
            require(version and version.manifest_sha256 == canonical_hash(dep["manifest"])
                    and version.entry == dep["entry"], "上游产品知识未绑定或混版")
    if dictionary:
        raw = watch(root / dictionary)
        meta = json.loads(raw)
        ref = manifests.get("parsed", {}).get("field_dictionary", {})
        require(ref.get("sha256") == hashlib.sha256(raw).hexdigest() and ref["version"] == meta["version"]
                and meta["project_id"] == scope.project_id and meta["category_code"] == scope.category_code,
                "参数字典与解析卖点版本不符")
        index.parameter_source = meta.get("source_table")
        index.parameters = {k: pick(v, ("label", "meaning", "boundary", "status", "unit"))
                            for k, v in meta["fields"].items()}
    reader = Reader(catalog, index, scope)
    for domain in get_args(Domain):
        if domain in bindings and domain != "industry":
            reader.add(domain, root / bindings[domain].package, manifests[domain])
    reader.validate()
    return index


class Reader:
    def __init__(self, catalog, index, scope):
        self.catalog, self.index, self.scope = catalog, index, scope
        allowed = (catalog.grant.own | catalog.grant.competitors) & catalog.products.keys()
        self.owners, self.shared, self.keys, self.materials = {}, {}, {}, {}
        if catalog.grant.evidence:
            for sku in allowed:
                self.owners[catalog.products[sku].node] = sku
                self.index.profiles[sku] = Profile()
                for material in catalog.materials.get(sku, ()):
                    self.owners[material.evidence_id] = sku
                    self.materials[material.evidence_id] = material

    def add(self, domain, directory, manifest):
        hashes = manifest["output_sha256"]
        for name in ("review.json", "fact-references.jsonl"):
            raw = (directory / name).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == hashes[name], "知识索引摘要不符")
            if name == "review.json":
                review = json.loads(raw)
        for sku, profile in self.index.profiles.items():
            item = review["skus"].get(sku)
            if item is not None:
                uid = item["sku_node"] if domain == "parsed" else item
                require(uid == self.catalog.products[sku].node, "语义包 SKU 与事实节点不符")
                profile.covered.add(domain)
        counts = Counter()
        for node in verified_lines(directory / "nodes.jsonl", hashes["nodes.jsonl"]):
            counts[node["kind"]] += 1
            require(node["kind"] == "batch" or node["kind"] in KINDS[domain], "产品知识图节点类型不符")
            self.add_node(domain, node)
        require(counts == Counter(manifest["nodes"]), "节点数量与清单不符")
        for edge in verified_lines(directory / "edges.jsonl", hashes["edges.jsonl"]):
            for evidence in edge["evidence"]:
                if evidence["relation"] in LINKS[domain]:
                    self.add_link(domain, edge["from"], edge["to"], evidence)

    def add_node(self, domain, node):
        uid, kind, key, data = node["id"], node["kind"], node["key"], node["data"]
        if kind not in LOCAL | SHARED:
            return
        require(key[:2] == [self.scope.project_id, self.scope.category_code]
                and uid == kind + "-" + canonical_hash(key), "产品知识节点身份不符")
        code = key[-1]
        if kind in LOCAL:
            sku = key[3] if kind == "sku_parsed_selling_point" else key[2]
            if sku not in self.index.profiles:
                return
            profile = self.index.profiles[sku]
            require(domain in profile.covered and uid not in self.owners and data.get("sku", sku) == sku
                    and data.get("model", self.catalog.products[sku].model) == self.catalog.products[sku].model,
                    "本款语义归属不符")
            self.owners[uid] = sku
            self.keys[uid] = key
            if kind == "sku_battlefield_question":
                profile.questions.append(question(uid, sku, code, data))
                return
            if kind == "sku_parsed_selling_point":
                require(key[2] == self.scope.snapshot and data["id"] == code, "解析卖点版本或编号不符")
            if kind == "sku_purchase_standard":
                owner, question_id, code, position = data["key"]
                require(owner == sku and key[3] == code and json.loads(key[4]) == [question_id, position],
                        "选择标准归属错误")
            if kind in ("sku_product_group", "sku_candidate_value_driver"):
                require(data["detail"]["编号"] == code, "产品分组或驱动因素编号不符")
            target = profile.definitions
        else:
            require(uid not in self.shared and data.get("code", code) == code, "通用项代码重复或不符")
            target = self.shared
        values = data["detail"] if kind in ("sku_product_group", "sku_candidate_value_driver", "value_battlefield") else data
        target[uid] = Definition(domain=domain, node=uid, kind=kind, code=code, title=node["title"],
                                 attributes=pick(values, COLUMNS.get(kind, "name definition boundary contrast").split()))

    def add_link(self, domain, source, target, evidence):
        name = evidence["relation"]
        sku = self.owners.get(source) or self.owners.get(target)
        if not sku:
            return
        profile = self.index.profiles[sku]
        if name == "直接支撑客群购买理由" and "parsed" not in self.index.versions:
            return
        for uid in (source, target):
            if uid in self.shared:
                profile.definitions[uid] = self.shared[uid]
            else:
                require(self.owners.get(uid) == sku, "语义关系越界或端点缺失")
        if name in ("提炼自", "表达", "厂家原文定位客群"):
            verify_excerpt(self.materials[target if name == "提炼自" else source], evidence)
        detail = evidence.get("detail", {})
        require(evidence.get("sku", sku) == detail.get("SKU", sku) == sku
                and all(self.owners.get(v) == sku for v in evidence.get("source_ids", ()))
                and evidence.get("fact_id", target) == target, "语义依据与本款不符")
        if name in ("所属基础市场", "参与价值战场"):
            code = detail.get("战场编码") if name == "参与价值战场" else None
            market = self.shared[target]
            require((market.kind == "value_battlefield" and code == market.code) if code else
                    (market.kind == "base_market" and market.attributes["name"] == detail["基础市场"]), "战场归属错误")
            profile.memberships.append(Membership(
                sku=sku, node=target, market=self.shared[target].attributes["基础市场"] if code else detail["基础市场"],
                field=code, name=detail["价值战场"] if code else None, role=detail.get("最强角色") if code else None,
                questions=detail.get("购买问题"), basis=detail.get("直接依据")))
        if name in ("本款购买问题", "候选价值驱动因素", "直接回应购买问题", "比较前提", "采用本款选择标准"):
            qid = self.keys[target if name == "本款购买问题" else source][-1]
            require(evidence["question"] == qid, "关系与题号不符")
            if name == "采用本款选择标准":
                require(profile.definitions[target].attributes["key"] ==
                        [sku, qid, evidence["criterion"], evidence["position"]], "本题标准关系错误")
            if "point" in evidence:
                require(evidence["point"] == self.keys[target][-1], "本题卖点关系错误")
            if name == "候选价值驱动因素":
                require(profile.definitions[target].attributes["客户需求"] == qid, "驱动因素与问题不符")
        profile.relations.append(Relation(domain=domain, source=source, target=target, name=name,
                                          evidence=pick(evidence, EVIDENCE)))

    def validate(self):
        for sku, profile in self.index.profiles.items():
            anchor = self.catalog.products[sku].node
            linked = Counter(r.target for r in profile.relations if r.name == "本款购买问题" and r.source == anchor)
            require(linked == Counter(q.node for q in profile.questions), "本款问题挂接不完整")
            standards, direct, facts = set(), {}, defaultdict(dict)
            for r in profile.relations:
                ev = r.evidence
                if r.name == "采用本款选择标准":
                    standards.add((r.source, ev["position"], ev["criterion"]))
                if r.name == "直接回应购买问题":
                    direct[r.source, ev["position"], ev["criterion"], ev["point"]] = r.target
                if r.name == "提炼自":
                    facts[r.source][ev["ref"], ev["excerpt"]] = ev["evidence_id"]
            for node in profile.definitions.values():
                if node.kind == "sku_parsed_selling_point":
                    expected = {(e["ref"], e["excerpt"]) for e in node.attributes["evidence"]}
                    require(expected and expected == facts[node.node].keys(), "解析卖点缺少原文关系")
            for q in profile.questions:
                for p in q.paths:
                    key = (q.node, p.position, p.criterion)
                    require(key in standards, "问题缺少本题标准")
                    if p.point:
                        point = direct.get((*key, p.point))
                        require(bool(point), "缺少直接回应")
                        claim = profile.definitions[point].attributes
                        quotes = [e["excerpt"] for e in claim["evidence"]]
                        require(claim["name"] == p.response and " ｜ ".join(quotes) == p.quote
                                and set(p.evidence_ids) == set(facts[point].values()), "直接回应或原文依据缺失")
