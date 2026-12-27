"""Product definition consumers use T2 identities, not model-name guesses or title similarity."""

import asyncio
from dataclasses import replace

import pytest
from jsonschema import validate

from catforge_gtm.catalog import Material, Selector
from catforge_gtm.categories import RoutingError
from catforge_gtm.cli import PROFILE, application, collection_application
from catforge_gtm.definition import CORE, SUPPORT, read_product_definitions
from catforge_gtm.profile import ProfileRequest, get_sku_profile
from catforge_gtm.semantic import Definition, Relation
from test_categories import samples
from test_knowledge import bundle, load
from test_transport import client


@pytest.fixture
def snap(tmp_path, bundle):
    s = load(tmp_path, bundle())
    p = s.knowledge.profiles["A"]
    anchor = s.catalog.products["A"].node
    pt = next(d for d in p.definitions.values() if d.kind == "sku_parsed_selling_point")

    def link(src, dst, name, **evidence):
        p.relations.append(Relation(source=src, target=dst, domain="battlefield", name=name, evidence=evidence))

    for i, benefit in [(10, "官方合作背书"), (2, "低功耗运行"), (3, "日常节能")]:
        code, role = f"M{i}", CORE if i == 2 else SUPPORT
        key = "group-" + code
        p.definitions[key] = Definition(domain="battlefield", kind="sku_product_group", title=benefit,
            node=key, code=code, attributes={"角色": role, "顾客利益": benefit, "卖点明细": ["S1"]})
        link(anchor, key, role, group=code)
        link(key, pt.node, "产品分组卖点", group=code, point="S1")
    s.catalog.materials["A"] += (
        Material(kind="positioning", evidence_id="pos", source="sample", role="厂家定位", value="智能节能"),
        Material(kind="parameter", evidence_id="config", source="sample", label="test_field", value=0),
    )
    s.knowledge.parameters["test_field"] = dict(label="待机功耗", status="已确认")
    link(pt.node, "config", "关联本款参数", field="test_field")
    return s


def test_cooling_only_restricts_family_copy_without_changing_sources(snap):
    from catforge_gtm.definition import _project
    from catforge_gtm.knowledge import read_products
    data = read_products(snap, [Selector(role="own", value="A")])
    data = data.model_copy(update={"scope": data.scope.model_copy(update={"category_code": "AC"})})
    k = data.products["A"]
    raw = Material(kind="positioning", evidence_id="multi", value="速冷暖", source="sample")
    mode = Material(kind="parameter", evidence_id="mode", source="sample", label="temperature", value="单冷")
    unconfirmed = k.model_copy(update={"materials": k.materials + (raw,)})
    assert raw in _project(data, unconfirmed).positioning
    single = k.model_copy(update={"materials": unconfirmed.materials + (mode,)})
    d = _project(data, single)
    assert raw not in d.positioning and raw in single.materials
    assert "单冷" in d.gaps[0] and "mode" in d.gaps[0] and d.points and d.groups
    conflict = single.model_copy(update={"materials": single.materials + (mode.model_copy(
        update={"value": "冷暖", "evidence_id": "other"}),)})
    assert raw in _project(data, conflict).positioning
    pt = next(p for p in single.definitions if p.kind == "sku_parsed_selling_point")
    pt.attributes["name"] = "低温制热"
    result = _project(data, single)
    assert not result.groups and not result.points


def test_category_card_projects_only_compatible_claims_and_passages():
    from catforge_gtm.category_projection import _card_claims
    b = dict(parameters={"P.temperature": dict(raw="单冷")}, position=dict(text="冬季送暖"),
             passages={"a": dict(text="快速制冷"), "b": dict(text="垂直暖风")},
             reasons={"H1": dict(text="快速降温"), "H2": dict(text="低温制热")})
    meta = dict(reasons={h: dict(factors=[], refs=["a", "b"]) for h in b["reasons"]})
    reasons, position = _card_claims("AC", b, meta)
    assert position is None and list(reasons) == ["H1"]
    assert reasons["H1"]["refs"] == ["a"] and len(reasons["H1"]["quotes"]) == 1
    b["parameters"].clear()
    raw, position = _card_claims("AC", b, meta)
    assert position == b["position"] and len(raw) == 2 and len(raw["H1"]["quotes"]) == 2


