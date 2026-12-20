import asyncio

import pytest
from jsonschema import validate

from catforge_gtm import brand_audience, brand_report
from catforge_gtm.cli import BRAND, application, collection_application
from catforge_gtm.demand import read_consumer_demands
from catforge_gtm.semantic import Definition, Relation
from test_categories import samples
from test_demand import snap  # noqa: F401
from test_knowledge import bundle  # noqa: F401
from test_transport import client


def _brand(snap, sku, name):
    item = snap.catalog.products[sku]
    snap.catalog.products[sku] = item.model_copy(update={"brand": name})


def test_same_question_source_and_shared_tasks(snap):
    _brand(snap, "A", "样例")
    _brand(snap, "B", "样例")
    _brand(snap, "X", None)
    profile = snap.knowledge.profiles["A"]
    profile.definitions["task"] = Definition(domain="battlefield", kind="common_task",
                                             code="task", node="task", title="控制用电", attributes={})
    profile.relations.extend(Relation(source=source, target="task", name="归入通用任务",
                                      domain="battlefield", evidence={})
                             for source in ("T1", "T2"))
    result = brand_audience.read_brand_audience(snap, " 样例 ", version=snap.version)
    assert set(result.members) == {"A", "B"}
    assert result.no_question_skus == result.no_common_audience_skus == ("B",)
    assert result.unknown_brand_count == 1
    assert result.shared_tasks == {"task": ("A10", "A11")}
    assert result.shared_concerns == {"CR1": ("A10", "A11")}
    focus = brand_report._focus(result)
    assert focus.overlap_skus == ("A",)
    for row in focus.groups:
        assert row.shared_task.target.name == "控制用电" and row.shared_concern.target.name == "耗电量"
        assert row.distinct_task is row.distinct_concern is None
        assert row.task in ("降低能耗", "控制开销")
    for group in result.audiences:
        assert group.skus == group.tasks[0].skus == ("A",)
        case, = group.cases
        assert case.audience.source_ids == ("a1",) and len(case.tasks) == 2
    assert "共同关注点包括耗电量" in result.text()
    assert result.buyer_profile_status == "unavailable"
    assert brand_audience.BrandAudience.model_validate_json(result.model_dump_json()) == result


def test_brand_and_role_are_independent_and_local_audience_is_preserved(snap):
    _brand(snap, "A", "example")
    _brand(snap, "X", "Example")
    a = snap.knowledge.profiles["A"]
    standard = next(edge.target for edge in a.relations if edge.name == "采用本款选择标准")
    a.definitions[standard].attributes["native"]["本款客群"] = {"A3": "本款未归类人群"}
    result = brand_audience.read_brand_audience(snap, "EXAMPLE")
    assert {sku: row.role for sku, row in result.members.items()} == {"A": "own", "X": "competitor"}
    assert result.no_common_audience_skus == ("X",)
    local, = result.local_audiences
    assert (local.sku, local.criterion_node, local.local) == ("A", standard, "A3")
    assert not result.shared_concerns and all(not group.cases[0].criteria for group in result.audiences)
    assert all(not g.distinct_concern for g in brand_report._focus(result).groups)
    with pytest.raises(ValueError, match="授权目录"):
        brand_audience.read_brand_audience(snap, "exam")
    with pytest.raises(ValueError, match="版本"):
        brand_audience.read_brand_audience(snap, "example", version="stale")
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
    with pytest.raises(PermissionError):
        brand_audience.read_brand_audience(snap, "example")


def test_reader_batches_and_cli_pins_category(snap, monkeypatch, capsys):
    _brand(snap, "A", "样例")
    _brand(snap, "B", "样例")
    calls = []

    def read(snapshot, selectors, *, version):
        calls.append([s.value for s in selectors])
        return read_consumer_demands(snapshot, selectors, version=version)

    monkeypatch.setattr(brand_audience, "MAX_OWN", 1)
    monkeypatch.setattr(brand_audience, "read_consumer_demands", read)
    monkeypatch.setattr(brand_audience, "load_release", lambda _: snap)
    args = ["brand_audience", "--release", "release.json", "--brand", "样例", "--category"]
    monkeypatch.setattr("sys.argv", [*args, "REFRIGERATOR"])
    brand_audience.main()
    assert calls == [["A"], ["B"]]
    assert len(brand_audience.BrandAudience.model_validate_json(capsys.readouterr().out).members) == 2
    monkeypatch.setattr("sys.argv", [*args, "TV"])
    with pytest.raises(SystemExit):
        brand_audience.main()
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
    monkeypatch.setattr("sys.argv", [*args, "REFRIGERATOR"])
    with pytest.raises(SystemExit):
        brand_audience.main()


