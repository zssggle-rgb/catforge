"""Synthetic CI-04 questions and MR-04 weekly facts, never a live graph or model."""

import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.consumer_insights import PathFilter, analyze_demand
from catforge_gtm.consumer_map import project_consumer_map, read_consumer_map
from catforge_gtm.consumer_map_report import (ConsumerMapRequest, collect_consumer_members,
                                              get_consumer_map)
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.semantic import Definition, Relation
from test_knowledge import bundle  # noqa: F401
from test_market import snap  # noqa: F401
from test_market_size import sized  # noqa: F401
from test_transport import client


def _link(s, sku, tasks, *, scene=True, person="local"):
    p = s.knowledge.profiles[sku]
    q = p.questions[0]

    def node(kind, key, title, **attrs):
        p.definitions[key] = Definition(domain="battlefield", kind=kind, code=key, node=key,
                                        title=title, attributes=attrs)

    def link(src, dst, name, **ev):
        p.relations.append(Relation(domain="battlefield", source=src, target=dst, name=name, evidence=ev))

    node("common_audience", "AU", "小家庭")
    link(s.catalog.products[sku].node, "AU", "面向目标客群", audience_id="local", code="AU", audience="两口之家")
    link(q.node, "AU", "同题目标客群", local="local", question="Q1")
    if scene:
        node("sku_parsed_scene", "U1", "夏季", 本款场景="夏季")
        node("common_scene", "S", "炎热天气")
        link(q.node, "U1", "使用场景", question="Q1", local="U1")
        link("U1", "S", "归入通用场景")
    node("sku_parsed_task", "T1", "开销", 本款任务="控制开销")
    link(q.node, "T1", "用户任务", question="Q1", local="T1")
    for key, name in tasks:
        node("common_task", key, name)
        link("T1", key, "归入通用任务")
    node("sku_product_group", "V1", "节能", 顾客利益="省电")
    link(q.node, "V1", "本题回应产品分组", question="Q1", criterion="C1", position=1, group="V1")
    node("common_criterion", "CR1", "耗电量")
    standard = next(r.target for r in p.relations if r.name == "采用本款选择标准")
    p.definitions[standard].attributes["native"] = {"本款客群": {person: "两口之家"}}
    link(standard, "CR1", "归入通用关注点")


@pytest.fixture
def paired(sized):
    _link(sized, "A", [("a", "控制用电"), ("b", "节能")])
    _link(sized, "X", [("b", "节能"), ("c", "减少开销")], scene=False)
    return sized


def read(s, **kw):
    return get_consumer_map({"REFRIGERATOR": s}, ConsumerMapRequest(category_code="REFRIGERATOR", **kw))


def test_joint_reach_ties_and_direction(paired):
    data = read(paired)
    x = data.insights
    assert (x.questions, x.grouped_questions, x.complete_questions, x.complete_skus) == (2, 2, 1, 1)
    assert x.largest_pairs == (("task:a", "task:b"), ("task:b", "task:c"))
    by_field = {(d.dimension, d.name): d for d in x.dimensions}
    assert {d.dimension for d in x.dimensions} == {"audience", "scene", "task", "concern", "value"}
    assert by_field["value", "省电"].code is None
    assert by_field["concern", "耗电量"].questions == 2
    assert x.dimension_markets[by_field["scene", "炎热天气"].market_index].skus == ("A",)
    assert x.dimension_markets[by_field["audience", "小家庭"].market_index].channels[-1].current.units == 7
    volume, amount = x.market_examples[-2:]
    assert [(r.key, r.rank, r.additional_skus) for r in volume.order] == [
        ("task:b", 1, ("A", "X")), ("task:c", 2, ()), ("task:a", 3, ())]
    assert [(r.rank, r.additional_skus) for r in amount.order] == [(1, ("A",)), (1, ("A", "X"))]
    tied, = amount.tied_totals
    assert tied.rank == 1 and tied.additional_skus == ("A", "X")
    assert tied.current.units == 7 and tied.current.revenue == 300 and tied.current.revenue_cells == 1
    assert not volume.tied_totals
    assert amount.unranked == ("task:c",)
    assert "量额首位不同" in data.summary and "同题" in data.report.findings[1].detail
    pair = x.comparison
    assert pair.union.channels[-1].current.units == 7 and pair.shared.channels[-1].current.units == 3
    for increment, market in ((volume.order[0], pair.union), (amount.order[0], pair.shared), (tied, pair.union)):
        channel = market.channels[-1]
        assert increment.current == channel.current and increment.evidence_sha256 == channel.evidence_sha256
        assert increment.evidence_examples == channel.evidence_examples
    assert pair.right_only.skus == ("X",) and pair.right_only.channels[-1].current.revenue is None
    assert pair.right_only.channels[0].current.revenue == 140 and pair.same_question_skus == ("A",)
    assert pair.left_only.skus == () and pair.left_only.channels[-1].current.units is None
    reverse = read(paired, group_name="节能", compare_group="用电").insights.comparison
    assert reverse.left_only == pair.right_only and reverse.union == pair.union
    disjoint = read(paired, group="task:a", compare_group="task:c").insights.comparison
    assert not disjoint.shared.skus and disjoint.union == pair.union
    assert read(paired, group_name="控制用电", compare_group="用电").insights.clarification


