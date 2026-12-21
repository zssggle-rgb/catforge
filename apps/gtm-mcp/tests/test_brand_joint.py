"""Synthetic cross-study checks. The SDK client runs in memory, without a graph or a model."""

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
from catforge_gtm.brand_audience import compare_audience_coverage, read_brand_audience
from catforge_gtm.brand_joint import link_questions, verify_roster
from catforge_gtm.brand_report import BrandRequest, get_brand_profile
from catforge_gtm.brand_value import project_brand_product_value
from catforge_gtm.catalog import Material
from catforge_gtm.categories import RoutingError
from catforge_gtm.product_value import read_indexed_values
from catforge_gtm.semantic import Definition, Relation
from test_product_value import bundle, sized, snap, valued
from test_transport import client


ARGS = dict(brand="甲甲", category_code="REFRIGERATOR", profile_type="consumer_audience", weeks=1,
            joint=True, limit=5)


def report(snapshot, **kwargs):
    return get_brand_profile({"REFRIGERATOR": snapshot}, BrandRequest(**(ARGS | kwargs)))


@pytest.fixture
def paired(valued):
    for sku, name in (("A", "甲甲"), ("B", "甲甲"), ("X", "乙乙"), ("Y", "丙丙"), ("Z", "甲甲")):
        product = valued.catalog.products[sku]
        valued.catalog.products[sku] = product.model_copy(update={"brand": name})
    valued.catalog.materials["A"] += (Material(kind="audience_text", evidence_id="a1", source="sample",
                                             value="重视节能的家庭"),)
    p = valued.knowledge.profiles["A"]
    p.definitions["A10"] = Definition(domain="battlefield", kind="common_audience", code="A10",
                                      node="A10", title="日常节能", attributes={})
    p.relations.extend((
        Relation(domain="battlefield", source=valued.catalog.products["A"].node, target="A10",
                 name="面向目标客群", evidence=dict(audience_id="local", code="A10", source_ids=["a1"],
                                               audience="重视节能的家庭")),
        Relation(domain="battlefield", source=p.questions[0].node, target="A10", name="同题目标客群",
                 evidence=dict(local="local", question=p.questions[0].number))))
    before, now, *other = valued.catalog.retail["X"]
    valued.catalog.retail["X"] = (before, now.model_copy(update={"amount": Decimal("8000")}), *other)
    return replace(valued, market_bands=None)


def test_full_roster_first_then_page_same_question_and_denominators(paired):
    data = report(paired, offset=1, limit=1, version=paired.version)
    assert "A" not in data.brand_audience.members
    assert "未过半" in data.summary
    j = data.joint
    assert j.peer_status == "unspecified" and j.compare_brand is None
    assert [x.question for x in j.sources] == ["CI-01", "PR-01", "MR-01", "MR-02"]
    assert j.mapped == 2 and j.top_codes == ("VALUE1",)
    assert j.channels == report(paired).joint.channels
    other, main = j.channels
    assert other.category.brand.totals.revenue is None
    assert main.entry.row.position.market == "厨房"
    assert main.entry.row.position.denominator.revenue == Decimal("8399.999")
    assert main.entry.row.position.brand.revenue_share_pct < 5
    value, = main.scope.values
    assert value.related.skus == ("A", "B") and value.related.totals.revenue == Decimal("399.999")
    assert value.structure_pct == 100 and value.same_question.skus == ("A",)
    assert value.example.sku == "A" and value.example.audience_sources == ("a1",)
    assert value.same_question.totals.revenue == 300
    trial, = main.scope.trials
    assert trial.removed == "A" and trial.unstable and trial.remaining == 1
    assert trial.revenue == Decimal("99.999") and trial.structure_pct == 100 and trial.linked_revenue is None
    assert "对手是" in data.text() and "购买原因" in data.text()
    scoped = report(paired, market="厨房")
    assert all(d.category is None for d in scoped.joint.channels) and "缺同版价带" in scoped.text()
    assert scoped.joint.leaders == j.leaders


