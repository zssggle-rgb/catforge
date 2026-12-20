"""PR-04 synthetic authorized maps, MCP receipt and installed question adapter."""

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
from catforge_gtm.catalog import Material
from catforge_gtm.consumer_map import project_consumer_map
from catforge_gtm.consumer_map_report import ConsumerMapRequest, consumer_map_handler
from catforge_gtm.definition import CORE
from catforge_gtm.layout_findings import describe_overlap, rank_cells, read_layout_study
from catforge_gtm.product_layout import LayoutCombination, _overlaps, _series, project_product_layout
from catforge_gtm.product_layout_report import collect_layout_pages
from catforge_gtm.product_value import read_indexed_values
from catforge_gtm.semantic import Relation
from test_consumer_insights import _link
from test_product_value import bundle, sized, snap, valued  # noqa: F401
from test_transport import client

ARGS = dict(category_code="REFRIGERATOR", view="layout", layout_insights=True, channel="电商", section="coverage")


def change(s, sku, **update):
    s.catalog.retail[sku] = tuple(r.model_copy(update=update) if (r.week, r.channel) == ("26W03", "电商")
                                  else r for r in s.catalog.retail[sku])


@pytest.fixture
def linked(valued):
    _link(valued, "A", [("b", "节能")])
    _link(valued, "X", [("b", "节能"), ("c", "控制开销"), ("d", "使用成本")], scene=False)
    # CI-03 needs only a question-to-group edge. PR-05 also requires the
    # product's role and the matching group-to-selling-point edge.
    for sku in ("A", "X"):
        profile = valued.knowledge.profiles[sku]
        point = next(d for d in profile.definitions.values() if d.kind == "sku_parsed_selling_point")
        profile.definitions["V1"].attributes.update({"角色": CORE, "卖点明细": [point.code]})
        profile.relations.extend((
            Relation(domain="battlefield", source=valued.catalog.products[sku].node, target="V1",
                     name=CORE, evidence={"group": "V1"}),
            Relation(domain="battlefield", source="V1", target=point.node, name="产品分组卖点",
                     evidence={"group": "V1", "point": point.code}),
        ))
    change(valued, "X", amount=Decimal(500))
    return valued


def maps(s):
    product, index = read_indexed_values(s)
    consumer = project_consumer_map(s, index.study)
    return product, index, consumer


def test_direct_proof_and_separate_role_totals(linked):
    result = read_layout_study(linked, "电商")
    p, a = result.layout, result.analysis
    assert len(a.groups) == len(p.coverage) == 6
    assert a.roster["A"].band == "高" and a.roster["B"].band == "低"
    assert a.observations[a.authorized_market].current.expected_cells == 5
    assert a.observations[a.supply_union].current.revenue == 800
    assert a.observations[a.supply_union].current.units == 7
    assert a.observations[a.own_supply].current.revenue == 300
    assert a.observations[a.reference_supply].current.revenue == 500
    assert a.single_own == 1 and not a.priority.order and not a.unanswered
    g, *rest = a.groups
    assert g.status == "covered" and not g.comparable and g.need == "task:b"
    assert all(x.status == "observed_gap" and x.review == "check_data" for x in rest)
    assert any(x.partial == ("A",) for x in rest) and a.checks[0].sku == "A"
    example = next(c for c in a.cases if c.key == g.key)
    assert example.own.quote == example.own.value_quote == "节能"
    assert example.own.scenes and not example.reference.scenes
    assert example.own.question_node in p.members["A"].pairs[0].question_nodes
    assert example.own.criterion and example.own.point_node and set(example.own_checks) == {"A", "B"}