def test_batch_reuses_one_point_for_several_groups(snap):
    a, x = read_product_definitions(snap, [Selector(role="own", value="A"),
                                            Selector(role="competitor", value="X")]).values()
    assert a.status == "ok" and a.version == x.version == snap.version
    assert [g.section for g in a.groups] == ["core", "support", "endorsement"]
    assert len(a.points) == 1 and not a.ungrouped
    point = a.points["S1"]
    assert point.specifications[0].material.value == 0
    assert point.evidence_scope == "linked_parameters"
    assert point.quotes[0].evidence_id in {m.evidence_id for m in (*a.positioning, *a.originals)}
    assert point.quotes[0].excerpt == "节能"
    assert x.points["S1"].node != point.node
    assert x.points["S1"].evidence_scope == "manufacturer_only"
    assert not x.groups and x.ungrouped == ("S1",) and x.status == "partial"


def test_audience_descriptions_are_not_product_evidence(snap):
    p = snap.knowledge.profiles["A"]
    edge = next(r for r in p.relations if r.name == "提炼自")
    snap.catalog.materials["A"] += (
        Material(kind="audience_text", evidence_id="target", source="sample", value="独居人群"),)
    extra = edge.model_copy(update={"target": "target", "evidence": {"excerpt": "独居人群"}})
    p.relations.append(extra)
    result = get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku="A"))
    assert "独居人群" not in result.model_dump_json()
    p.relations.remove(edge)
    with pytest.raises(ValueError, match="缺少原文"):
        get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku="A"))


def test_followup_keeps_performance_and_conditions_together(snap):
    p = snap.knowledge.profiles["A"]
    p.relations[:] = [r for r in p.relations if r.name != "关联本款参数"]
    edge = next(r for r in p.relations if r.name == "提炼自")
    excerpts = ["标称每天节电5%", "仅限节能模式", "省电"]
    snap.catalog.materials["A"] += (
        Material(kind="selling_point", evidence_id="power", source="sample", value="，".join(excerpts)),)
    p.relations.extend(edge.model_copy(update={"target": "power", "evidence": {"excerpt": excerpt}})
                       for excerpt in excerpts)
    p.relations.append(edge.model_copy(update={"target": "pos", "evidence": {"excerpt": "智能节能"}}))
    result = get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku="A"))
    reply = next(q for q in result.follow_ups if "原文依据" in q.question)
    assert all(part in reply.answer for part in excerpts) and "智能节能" not in reply.answer
    assert len(reply.evidence_refs) >= len(excerpts) + 1


def test_sdk_profile(snap):
    async def run():
        async with client(application(snap, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == PROFILE.name)
            args = dict(sku="A", profile_type="product_definition")
            validate(args, tool.inputSchema)
            result = await session.call_tool(tool.name, args)
            data = result.structuredContent
            assert not result.isError, result.content
            validate(data, tool.outputSchema)
            assert data["definition"]["question_id"] == "PR-05"
            text = result.content[0].text
            assert "待机功耗为0" in text and "品牌背书" in text and "S1" not in text
            assert len(data["follow_ups"]) == 3
            for e in data["provenance"]["evidence"]:
                link = data
                for key in e["field_path"].split("/")[1:]:
                    link = link[int(key)] if isinstance(link, list) else link[key]
                assert link
            alias = await session.call_tool(tool.name, dict(sku="A型-1", lookup="model"))
            assert alias.structuredContent == data
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            reply = await session.call_tool(tool.name, dict(args, follow_up=follow, version=data["version"]))
            assert reply.structuredContent["reply"] == data["follow_ups"][0]
            for bad in [dict(sku="missing"), dict(sku="共用型-1", lookup="model"),
                        dict(sku="A", version="old"), dict(sku="A", profile_type="consumer"),
                        dict(sku="A", project_id="elsewhere"), dict(sku="A", category_code="TV"),
                        dict(sku="X", follow_up=follow, version=data["version"])]:
                denied = await session.call_tool(tool.name, bad)
                assert denied.isError and not denied.structuredContent
    asyncio.run(run())


def test_unavailable_hidden_and_stale(tmp_path, snap):
    def read(sku):
        return get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku=sku))

    assert read("X").definition.ungrouped
    assert read("B").status == "partial"
    snap.catalog.materials["B"] = ()
    no_info = read("B")
    assert no_info.status == "unavailable" and not no_info.follow_ups
    assert "没有可展示" in no_info.text()
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
    with pytest.raises(RoutingError):
        read("A")
    with pytest.raises(PermissionError):
        read_product_definitions(snap, [Selector(role="own", value="A")])
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": True})
    (tmp_path / "release.json").write_text("{}")
    with pytest.raises(ValueError, match="切换"):
        read("A")