def test_same_question_path_scope_and_fallback(sized):
    _link(sized, "A", [("a", "用电")], person="other")
    _link(sized, "X", [])
    data = read(sized)
    fallback, task = data.insights.path_coverage
    assert fallback.key == "concern:CR1" and fallback.complete == 0
    assert fallback.example.task is None and fallback.example.concern.code == "CR1"
    assert task.with_task == 1 and task.complete == 0
    assert task.example.criterion is None and task.example.value is None
    filters = PathFilter(scene="炎热天气", audience="小家庭", concern="耗电量", value="省电")
    miss = read(sized, group_name="用电", path_filter=filters)
    assert miss.insights.clarification and not miss.report.findings
    fallback = read(sized, group="concern:CR1", path_filter=filters)
    assert fallback.insights.path_coverage[0].filtered_market.skus == ("X",)
    assert "关注点回退" in fallback.summary and "任务待补" in fallback.report.findings[1].detail


def test_dimension_ranking_includes_ungrouped_needs_and_deduplicates_labels(paired):
    for axis, code, title, units in (("scene", "S", "炎热天气", 3), ("audience", "AU", "小家庭", 7),
                                     ("concern", "CR1", "耗电量", 7)):
        data = read(paired, rank_dimension=axis, limit=1)
        ranking = data.insights.market_examples[-2]
        assert [r.key for r in ranking.order] == [code]
        assert ranking.order[0].current.units == units
        assert data.insights.dimension_focus.code == code and data.insights.comparison is None
        assert title in data.summary and "控制用电" not in data.summary
        assert data.insights == read(paired, rank_dimension=axis, limit=20).insights
    with pytest.raises(ValueError):
        read(paired, rank_dimension="scene", group_name="节能")
    with pytest.raises(ValueError):
        read(paired, rank_dimension="concern", path_filter={"audience": "小家庭"})
    profile = paired.knowledge.profiles["A"]
    profile.relations[:] = [r for r in profile.relations if r.name not in ("归入通用任务", "归入通用关注点")]
    data = read(paired, rank_dimension="scene")
    assert "A" in data.consumer_map.ungrouped and data.insights.dimension_focus.sku == "A"
    assert data.insights.market_examples[-2].order[0].current.units == 3


def test_two_scene_labels_on_one_need_share_the_same_sales(sized):
    _link(sized, "A", [("a", "控制用电")])
    _link(sized, "X", [("b", "节能")])
    p = sized.knowledge.profiles["X"]
    p.definitions["S2"] = p.definitions["S"].model_copy(update={"code": "S2", "node": "S2", "title": "夏季聚餐"})
    p.relations.append(Relation(domain="battlefield", source="U1", target="S2", name="归入通用场景", evidence={}))
    overview = read(sized)
    assert overview.insights.comparison is None
    data = read(sized, rank_dimension="scene")
    ranking = data.insights.market_examples[-2]
    assert [(x.key, x.additional_skus) for x in ranking.order] == [("S", ("A", "X")), ("S2", ())]
    pair = data.insights.comparison
    assert pair.shared.skus == pair.same_question_skus == ("X",)
    assert pair.union.channels[-1].current.units == 7 and pair.shared.channels[-1].current.units == 4
    assert pair.left_only.skus == ("A",) and not pair.right_only.skus