def test_same_sku_wrong_question_point_or_quote_never_proves_supply(linked):
    product, index, consumer = maps(linked)
    profile = consumer.members["A"]
    need = profile.needs[0]
    criterion = need.criteria[0]
    response = criterion.responses[0]
    for change_response in [{"point": response.point.model_copy(update={"node": "neighbor"})},
                            {"quotes": ()},
                            {"quotes": (response.quotes[0].model_copy(update={"evidence_id": "other"}),)}]:
        other = response.model_copy(update=change_response)
        q = need.model_copy(update={"criteria": (criterion.model_copy(update={"responses": (other,)}),)})
        altered = profile.model_copy(update={"needs": (q,)})
        demand = consumer.model_copy(update={"members": consumer.members | {"A": altered}})
        proofs = {}
        p = project_product_layout(linked, index.study, product, demand, "电商", proofs=proofs)
        a = rank_cells(p, index, demand, proofs)
        assert p.unlinked == ("A",) and all(c.status == "data_unknown" for c in p.coverage)
        assert a.observations[a.unlinked_demand].skus == ("A",)
        assert a.unanswered["task:b"][0].node == need.node
    group, *others = consumer.groups
    link, *links = group.links
    bad = group.model_copy(update={"links": (link.model_copy(update={"node": "other"}), *links)})
    with pytest.raises(ValueError, match="错位"):
        project_product_layout(linked, index.study, product, consumer.model_copy(update={"groups": (bad, *others)}),
                               "电商", proofs={})
    with pytest.raises(ValueError, match="版本"):
        project_product_layout(linked, index.study, product, consumer.model_copy(update={"version": "other"}), "电商")
    with pytest.raises(ValueError, match="角色"):
        first, *rest = product.members
        wrong = product.model_copy(update={"members": (first.model_copy(update={"role": "competitor"}), *rest)})
        project_product_layout(linked, index.study, wrong, consumer, "电商")


def test_tied_increment_has_one_prior_union_and_missing_evidence_withdraws_rank(linked):
    product, index, consumer = maps(linked)
    proofs = {}
    p = project_product_layout(linked, index.study, product, consumer, "电商", proofs=proofs)
    # Only the simulated reference with explicit preconditions and parameter support qualifies.
    supported = {k: [item.model_copy(update={"support": "本规格可核", "prerequisites": ("同环境",),
                                            "evidence_scope": "linked_parameters"}) for item in ps]
                 for k, ps in proofs.items()}
    a = rank_cells(p, index, consumer, supported)
    assert len(a.priority.order) == 2
    assert all(r.rank == 1 and r.additional_skus == ("X",) and r.current.revenue == 500 for r in a.priority.order)
    combined, = a.priority.tied_totals
    assert combined.additional_skus == ("X",) and combined.current.revenue == 500
    assert a.observations[a.priority_union].current.revenue == 500
    assert a.cases[0].key == a.priority.order[0].key and a.cases[0].reference.prerequisites
    assert not rank_cells(p, index, consumer, proofs).priority.order
    linked.catalog.retail.pop("B")
    unknown = read_layout_study(linked, "电商")
    assert unknown.layout.coverage[0].status == "covered" and unknown.layout.coverage[0].unresolved == ("B",)
    assert all(g.status == "data_unknown" for g in unknown.analysis.groups[1:])
    first = unknown.analysis.checks[0]
    assert first.sku == "B" and first.affected == 5 and first.sole_unknown == 2
    change(linked, "A", amount=Decimal(240))
    # Restore B in another band. The observed band now has no own member.
    linked.catalog.retail["B"] = (linked.catalog.retail["A"][-1].model_copy(
        update={"sku": "B", "evidence_id": "B-low"}),)
    low = read_layout_study(linked, "电商")
    assert all(c.status == "no_own_in_observed_band" for c in low.layout.coverage if c.band == "高")