def test_breadth_counts_missing_models_and_checks_loss_of_one_supporter(snap):
    _brand(snap, "A", "样例")
    profile = brand_audience.read_brand_audience(snap, "样例")
    group = profile.audiences[0]
    example = group.cases[0]
    members = {sku: profile.members["A"] for sku in "ABCDE"}
    for size, level in ((1, "single"), (2, "repeated"), (3, "repeated"), (4, "broad")):
        skus = tuple(members)[:size]
        cases = tuple(example.model_copy(update={"sku": s}) for s in skus)
        current = group.model_copy(update={"skus": skus, "cases": cases})
        full = profile.model_copy(update={"members": members, "audiences": (current,), "shared_concerns": {},
                                          "no_common_audience_skus": tuple(members)[size:]})
        row, = brand_report._focus(full).groups
        assert row.coverage == size and row.breadth == level
        assert row.distinct_concern.target.code == "CR1" and not row.shared_concern
        assert ("主打候选" in brand_report._describe(row)) == (level == "broad")


def test_representative_follows_most_supported_task_without_mixing_questions(snap):
    _brand(snap, "A", "样例")
    group = brand_audience.read_brand_audience(snap, "样例").audiences[0]
    case = group.cases[0]
    first, second = case.tasks
    tag = group.audience
    tagged = second.model_copy(update={"tags": (tag,)})
    earlier = case.model_copy(update={"question_node": "Q1", "tasks": (first,)})
    later = case.model_copy(update={"question_node": "Q2", "tasks": (tagged,), "factor": "费用"})
    target = brand_audience.TargetCoverage(target=tag, skus=("A",))
    example, task = brand_report._example(group.model_copy(update={"cases": (earlier, later), "tasks": (target,)}))
    assert example.question_node == "Q2" and example.factor == "费用" and task.name == second.name
    absent = earlier.model_copy(update={"tasks": ()})
    assert brand_report._example(group.model_copy(update={"cases": (absent,)})) == (absent, None)


def test_brand_without_mapped_questions_keeps_unknowns(snap):
    _brand(snap, "B", "样例")
    _brand(snap, "X", None)
    result = brand_report.get_brand_profile({"REFRIGERATOR": snap}, brand_report.BrandRequest(
        category_code="REFRIGERATOR", brand="样例"))
    assert not result.audience_focus.groups and not result.audience_focus.overlap_skus
    assert "暂无依据" in result.summary and any("品牌待核" in gap for gap in result.gaps)
    assert len(result.report.findings) == 1 and result.brand_audience.no_question_skus == ("B",)


def test_brand_mcp_reassembles_report_and_checks_scope(snap):
    _brand(snap, "A", "样例")
    _brand(snap, "B", "样例")
    expected = brand_audience.read_brand_audience(snap, "样例").model_dump(mode="json")
    args = {"brand": "样例", "category_code": "REFRIGERATOR", "limit": 1}

    async def run():
        async with client(application(snap, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == BRAND.name)
            assert "brand_audience" in tool.outputSchema["required"]
            first = await session.call_tool(tool.name, args)
            p1 = first.structuredContent["brand_audience"]
            assert not first.isError and p1["offset"] == 0 and p1["next_offset"] == 1 and p1["total_skus"] == 2
            validate(first.structuredContent, tool.outputSchema)
            second = await session.call_tool(tool.name, dict(args, version=p1["version"], offset=1))
            p2 = second.structuredContent["brand_audience"]
            assert p2["offset"] == 1 and p2["next_offset"] is None and p2["total_skus"] == 2
            assert p2["no_question_skus"] == ["B"] and p1["audiences"][0]["skus"] == p2["audiences"][0]["skus"]
            assert not p2["audiences"][0]["cases"] and "实际购买者构成待独立调查" in second.content[0].text
            focus = first.structuredContent["audience_focus"]
            assert focus == second.structuredContent["audience_focus"]
            assert focus["overlap_skus"] == ["A"]
            for i, row in enumerate(focus["groups"]):
                case = p1["audiences"][i]["cases"][0]
                assert row["sku"] == "A" and row["model"] == p1["members"]["A"]["product"]["model"]
                assert row["question_node"] == case["question_node"] and row["factor"] == case["factor"]
                assert row["breadth"] == "single" and row["task"] in [t["name"] for t in case["tasks"]]
                assert "单款线索" in second.structuredContent["report"]["findings"][i + 1]["detail"]
            members = {**p1["members"], **p2["members"]}
            assert members == expected["members"]
            for grp1, grp2, final in zip(p1["audiences"], p2["audiences"], expected["audiences"], strict=True):
                assert grp1["cases"] + grp2["cases"] == final["cases"]
            f = first.structuredContent["follow_ups"][0]
            follow = dict(analysis_id=first.structuredContent["analysis_id"], question=f["question"])
            reply = await session.call_tool(tool.name, dict(args, version=p1["version"], follow_up=follow))
            assert reply.structuredContent["reply"] == f
            for changes in ({"version": "old"}, {"brand": "未授权"}, {"offset": 1},
                            {"offset": 2, "version": p1["version"]}, {"category_code": "TV"}):
                rejected = await session.call_tool(tool.name, {**args, **changes})
                assert rejected.isError and not rejected.structuredContent

        snaps = samples()
        snaps["REFRIGERATOR"] = snap
        async with client(collection_application(snaps, "fixture")) as session:
            result = await session.call_tool(BRAND.name, args)
            assert result.structuredContent["brand_audience"] == p1
            rejected = await session.call_tool(BRAND.name, dict(args, category_code="RANGE_HOOD"))
            assert rejected.isError and not rejected.structuredContent

    asyncio.run(run())