def test_partial_scene_and_same_standard_required(paired):
    data = read(paired, group_name="节能", path_filter={"scene": "炎热天气"})
    trace, = data.insights.path_coverage
    assert trace.complete == 1 and trace.questions == 2 and trace.with_scene == 1
    assert trace.filtered_market.skus == ("A",) and trace.filtered_market.channels[-1].current.units == 3
    filtered = read(paired, path_filter={"scene": "炎热天气"})
    assert filtered.insights.filtered_union == trace.filtered_market
    assert "同题匹配1款" in filtered.summary
    assert data.consumer_map.groups[0].channels[-1].current.units == 7
    assert trace.example.criterion.responses[trace.example.response_index].quotes
    study = read_market_study(paired)
    base = project_consumer_map(paired, study)
    profile = base.members["A"]
    need, = profile.needs
    c, = need.criteria
    # A value on a second standard must not fill the first one's missing value.
    other = c.model_copy(update={"node": "other", "responses": tuple(
        r.model_copy(update={"common": ()}) for r in c.responses)})
    split = need.model_copy(update={"criteria": (c.model_copy(update={"groups": ()}), other)})
    data = base.model_copy(update={"members": {**base.members, "A": profile.model_copy(update={"needs": (split,)})}})
    x = analyze_demand(data, study, data.groups)
    assert x.complete_questions == 0 and x.path_coverage[0].example.value is None
    # Same model, different question: a scene cannot migrate between questions.
    no_scene = need.model_copy(update={"scenes": ()})
    extra = need.model_copy(update={"node": "unrelated", "tasks": (), "criteria": ()})
    data = base.model_copy(update={"members": {**base.members,
                                              "A": profile.model_copy(update={"needs": (no_scene, extra)})}})
    assert analyze_demand(data, study, data.groups).complete_questions == 0


def test_zero_missing_weekly_edition_and_duplicates(paired):
    zero = read(paired, week="26W02", group="task:c")
    trace = zero.consumer_map.groups[0]
    assert trace.channels[0].current.units == 0 and trace.channels[0].volume_share_pct is None
    assert trace.channels[-1].current.units == 0 and trace.channels[-1].volume_share_pct == 0
    assert not zero.insights.market_examples[0].order and zero.insights.market_examples[-1].order
    assert "分母为零或未知" in zero.summary
    two = read(paired, weeks=2).insights.comparison.union.channels[-1].current
    assert (two.expected_cells, two.observed_cells, two.units, two.revenue_cells) == (4, 4, 9, 3)
    one = read(paired).insights.path_coverage[0].complete_market.channels[-1]
    assert one.revenue_share_pct == Decimal(30000) / Decimal("399.999")
    study = read_market_study(paired)
    result = project_consumer_map(paired, study)
    bad_edition = replace(paired, weekly_edition=paired.weekly_edition.model_copy(update={"version": "9" * 64}))
    with pytest.raises(ValueError, match="周版"):
        project_consumer_map(bad_edition, study)
    with pytest.raises(ValueError, match="周版"):
        analyze_demand(result, read_market_study(paired, SizingFilter(weeks=2)), result.groups)
    paired.catalog.retail["A"] += (paired.catalog.retail["A"][0],)
    with pytest.raises(ValueError, match="重复"):
        read(paired)


def test_complete_paging_only_and_group_selection(paired):
    first = read(paired, limit=1)
    last = read(paired, offset=1, limit=20, version=paired.version)
    full = read_consumer_map(paired)
    actual = collect_consumer_members([first, last])
    assert actual.model_dump() == full.model_dump()
    assert first.insights == last.insights == read(paired, limit=20).insights
    for pages in ([first], [last], [first, first], [first, last, last],
                  [first, read(paired, offset=1, version=paired.version, week="26W02")]):
        with pytest.raises(ValueError):
            collect_consumer_members(pages)
    bad = first.model_copy(deep=True)
    bad.consumer_map.members.clear()
    with pytest.raises(ValueError, match="缺页"):
        collect_consumer_members([bad, last])
    assert read(paired, group_name="用电").consumer_map.selected_group == "task:a"
    assert read(paired, group_name="不存在").insights.clarification
    assert read(paired, group_name="节能", path_filter={"scene": "厨房"}).insights.clarification
    for kw in ({"channel": "电商"}, {"compare_group": "a"}, {"group": "task:a", "group_name": "a"},
               {"path_filter": {}}, {"view": "layout", "channel": "电商", "metric": "units"}):
        with pytest.raises(ValueError):
            read(paired, **kw)