def test_unbanded_preserves_unpriced_and_unknown_transactions(linked):
    change(linked, "X", amount=None)
    for s in (replace(linked, market_bands=None),
              replace(linked, market_bands=linked.market_bands.model_copy(update={"period": "25W52"}))):
        read = consumer_map_handler({"REFRIGERATOR": s})
        report = read(ConsumerMapRequest(**ARGS))
        p, a = report.product_layout, report.analysis
        assert not a.comparable_bands and not p.coverage and not p.overlaps and not a.priority.order
        assert all(g.status == "unbanded" for g in a.groups) and len(a.groups) == 6
        assert len(p.unknown_band) == 5 and "无法判断同档" in report.summary
        assert a.observations[a.supply_union].current.revenue_cells == 1
        assert a.observations[a.supply_union].current.units == 7
        assert a.observations[a.reference_supply].current.revenue is None
        assert any(c.own for c in a.cases) and any(c.reference for c in a.cases)
        assert "销额未知" in report.follow_ups[1].answer
        assert read(ConsumerMapRequest(**(ARGS | {"channel": "另渠道"}))).analysis.comparable_bands is False
    change(linked, "X", quantity=Decimal(0), amount=Decimal(0))
    result = read_layout_study(linked, "电商")
    assert "X" in result.layout.unknown_band and result.analysis.comparable_bands
    assert result.analysis.observations[result.analysis.reference_supply].current.units == 0
    linked.catalog.retail["X"] *= 2
    with pytest.raises(ValueError, match="重复"):
        read_layout_study(linked, "电商")


def test_series_and_overlap_with_a_third_alternative(linked):
    label = Material(evidence_id="a:series", kind="parameter", label="product_series", source="test", value="雪")
    linked.catalog.materials["A"] += (label,)
    linked.knowledge.parameters["product_series"] = {"status": "待核"}
    assert _series(linked, "A") == (None, (label,))
    linked.knowledge.parameters["product_series"]["status"] = "已确认"
    assert _series(linked, "A") == ("雪", (label,))
    linked.catalog.materials["A"] += (label.model_copy(update={"value": "暖", "evidence_id": "a:2"}),)
    assert _series(linked, "A")[0] is None
    p = read_layout_study(linked, "电商").layout
    a = p.members["A"]
    extra = LayoutCombination(value="VALUE2", need="task:c", question_nodes=("Q2",))
    b = a.model_copy(update={"sku": "B", "pairs": (*a.pairs, extra)})
    third = b.model_copy(update={"sku": "X", "pairs": (extra,)})
    members = {"A": a, "B": b}
    pair, = _overlaps(members, {("厨房", "高"): ["A", "B"]})
    diff = describe_overlap(p.model_copy(update={"members": members}), pair)
    assert not diff.left_only and diff.right_at_risk == diff.right_only == (("VALUE2", "task:c"),)
    result = describe_overlap(p.model_copy(update={"members": members | {"X": third}}), pair)
    assert result.right_only == diff.right_only and not result.right_at_risk
    same, = _overlaps({"A": a, "B": a}, {("厨房", "高"): ["A", "B"]})
    assert same.basis == "same_observed_combinations"


def test_paging_changed_length_omission_replay_and_old_query(linked):
    read = consumer_map_handler({"REFRIGERATOR": linked})
    legacy = read(ConsumerMapRequest(**(ARGS | {"layout_insights": False})))
    assert "analysis" not in legacy.model_dump() and legacy.provenance.weekly_version is None
    for section in ("members", "coverage", "overlaps"):
        q = ConsumerMapRequest(**(ARGS | {"section": section, "limit": 1}))
        first = read(q)
        rows = collect_layout_pages(first, q, read, limit=3)
        assert len(rows) == first.product_layout.totals[section]
        if section == "overlaps":
            continue
        for fetch in (lambda _: first, lambda req: read(req.model_copy(update={"offset": 2})),
                      lambda req: read(req).model_copy(update={"analysis_id": "other"})):
            with pytest.raises(ValueError):
                collect_layout_pages(first, q, fetch)
    for bad in ({"group": "task:b"}, {"view": "demand", "channel": None}, {"layout_insights": 1},
                {"compare_week": "26W01"}, {"weeks": 2}, {"offset": 1}, {"limit": 151}):
        with pytest.raises(ValueError):
            ConsumerMapRequest(**(ARGS | bad))


