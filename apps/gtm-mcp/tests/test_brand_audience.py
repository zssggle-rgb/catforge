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
    focus = brand_audience.compare_audience_coverage(result)
    assert focus.tag_buckets == {"2": ("A",)}
    assert focus.pair.tasks.shared == "task" and focus.pair.concerns.shared == "CR1"
    assert focus.pair.tasks.left_only is focus.pair.tasks.right_only is None
    assert focus.pair.overlap_skus == focus.pair.same_question_skus == ("A",)
    for row in focus.groups:
        assert row.rank == 1 and row.example.original.evidence_id == "a1"
        assert row.example.task_node in ("T1", "T2") and row.example.task_tag == "task"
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
    assert brand_audience.compare_audience_coverage(result).pair.concerns.shared is None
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
        current = brand_audience._group_audience(group.audience, cases)
        full = profile.model_copy(update={"members": members, "audiences": (current,), "shared_concerns": {},
                                          "no_common_audience_skus": tuple(members)[size:]})
        comparison = brand_audience.compare_audience_coverage(full)
        row, = comparison.groups
        assert row.coverage == size and row.breadth == level
        assert comparison.classified == size and comparison.unclassified == 5 - size
        assert comparison.lead_at_risk == (size <= 2)
        assert ("主打候选" in brand_report._describe(row, current)) == (level == "broad")
        if size == 3:
            assert (row.remaining_support, row.remaining_total) == (2, 4)
            smaller = full.model_copy(update={"members": dict(list(members.items())[:4]),
                                              "no_common_audience_skus": ("D",)})
            retained, = brand_audience.compare_audience_coverage(smaller).groups
            assert retained.breadth == "broad" and retained.remaining_total == 3
        with pytest.raises(ValueError, match="覆盖名单"):
            brand_audience.compare_audience_coverage(full.model_copy(update={"no_common_audience_skus": ("A",)}))


@pytest.mark.parametrize("total,covered,second,level", [
    (32, 7, 5, "repeated"), (94, 50, 4, "broad"), (1, 1, 0, "single"),
])
def test_unknowns_and_overlap_change_the_message(snap, total, covered, second, level):
    # Synthetic counts exercise the boundary without using any private graph records.
    _brand(snap, "A", "样例")
    profile = brand_audience.read_brand_audience(snap, "样例")
    skus = [f"S{i:02}" for i in range(total)]
    sample = profile.members["A"]
    members = {s: sample.model_copy(update={"product": sample.product.model_copy(update={"sku": s, "model": s})})
               for s in skus}
    groups = []
    for group, n in zip(profile.audiences, (covered, second), strict=True):
        if n:
            cases = [group.cases[0].model_copy(update={"sku": s}) for s in reversed(skus[:n])]
            groups.append(brand_audience._group_audience(group.audience, cases))
    study = profile.model_copy(update={"audiences": tuple(reversed(groups)), "members": members,
                                       "no_common_audience_skus": tuple(skus[covered:])})
    table = brand_audience.compare_audience_coverage(study)
    first = table.groups[0]
    assert first.breadth == level and first.coverage == covered
    assert len(first.exclusive_skus) == covered - second
    assert table.challenger_ceiling == second + total - covered
    assert table.lead_at_risk is (total == 32)
    headline = brand_report._summary(study, table, "冰箱")
    assert f"{covered}/{covered}" in headline and f"{covered}/{total}" in headline
    if total == 32:
        assert "未过半" in headline and "30 款" in brand_report._risk(table)
    elif total == 94:
        assert "主打候选" in headline and "仍少于" in brand_report._risk(table)
    else:
        assert "单款线索" in headline and "暂未看到" in brand_report._overlap(table)


def test_representative_follows_most_supported_task_without_mixing_questions(snap):
    _brand(snap, "A", "样例")
    profile = brand_audience.read_brand_audience(snap, "样例")
    group = profile.audiences[0]
    case = group.cases[0]
    first, second = case.tasks
    tag = group.audience
    tagged = second.model_copy(update={"tags": (tag,)})
    earlier = case.model_copy(update={"question_node": "Q1", "tasks": (first,)})
    later = case.model_copy(update={"question_node": "Q2", "tasks": (tagged,), "factor": "费用"})
    target = brand_audience.TargetCoverage(target=tag, skus=("A",))
    source = group.model_copy(update={"cases": (earlier, later), "tasks": (target,)})
    example = brand_audience._representative(profile, source)
    assert example.case.question_node == "Q2" and example.case.factor == "费用" and example.task_node == second.node
    no_quote = later.model_copy(update={"audience": later.audience.model_copy(update={"source_ids": ()})})
    preferred = brand_audience._representative(profile, source.model_copy(update={"cases": (no_quote, earlier)}))
    assert preferred.case == earlier and preferred.original.value == "重视节能的家庭"
    unlinked = brand_audience._representative(profile, source.model_copy(update={"cases": (no_quote,)}))
    assert unlinked.original is None
    absent = earlier.model_copy(update={"tasks": ()})
    assert brand_audience._representative(profile, group.model_copy(update={"cases": (absent,)})).task_node is None