@pytest.mark.parametrize("problem", ["role", "target", "field", "list"])
def test_no_guessing_or_inventing_edges(snap, problem):
    p = snap.knowledge.profiles["A"]
    group = p.definitions["group-M2"]
    if problem == "role":
        group.attributes["角色"] = SUPPORT
    elif problem == "list":
        group.attributes["卖点明细"].append("S2")
    elif problem == "target":
        p.relations[:] = [r for r in p.relations if r.source != group.node]
    else:
        p.relations[-1].evidence["field"] = "different"
    with pytest.raises(ValueError):
        get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku="A"))


@pytest.mark.parametrize("field,title,value,status", [
    ("制冰方式", "便携制冰装置", "无", "已确认"), ("颜色", "浅白面板", "深灰", "已确认"),
    ("总耗电量", "智能节能", 1, "待核"), ("待核字段x", "智能节能", 99, "待核"),
    ("耗电量", "智能节能", None, "已确认"), ("耗电量", "智能节能", "-", "已确认")])
def test_qualified_configuration_retains_raw(snap, field, title, value, status):
    s = snap.knowledge
    p = next(d for d in s.profiles["A"].definitions.values() if d.kind == "sku_parsed_selling_point")
    p.attributes["name"] = title
    s.parameters["test_field"] = dict(label=field, status=status, boundary="单位待核")
    items = snap.catalog.materials["A"]
    snap.catalog.materials["A"] = (*items[:-1], items[-1].model_copy(update={"value": value}))
    result = get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku="A"))
    point = result.definition.points["S1"]
    spec = point.specifications[0]
    assert point.evidence_scope == "check_parameters"
    assert spec.material.value == value and spec.caution in result.gaps and result.status == "partial"
    assert "待核字段x" not in result.text() and "None" not in result.text()
    assert "耗电量为-" not in result.text()


def test_text_includes_technology_and_only_verified_units(snap):
    index = snap.knowledge
    index.parameters["test_field"].update(unit="W")
    point = next(d for d in index.profiles["A"].definitions.values() if d.kind == "sku_parsed_selling_point")
    point.attributes.update(name="智能待机模式", statement="节能")
    report = get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku="A"))
    assert "智能待机模式" in report.text() and "待机功耗为0W" in report.text()
    index.parameters["test_field"] = dict(label="是否玻璃面板", status="已确认")
    items = snap.catalog.materials["A"]
    snap.catalog.materials["A"] = (*items[:-1], items[-1].model_copy(update={"value": "否"}))
    assert "非玻璃面板" in get_sku_profile({"REFRIGERATOR": snap}, ProfileRequest(sku="A")).text()


def test_collection_separates_scopes_and_partial_originals():
    snaps = samples()
    async def run():
        async with client(collection_application(snaps, "fixture")) as session:
            row = await session.call_tool(PROFILE.name, {"sku": "X", "category_code": "REFRIGERATOR"})
            assert row.structuredContent["status"] == "partial"
            assert row.structuredContent["definition"]["originals"]
            assert (await session.call_tool(PROFILE.name, {"sku": "X", "category_code": "RANGE_HOOD"})).isError
    asyncio.run(run())
    snaps["TV"] = replace(snaps["REFRIGERATOR"], version="other")
    with pytest.raises(RoutingError, match="不唯一"):
        get_sku_profile(snaps, ProfileRequest(sku="X"))