@pytest.mark.skipif(not shutil.which("node"), reason="Node needed to check the installed adapter")
def test_sdk_sections_adapter_card_and_follow_up(linked):
    for sku, rows in linked.catalog.retail.items():
        linked.catalog.retail[sku] = tuple(r.model_copy(update={"channel": "专业电商"}) if r.channel == "电商" else r
                                           for r in rows)
    bands = linked.market_bands.model_copy(update={"channels": ("专业电商",)})

    async def collect():
        rows = []
        for basis in (bands, None):
            async with client(cli.application(replace(linked, market_bands=basis), "fixture")) as session:
                tool = next(t for t in (await session.list_tools()).tools if t.name == cli.CONSUMER_MAP.name)
                for section in ("coverage", "members", "overlaps"):
                    args = ARGS | {"channel": "专业电商", "section": section}
                    validate(args, tool.inputSchema)
                    result = await session.call_tool(tool.name, args)
                    assert not result.isError, result.content
                    data = result.structuredContent
                    validate(data, tool.outputSchema)
                    rows.append([args, data])
                    if section == "coverage":
                        for item in data["follow_ups"]:
                            follow = dict(analysis_id=data["analysis_id"], question=item["question"])
                            q = args | dict(version=data["version"], follow_up=follow)
                            response = await session.call_tool(tool.name, q)
                            assert response.structuredContent["reply"] == item
                            assert (await session.call_tool(tool.name, q | {"channel": "另渠道"})).isError
        return rows

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import study from './studies/PR-04.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const rows = JSON.parse(readFileSync(0,'utf8'));
const signal = new AbortController().signal;
for(const [args,data] of rows){
  assert.equal(study.verify(data,{args}),true);
  const question = {coverage:"有哪些价值需求我们没有合适的产品覆盖？",members:"产品布局成员明细",overlaps:"哪些产品定位重复？"};
  const read = (name,q)=>{
    assert.equal(name,"get_consumer_map");
    assert.deepEqual(q,args);
    return captureReceipt(name,q,structuredClone(data));
  };
  const pick = (skill,payload)=>{
    assert.equal(skill,'catforge-market-map'); assert.equal(payload.study,'PR-04');
    return data.analysis.comparable_bands ? 'PICK 0 1 2' : 'PICK 999 999 999';
  };
  const result = await dispatch('冰箱专业电商'+question[args.section],signal,{read,pick});
  const evidence = followEvidence(result);
  assert.deepEqual(evidence.order,data.analysis.comparable_bands ? [2,1,3] : [1,2,3]);
  for(const [i,n] of evidence.order.entries()){
    const {question,answer}=data.follow_ups[n-1];
    const resolved=await resolveFollow(evidence,{number:i+1,question},signal,()=>assert.fail());
    assert.deepEqual(resolved,{question,answer});
  }
  const card = JSON.stringify(managerCard(result));
  assert.ok(Buffer.byteLength(card)<28000);
  assert.ok(card.includes('同题') && card.includes('去重'));
  if (!data.analysis.comparable_bands) assert.ok(card.includes('无法判断同档'));
}
const [args,data] = rows[0];
for (const alter of [
  d=>d.product_layout.status_counts.covered++,
  d=>d.product_layout.channel="另渠道",
  d=>d.product_layout.week="26W02",
  d=>d.product_layout.next_offset=null,
  d=>d.analysis.cases[0].key="different",
  d=>d.analysis.observations[d.analysis.supply_union].skus.pop(),
  d=>d.analysis.roster.A.role="competitor",
  d=>d.analysis.observations[d.analysis.own_supply].current.revenue="0",
  d=>d.analysis.groups[0].need="another",
  d=>d.report.findings[0].evidence_refs=d.report.findings[1].evidence_refs,
  d=>d.provenance.evidence[0].field_path=d.provenance.evidence[1].field_path,
  d=>d.follow_ups[0].answer="another",
  d=>d.gaps.pop()
]){
  const changed=structuredClone(data);alter(changed);
  assert.throws(()=>study.verify(changed,{args}),String(alter));
}
for (const extra of [{category_code:"TV"},{version:"old"},{section:"overlaps"},{channel:"另渠道"},{week:"26W02"},
  {layout_insights:false},{limit:50},{group:"task:b"},{weeks:2}]) {
  assert.throws(()=>study.verify(data,{args:{...args,...extra}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(collect())), text=True)