def test_duplicate_labels_and_no_classification(sized):
    empty = read(sized)
    assert empty.insights.grouped_questions == 0 and empty.insights.comparison is None
    _link(sized, "A", [("a", "用电"), ("b", "用电")])
    ambiguous = read(sized, group_name="用电")
    assert "任务 task:a" in ambiguous.summary and "任务 task:b" in ambiguous.summary
    assert not ambiguous.follow_ups and not ambiguous.consumer_map.members
    assert read(sized, group="task:b").consumer_map.selected_group == "task:b"


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_mcp_responses_and_in_memory_selection(paired):
    async def collect():
        rows = []
        async with client(cli.application(paired, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_consumer_map")
            for scope in ({}, {"group_name": "用电"}, {"group_name": "节能", "compare_group": "控制用电"},
                          {"limit": 1, "version": paired.version, "offset": 3},
                          {"week": "26W02", "metric": "units"}, {"weeks": 2, "metric": "revenue"},
                          {"rank_dimension": "scene"}, {"rank_dimension": "audience", "metric": "units"},
                          {"rank_dimension": "concern", "limit": 1},
                          {"path_filter": {"scene": "炎热天气", "audience": "小家庭"}},
                          {"path_filter": {"scene": "不存在"}}):
                args = dict(category_code="REFRIGERATOR", view="demand", weeks=1, limit=5) | scope
                response = await session.call_tool(tool.name, args)
                assert not response.isError
                data = response.structuredContent
                if not rows:
                    validate(data, tool.outputSchema)
                rows.append([args, data])
            args, data = rows[0]
            for item in data["follow_ups"]:
                follow = {"analysis_id": data["analysis_id"], "question": item["question"]}
                query = dict(args, version=data["version"], follow_up=follow)
                reply = await session.call_tool(tool.name, query)
                assert reply.structuredContent["reply"] == item
                assert (await session.call_tool(tool.name, dict(query, group_name="节能"))).isError
        return rows

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {dispatch} from './dispatch.mjs';
import {Clarify} from './task.mjs';
import study from './studies/CI-03.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const rows = JSON.parse(readFileSync(0,'utf8'));
for(const [args,data] of rows){
  if(data.insights.clarification){
    assert.throws(()=>study.verify(data,{args}),Clarify);
    continue;
  }
  assert.equal(study.verify(data,{args}),true);
  assert.ok(study.present(data,{args}).primary.length);
}
const [args,data] = rows[0];
const signal = new AbortController().signal;
const original = '哪些冰箱需求组合已形成规模，谁在满足它们？';
const read = (tool,q)=>{
  assert.equal(tool,'get_consumer_map');
  assert.deepEqual(q,args);
  return captureReceipt(tool,q,structuredClone(data));
};
const pick = (skill,payload)=>{
  assert.equal(skill,'catforge-consumer-demand');assert.equal(payload.study,'CI-03');return 'PICK 1 1 2';
};
const result=await dispatch(original,signal,{read,pick});
const evidence=followEvidence(result);
assert.deepEqual(evidence.order,[2,1,3]);
const card=managerCard(result);
const visible=JSON.stringify(card.body.elements.filter(e=>e.tag!=='collapsible_panel'));
for(const s of ['量额首位不同','同题','并集','购买原因'])assert.ok(visible.includes(s),s);
assert.ok(Buffer.byteLength(JSON.stringify(card))<28000);
for(const [i,n] of evidence.order.entries()){
  const {question,answer}=data.follow_ups[n-1];
  const resolved=await resolveFollow(evidence,{number:i+1,question},signal,()=>assert.fail());
  assert.deepEqual(resolved,{question,answer});
}
for(const change of [
  d=>d.consumer_map.groups[0].links=[],
  d=>d.consumer_map.windows.current=['26W02'],
  d=>d.consumer_map.members.A.version='other',
  d=>d.consumer_map.weekly_edition.version='old',
  d=>d.consumer_map.category_channels[0].current.units=null,
  d=>d.consumer_map.groups[0].channels[0].current.units='0',
  d=>d.insights.path_coverage[0].example.audience.local='different',
  d=>d.insights.path_coverage[0].example.node='other',
  d=>d.insights.comparison.union.skus.pop(),
  d=>d.insights.market_examples[3].order[1].additional_skus=[],
  d=>d.insights.market_examples[3].tied_totals[0].evidence_sha256='0'.repeat(64),
  d=>d.report.findings[1].evidence_refs=d.report.findings[2].evidence_refs,
  d=>d.provenance.evidence[1].field_path=d.provenance.evidence[2].field_path,
  d=>d.follow_ups[1].answer='other',
  d=>d.follow_ups[1].evidence_refs=d.follow_ups[2].evidence_refs,
]){
  const changed=structuredClone(data); change(changed);
  assert.throws(()=>study.verify(changed,{args}),String(change));
}
for(const override of [{group_name:'节能'},{category_code:'TV'},{metric:'units'},{rank_dimension:'scene'},{weeks:2},{offset:5},
  {week:'26W02'},{path_filter:{scene:'other'}},{version:'old'}]){
  assert.throws(()=>study.present(data,{args:{...args,...override}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(collect())), text=True)
