"""Synthetic public contracts only. Real SKUs and private bindings never enter CI."""

import hashlib
import json
from collections import Counter

import pytest

from catforge_gtm.analysis import analyze
from catforge_gtm.catalog import Query, Selector, canonical_hash
from catforge_gtm.cli import application
from catforge_gtm.knowledge import read_market_members, read_products, read_t7, read_t8
from catforge_gtm.release import load_release

OWN = Selector(value="A", role="own")
PEER = Selector(value="B", role="own")
OTHER = Selector(value="X", role="competitor")


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package(root, scope, domain, nodes, edges, extra=None):
    directory = root / domain
    directory.mkdir()
    graph = "sample-" + domain
    prefix = f"sources/{scope.project_id}-{graph}-"
    batch = canonical_hash([scope.project_id, scope.category_code, graph, "v1"])
    entry = prefix + batch + "-batch-" + canonical_hash(["sample"])
    hashes = {}
    for name, records in (("nodes", nodes), ("edges", edges), ("fact-references", [])):
        file = directory / (name + ".jsonl")
        file.write_text("".join(json.dumps(x) + "\n" for x in records))
        hashes[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    skus = {s: "sku-" + canonical_hash([scope.project_id, scope.category_code, s]) for s in "AX"}
    if domain == "parsed":
        skus = {s: {"sku_node": node} for s, node in skus.items()}
    hashes["review.json"] = save(directory / "review.json", {"skus": skus})
    manifest = dict(graph=graph, schema_version=1, version="v1", batch_key=batch, review_status="approved",
                    scope=scope.model_dump(include={"project_id", "category_code", "snapshot"}),
                    nodes=dict(Counter(n["kind"] for n in nodes)), output_sha256=hashes,
                    fact_manifest_hash=scope.fact_manifest_hash, **(extra or {}))
    save(directory / "manifest.json", manifest)
    digest = canonical_hash(manifest)
    save(directory / "current.json", dict(graph=graph, batch=batch, entry=entry, version="v1",
                                         manifest_sha256=digest, review_status="approved"))
    save(directory / "verify.json", dict(receipt(scope, digest), is_current=True,
                                        entry=entry, current_entry=prefix + "current"))
    binding = dict(graph=graph, current=domain + "/current.json", package=domain,
                   verify=domain + "/verify.json", manifest_sha256=digest)
    return binding, dict(entry=entry, manifest=manifest)


def receipt(scope, digest):
    return dict(brain_id=scope.instance, source=scope.source_id, manifest_sha256=digest, status="verified",
                pages_missing_before=0, links_missing_before=0)


@pytest.fixture
def bundle(tmp_path, scope, grant):
    def build(fault=""):
        save(tmp_path / "verified.json", receipt(scope, scope.fact_manifest_hash))
        tags = [scope.project_id, scope.category_code]
        sources = [json.loads(row) for row in (tmp_path / "facts/nodes.jsonl").read_text().splitlines()]
        bindings, deps, anchors, points, standards, refs = {}, {}, {}, {}, {}, {}
        nodes, edges = [], []

        def node(kind, identity, **data):
            uid = kind + "-" + canonical_hash(tags + identity)
            nodes.append(dict(id=uid, key=tags + identity, data=data, kind=kind, title=kind))
            return uid

        def link(a, b, name, **kw):
            edges.append({"from": a, "to": b, "evidence": [dict(relation=name, **kw)]})

        for sku in "AX":
            anchors[sku] = "sku-" + canonical_hash(tags + [sku])
            raw = next(n for n in sources if n["kind"] == "selling_point"
                       and n["data"]["model_code"] == sku and n["data"]["slot"] == 4)
            pt = node("sku_parsed_selling_point", [scope.snapshot, sku, "r", "S1"], id="S1", sku=sku, name="节能",
                      evidence=[dict(ref="E4", excerpt="节能")])
            points[sku] = pt
            link(anchors[sku], pt, "有解析卖点", sku=sku, item="S1")
            refs[sku] = f'{raw["data"]["source_table"].split(".")[-1]}:{raw["data"]["row_id"]}:4'
            link(pt, raw["id"], "提炼自", evidence_id=refs[sku], fact_id=raw["id"], ref="E4",
                 excerpt="错误引文" if fault == "excerpt" else "节能", slot=9 if fault == "slot" else 4)
        stamp = save(tmp_path / "dict.json", dict(project_id=scope.project_id, category_code=scope.category_code,
                                                 version="v1", fields={"energy_level": {"label": "能效等级"}}))
        bindings["parsed"], deps["parsed"] = package(
            tmp_path, scope, "parsed", nodes, edges, {"field_dictionary": {"version": "v1", "sha256": stamp}})
        nodes, edges = [], []
        audience = node("common_audience", ["AU1"], code="AU1", definition="家庭")
        link(anchors["A"], audience, "面向目标客群", sku="A", code="AU1")
        link(points["A"], audience, "直接支撑客群购买理由", sku="A")
        bindings["audience"], _ = package(
            tmp_path, scope, "audience", nodes, edges,
            dict(parsed_manifest=deps["parsed"]["manifest"],
                 parsed_entry="wrong" if fault == "audience" else deps["parsed"]["entry"]))
        nodes, edges = [], []
        for sku in "AX":
            key = [sku, "Q1", "C1", 1]
            standard = node("sku_purchase_standard", [sku, "C1", '["Q1",1]'], key=key, native={})
            standards[sku] = standard
            link(anchors[sku], standard, "有本款选择标准", key=key)
        bindings["criterion"], deps["criterion"] = package(tmp_path, scope, "criterion", nodes, edges)
        nodes, edges = [], []
        base = node("base_market", ["K01"], name="厨房")
        field = node("value_battlefield", ["M1"], detail={"基础市场": "厨房", "成员SKU数": "999"})
        for sku in "AX":
            row = {"SKU": sku, "问题编号": "Q1", "因素名称": "节能" if sku == "A" else "用电成本",
                   "基础市场": "厨房", "角色": "核心选购因素", "购买问题": "能耗如何", "选择标准数": "1",
                   "去向": "未归入本市场目录" if sku == "A" else "有据归属"}
            path = dict(row, 题内序号="1", 关注点编号="C1", 选择标准="耗电", 通用关注点="CR1",
                        卖点编号="S1", 直接卖点="节能", 比较前提="", 支持范围="声明", 厂家引文="节能",
                        原文依据=refs[sku], 战场编码="" if sku == "A" else "M1", 条件归属="")
            if fault == "path":
                path["厂家引文"] = "其他栏目的声明"
            q = node("sku_battlefield_question", [sku, "Q1"], detail=row, role_evidence=[], paths=[path])
            if not (fault == "orphan" and sku == "A"):
                link(anchors[sku], q, "本款购买问题", sku=sku, question="Q1")
            link(q, standards[sku], "采用本款选择标准", question="Q1", criterion="C1", position=1)
            link(q, points["X" if fault == "cross" else sku], "直接回应购买问题",
                 question="Q1", criterion="C1", position=1, point="S1")
            link(anchors[sku], base, "所属基础市场", detail={"SKU": sku, "基础市场": "厨房"})
            if sku == "X":
                link(anchors[sku], field, "参与价值战场",
                     detail={"SKU": sku, "价值战场": "省电", "战场编码": "M1", "最强角色": "核心选购因素"})
                link(field, q, "购买问题支持入场", sku=sku, question="Q1", field="M1")
            driver = node("sku_candidate_value_driver", [sku, "D1"], sku=sku,
                          detail={"编号": "D1", "客户需求": "Q1", "验证状态": "候选"})
            link(q, driver, "候选价值驱动因素", sku=sku, question="Q1", driver="D1")
        if fault == "mixed":
            deps["parsed"]["manifest"]["version"] = "different"
        bindings["battlefield"], _ = package(tmp_path, scope, "battlefield", nodes, edges, {"upstream": deps})
        value = dict(scope=scope.model_dump(exclude={"period", "algorithm"}), mode="products",
                     grant=grant.model_dump(mode="json"), facts="facts", facts_verify="verified.json",
                     knowledge=bindings, field_dictionary="dict.json")
        return value
    return build


def load(root, value):
    save(root / "release.json", value)
    return load_release(root / "release.json")


def test_consumers_keep_local_meaning_and_single_side_evidence(tmp_path, bundle):
    snap = load(tmp_path, bundle())
    assert snap.rankings is None
    solo = read_t7(snap, OWN)
    family = read_t7(snap, Selector(value="Ａ型-1", role="own", lookup="model"), portfolio=(PEER,))
    pair = read_t8(snap, OWN, OTHER, version=solo.version)
    reverse = read_products(snap, [OTHER, OWN, OWN])
    a = solo.products["A"]
    assert a == family.products["A"] == pair.products["A"] == reverse.products["A"]
    assert list(reverse.products) == ["X", "A"]
    assert a.questions[0].assignment == "未归入本市场目录" and a.questions[0].factor == "节能"
    assert pair.products["X"].questions[0].factor == "用电成本"
    assert pair.products["X"].questions[0].paths[0].evidence_ids[0].endswith(":3:4")
    assert a.parameters["energy_level"].label == "能效等级"
    assert any(f.display_rank == 1 for f in a.materials) and any(f.kind == "audience_text" for f in a.materials)
    assert "battlefield_missing" in family.products["B"].gaps and not family.products["B"].questions
    assert "claim_unbound" in a.gaps
    assert "成员SKU数" not in pair.model_dump_json()
    assert read_market_members(snap, field="M1").members[0].sku == "X"
    narrowed = read_market_members(snap, market="厨房", selectors=[OWN, PEER])
    assert [m.sku for m in narrowed.members] == ["A"] and narrowed.missing_skus == ("B",)
    with pytest.raises(ValueError):
        read_market_members(snap)
    a.definitions[0].attributes.clear()
    assert read_t7(snap, OWN).products["A"] == pair.products["A"]


def test_product_only_missing_and_hidden(tmp_path, bundle):
    data = bundle()
    data["grant"] = dict(own=["A"], evidence=True)
    snap = load(tmp_path, data)
    assert read_t7(snap, OWN).products["A"].questions
    assert not read_market_members(snap, field="M1").members
    with pytest.raises(ValueError):
        read_t8(snap, OWN, OTHER)
    assert application(snap, "private")
    with pytest.raises(ValueError):
        analyze(snap, Query(competitor="X"))
    data["grant"]["evidence"] = False
    hidden = load(tmp_path, data)
    with pytest.raises(ValueError):
        application(hidden, "private")
    a = read_t7(hidden, OWN).products["A"]
    assert not a.materials and not a.identity.facts and not a.definitions and a.gaps == ("evidence_hidden",)
    with pytest.raises(ValueError):
        read_market_members(hidden, market="厨房")
    data["grant"]["evidence"] = True
    data.pop("knowledge")
    data.pop("field_dictionary")
    plain = load(tmp_path, data)
    assert "battlefield_unbound" in read_t7(plain, OWN).products["A"].gaps
    short = read_products(plain, [OWN], sections=frozenset()).products["A"]
    assert not short.gaps and not short.materials
    data.pop("mode")
    with pytest.raises(ValueError):
        load(tmp_path, data)


def test_lookup_and_switch(tmp_path, bundle):
    snap = load(tmp_path, bundle())
    with pytest.raises(ValueError, match="歧义"):
        read_t8(snap, OWN, Selector(value="共用型-1", role="competitor", lookup="model"))
    for value in ("X", "unknown"):
        with pytest.raises(ValueError, match="未找到"):
            read_t7(snap, Selector(value=value, role="own"))
    with pytest.raises(ValueError):
        read_t8(snap, OTHER, OWN)
    with pytest.raises(ValueError):
        read_t7(snap, OWN, portfolio=(OTHER,))
    with pytest.raises(ValueError):
        read_t7(snap, OWN, version="stale")
    save(tmp_path / "parsed/current.json", {})
    with pytest.raises(ValueError, match="切换"):
        read_t7(snap, OWN)


def test_partial_audience(tmp_path, bundle):
    data = bundle()
    data.pop("field_dictionary")
    data["knowledge"] = {"audience": data["knowledge"]["audience"]}
    a = read_t7(load(tmp_path, data), OWN).products["A"]
    assert "audience" in a.covered and "audience_support_unavailable" in a.gaps
    assert [r.name for r in a.relations] == ["面向目标客群"]


@pytest.mark.parametrize("fault", ["orphan", "cross", "mixed", "digest", "stale", "dict", "unbound",
                                   "audience", "slot", "path", "excerpt", "domain"])
def test_fail_closed(tmp_path, bundle, fault):
    data = bundle(fault)
    if fault == "digest":
        (tmp_path / "criterion/edges.jsonl").write_text("")
    if fault == "stale":
        ref = tmp_path / "battlefield/verify.json"
        save(ref, dict(json.loads(ref.read_bytes()), is_current=False))
    if fault == "dict":
        save(tmp_path / "dict.json", {})
    if fault == "unbound":
        del data["knowledge"]["criterion"]
    if fault == "domain":
        data["knowledge"]["claim"] = data["knowledge"].pop("audience")
    with pytest.raises(ValueError):
        load(tmp_path, data)