def test_pair_is_not_global_intersection_and_ambiguous_names_fail_closed(snap):
    _brand(snap, "A", "样例")
    profile = brand_audience.read_brand_audience(snap, "样例")
    case = profile.audiences[0].cases[0]
    first, second = case.tasks
    a, b = case.audience.tags
    c = a.model_copy(update={"code": "A12", "node": "new"})
    tagged = first.model_copy(update={"tags": (a,)})
    other = second.model_copy(update={"tags": (b,)})

    def group(tag, task):
        local = case.audience.model_copy(update={"tags": (tag,)})
        item = case.model_copy(update={"audience": local, "tasks": (task,), "question_node": tag.code})
        return brand_audience._group_audience(tag, (item, item))

    groups = (group(a, tagged), group(b, other), group(c, tagged))
    study = profile.model_copy(update={"audiences": groups, "shared_tasks": {a.code: (a.code, c.code)}})
    comparison = brand_audience.compare_audience_coverage(study)
    assert comparison.tag_buckets == {"3": ("A",)} and comparison.pair.same_question_skus == ()
    assert comparison.pair.tasks.shared is None and comparison.pair.tasks.left_only == a.code
    assert comparison.pair.tasks.right_only == b.code and comparison.pair.concerns.shared == "CR1"
    assert "日常节能（A10）" in brand_report._pair_detail(study, comparison)
    assert "共同任务" not in brand_report._pair_detail(study, comparison)
    selected = brand_audience.compare_audience_coverage(study, (a.code, c.code))
    assert selected.pair.tasks.shared == a.code and selected.focus == (a.code, c.code)
    with pytest.raises(ValueError, match="唯一"):
        brand_audience.compare_audience_coverage(study, (a.name,))
    criterion = case.criteria[0].model_copy(update={"local_audiences": {"other": "其他人群"}})
    corrupt = case.model_copy(update={"criteria": (criterion,)})
    with pytest.raises(ValueError, match="本题人群"):
        brand_audience.compare_audience_coverage(profile.model_copy(
            update={"audiences": (brand_audience._group_audience(a, (corrupt,)),)}))


def test_brand_without_mapped_questions_keeps_unknowns(snap):
    _brand(snap, "B", "样例")
    _brand(snap, "X", None)
    result = brand_report.get_brand_profile({"REFRIGERATOR": snap}, brand_report.BrandRequest(
        category_code="REFRIGERATOR", brand="样例"))
    assert not result.coverage_comparison.groups and not result.coverage_comparison.tag_buckets
    assert result.coverage_comparison.lead_at_risk is None
    assert "无法判断重叠" in result.follow_ups[0].answer
    assert result.brand_audience.members["B"].product.model in result.follow_ups[1].answer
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
            focus = first.structuredContent["coverage_comparison"]
            assert focus == second.structuredContent["coverage_comparison"]
            assert focus["tag_buckets"] == {"2": ["A"]}
            assert "1/1" in first.structuredContent["summary"] and "1/2" in first.structuredContent["summary"]
            findings = second.structuredContent["report"]["findings"]
            assert findings[2]["label"] == "两组需求" and "同一问题共标" in findings[2]["detail"]
            overlap = second.structuredContent["follow_ups"][0]
            assert "两组重合 1 款" in overlap["answer"] and len(overlap["evidence_refs"]) == 2
            for i, row in enumerate(focus["groups"]):
                case = p1["audiences"][i]["cases"][0]
                example = row["example"]
                assert example["case"] == case and example["model"] == p1["members"]["A"]["product"]["model"]
                assert example["original"]["evidence_id"] in case["audience"]["source_ids"]
                assert row["breadth"] == "single" and example["task_node"] in [t["node"] for t in case["tasks"]]
                assert "单款线索" in findings[1 + 2 * i]["detail"]
            members = {**p1["members"], **p2["members"]}
            assert members == expected["members"]
            for grp1, grp2, final in zip(p1["audiences"], p2["audiences"], expected["audiences"], strict=True):
                assert grp1["cases"] + grp2["cases"] == final["cases"]
            for f in first.structuredContent["follow_ups"]:
                follow = dict(analysis_id=first.structuredContent["analysis_id"], question=f["question"])
                reply = await session.call_tool(tool.name, dict(args, version=p1["version"], follow_up=follow))
                assert reply.structuredContent["reply"] == f
            specific = dict(args, audience_names=["关注费用", "A10"])
            chosen = await session.call_tool(tool.name, specific)
            assert chosen.structuredContent["coverage_comparison"]["focus"] == ["A11", "A10"]
            assert chosen.structuredContent["report"]["findings"][1]["label"] == "关注费用"
            assert chosen.structuredContent["analysis_id"] != first.structuredContent["analysis_id"]
            for changes in ({"version": "old"}, {"brand": "未授权"}, {"brand": "未授权", "version": "old"}, {"offset": 1},
                            {"audience_names": ["A10", "日常节能"]}, {"audience_names": ["无记录"]},
                            {**specific, "version": p1["version"], "follow_up": follow},
                            {"offset": 2, "version": p1["version"]}, {"category_code": "TV"}):
                rejected = await session.call_tool(tool.name, {**args, **changes})
                assert rejected.isError and not rejected.structuredContent
                message = rejected.content[0].text
                assert ("核对品牌登记名称" in message) == (changes == {"brand": "未授权"})
                assert "未授权" not in message

        snaps = samples()
        snaps["REFRIGERATOR"] = snap
        async with client(collection_application(snaps, "fixture")) as session:
            result = await session.call_tool(BRAND.name, args)
            assert result.structuredContent["brand_audience"] == p1
            rejected = await session.call_tool(BRAND.name, dict(args, category_code="RANGE_HOOD"))
            assert rejected.isError and not rejected.structuredContent

    asyncio.run(run())