def test_peer_role_and_entrance_are_independent_of_same_market_shares(paired):
    current, = report(paired, compare_brand="乙乙", channel="电商").joint.channels
    assert current.peer_position.brand.revenue == 8000
    assert current.focus_position.brand.key == "甲甲" and current.advantage_pp < -90
    assert current.focus_position.denominator == current.peer_position.denominator
    assert current.peer_positive == 1 and current.peer_leaders == ("X",)
    other, = report(paired, compare_brand="乙乙", channel="另渠道").joint.channels
    assert other.advantage_pp is None
    assert report(paired, compare_brand="未登记").joint.peer_status == "unconfirmed"
    assert report(paired, compare_brand="丙丙", market="厨房").joint.peer_status == "unconfirmed"
    assert report(paired, brand="乙乙", compare_brand="甲甲").joint.peer_status == "available"  # Z is a competitor
    for bad in [dict(brand="甲甲", compare_brand="甲甲"), dict(market="未登记"), dict(channel="未发布"),
                dict(version="old"), dict(weeks=4), dict(audience_names=["A10"]), dict(joint=False, channel="电商")]:
        with pytest.raises((ValueError, RoutingError)):
            report(paired, **bad)


def test_same_sku_different_question_and_same_count_wrong_member(paired):
    profile = read_brand_audience(paired, "甲甲")
    comparison = compare_audience_coverage(profile)
    source, index = read_indexed_values(paired)
    values = project_brand_product_value(paired, source, "甲甲")
    verify_roster(profile, values, index.study)
    assert link_questions(profile, comparison, values)
    group, = profile.audiences
    case, = group.cases
    for wrong in (case.model_copy(update={"question_node": "different"}),
                  case.model_copy(update={"audience": case.audience.model_copy(update={"source_ids": ()})})):
        changed = profile.model_copy(update={"audiences": (group.model_copy(update={"cases": (wrong,)}),)})
        assert not link_questions(changed, comparison, values)
    members = dict(profile.members)
    members["Y"] = members.pop("Z")
    with pytest.raises(ValueError):
        verify_roster(profile.model_copy(update={"members": members}), values, index.study)
    with pytest.raises(ValueError):
        verify_roster(profile, values.model_copy(update={"version": "other"}), index.study)


def test_missing_zero_overlap_equal_leaders_and_original_gaps(paired):
    for sku in ("A", "B"):
        rows = paired.catalog.retail[sku]
        paired.catalog.retail[sku] = (*rows[:-1], rows[-1].model_copy(update={"amount": Decimal("300")}))
    main = report(paired).joint.channels[-1]
    assert {x.removed for x in main.scope.trials} == {"A", "B"}
    a, b = paired.catalog.retail["A"]
    paired.catalog.retail["A"] = (a, b.model_copy(update={"amount": Decimal(0)}))
    c, = paired.catalog.retail["B"]
    paired.catalog.retail["B"] = (c.model_copy(update={"amount": None}),)
    main = report(paired).joint.channels[-1]
    row, = main.category.values
    assert row.related.reported == 1 and row.related.positive == 0 and row.structure_pct is None
    assert row.related.totals.revenue == 0 and row.related.totals.units == 4
    x = report(paired, brand="乙乙", channel="电商").joint.channels[0].category
    assert len(x.values) == 2 and x.union.totals.revenue == 8000
    assert x.union.skus == ("X",) and x.revenue_leaders == ("VALUE1", "VALUE2")
    paired.knowledge.versions.pop("claim")
    partial = report(paired)
    assert partial.joint.mapped is None and partial.joint.channels and partial.coverage_comparison.classified == 1
    audience = report(replace(paired, weekly_edition=None))
    assert not audience.joint.channels and audience.provenance.weekly_version is None
    assert audience.joint.sources[0].question == "CI-01"


@pytest.mark.skipif(not shutil.which("node"), reason="Node validates exact SDK receipts")
def test_joint_sdk_card_follow_ups_and_original_ids(paired):
    async def capture():
        saved = []
        async with client(cli.application(paired, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_brand_profile")
            for args in (ARGS, dict(ARGS, compare_brand="乙乙"), dict(ARGS, limit=1, offset=1, version=paired.version),
                         dict(ARGS, week="26W03", weeks=2, channel="电商", market="厨房")):
                validate(args, tool.inputSchema)
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content
                data = result.structuredContent
                validate(data, tool.outputSchema)
                saved.append((args, data))
            args, data = saved[1]
            for src in data["joint"]["sources"]:
                original = await session.call_tool(src["tool"], src["arguments"])
                assert not original.isError, original.content
                assert original.structuredContent["analysis_id"] == src["analysis_id"], src
            for item in data["follow_ups"]:
                follow = dict(args, version=data["version"], ai=False,
                              follow_up=dict(analysis_id=data["analysis_id"], question=item["question"]))
                response = await session.call_tool(tool.name, follow)
                assert response.structuredContent["reply"] == item
                for change in (dict(compare_brand="丙丙"), dict(channel="电商"), dict(week="26W02")):
                    assert (await session.call_tool(tool.name, follow | change)).isError
        return saved

    script = """
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import adapter from "./studies/CI-01.mjs";
import {dispatch} from "./dispatch.mjs";
import {captureReceipt, followEvidence, resolveFollow} from "./follow-binding.mjs";
import {managerCard} from "../feishu-expert/card.mjs";
const saved=JSON.parse(readFileSync(0,"utf8"));
for (const [args,data] of saved) assert.equal(adapter.verify(data,{args}),true);
const [args,d]=saved[0];
const signal=new AbortController().signal;
const read=(tool,q)=>{
  assert.equal(tool,"get_brand_profile");assert.deepEqual(q,args);
  return captureReceipt(tool,q,structuredClone(d));
};
for (const pick of ["PICK 0 1 3","PICK 999 999 999"]) {
  const result=await dispatch("在冰箱品类，甲甲主要服务哪些人，哪些价值有产品和成交支撑，与主要对手相比，哪些市场值得关注？",
    signal,{read,pick:()=>pick});
  const card=managerCard(result);
  const front=JSON.stringify(card.body.elements.filter(e=>e.tag!=="collapsible_panel"));
  for (const s of ["甲甲","日常节能","另渠道","电商","占本品牌","同题","对手是","去掉"])
    assert.ok(JSON.stringify(card).includes(s),s);
  assert.ok(front.includes("市场") && front.includes("占本品牌"));
  const binding=followEvidence(result);
  assert.equal(binding.order.length,3);
  for (const [i,n] of binding.order.entries()) {
    const {question,answer}=d.follow_ups[n-1];
    assert.deepEqual(await resolveFollow(binding,{number:i+1,question},signal,()=>assert.fail()),{question,answer});
  }
}
for (const change of [
  r=>r.joint.brand="乙乙", r=>r.joint.channels.reverse(), r=>r.joint.windows.current=["26W02"],
  r=>r.joint.channels[1].scope.values[0].example.question_node="wrong",
  r=>r.joint.channels[1].category.brand.skus[0]="X",
  r=>r.joint.channels[1].scope.values[0].structure_pct="4",
  r=>r.joint.sources[2].arguments.brand="乙乙",
  r=>r.report.findings[1].evidence_refs=r.report.findings[2].evidence_refs,
  r=>r.provenance.evidence[1].field_path="/joint/channels/1",
  r=>r.follow_ups[0].evidence_refs=r.follow_ups[1].evidence_refs,
  r=>r.follow_ups[0].answer="外来答案"
]) {
  const row=structuredClone(d);change(row);
  assert.throws(()=>adapter.verify(row,{args}),String(change));
}
for (const patch of [{channel:"电商"},{compare_brand:"乙乙"},{market:"厨房"},{weeks:2},{joint:false}])
  assert.throws(()=>adapter.verify(d,{args:{...args,...patch}}));
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(capture())), text=True)
