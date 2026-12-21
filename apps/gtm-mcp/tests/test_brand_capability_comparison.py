"""Synthetic PR-02 named cohorts. No graph packs or external models."""

import asyncio
import json
import shutil
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from subprocess import run

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.brand_capability_comparison import (_assemble, _counts, coverage_bounds, pair_cells,
                                                       read_comparison, remove_one, summarize)
from catforge_gtm.capability_comparison_report import collect_comparison_pages, describe_comparison
from catforge_gtm.catalog import Material
from catforge_gtm.categories import RoutingError
from catforge_gtm.product_value_report import ValueMapRequest, get_product_value_map
from test_product_value import bundle, sized, snap, valued  # noqa: F401
from test_transport import client

WIDTH = dict(metric="body_width", maximum="600", unit="mm")
DRAWER = dict(metric="drawer_removal_90")
ARGS = dict(category_code="REFRIGERATOR", brand="甲牌", compare_brand="乙牌", channel="专业电商",
            view="capabilities", capability_insights=True, conditions=[WIDTH])


def cell(band, left, right):
    def states(prefix, values):
        return {f"{prefix}{i}": {"P": "pass", "F": "fail", "U": "unknown"}[s] for i, s in enumerate(values)}

    return pair_cells("厨房", band, "body_width", states("a", left), states("b", right))


def test_unknown_bounds_threshold_ties_and_no_empty_rate():
    empty = _counts(0, 0, 0)
    assert empty.known_rate is None and coverage_bounds(empty, empty).low_pp is None
    r = cell("低", "PPPU", "PPFU").bounds
    assert (r.direction, r.low_pp, r.high_pp) == ("uncertain", 0, 50)
    assert r.left.known_rate == 1 and r.right.unknown == 1
    flipped = coverage_bounds(r.right, r.left)
    assert (flipped.low_pp, flipped.high_pp) == (-50, 0)
    assert cell("低", "PPP", "PPP").bounds.direction == "equal"
    assert cell("低", "PPPUUUU", "FFFF").bounds.direction == "insufficient"
    assert remove_one(r, "left", "unknown").left.n == 3
    with pytest.raises(ValueError):
        remove_one(r, "left", "fail")
    with pytest.raises(ValueError):
        pair_cells("厨房", "低", "body_width", {"a": "pass"}, {"a": "fail"})


def test_repeat_unchanged_opposition_and_a_single_supporting_member():
    a, b = cell("低", "PPPP", "FFFF"), cell("高", "PPPP", "FFFF")
    assert a.stable and b.stable and a.bounds.low_pp == 100 and not a.sensitive
    assert summarize("body_width", [a, b]).scope == "left"
    assert summarize("body_width", [a]).scope == "local"
    reverse = cell("高", "FFFF", "PPPP")
    both = summarize("body_width", [a, reverse])
    assert both.scope == "opposed" and both.counterexample != both.priority
    dependent = cell("高", "PFFF", "FFFF")
    single, = dependent.sensitive
    assert (single.sku, single.after.direction, single.effect) == ("a0", "equal", "disappeared")
    assert summarize("body_width", [a, dependent]).scope == "local"
    evidence = cell("中", "PPPP", "PPF")
    assert len(evidence.sensitive) == 3 and all(r.effect == "lost_threshold" for r in evidence.sensitive)
    assert all(r.sku.startswith("b") and r.after.right.n == 2 for r in evidence.sensitive)
    assert summarize("body_width", [a, evidence]).scope == "local"
    # Removing one pass can really reverse a comparison without breaking either threshold.
    reversed_trial = cell("中", "PPFF", "PPFFF")
    assert any(r.sku == "a1" and r.effect == "reversed" for r in reversed_trial.sensitive)


@pytest.fixture
def brands(valued):
    catalog = valued.catalog
    for sku, brand in (("A", "甲牌"), ("B", "甲牌"), ("X", "乙牌"), ("Y", "丙牌"), ("Z", None)):
        catalog.products[sku] = catalog.products[sku].model_copy(update={"brand": brand})
    valued.knowledge.parameters["product_series"] = {"label": "产品系列", "status": "已确认"}
    valued.knowledge.parameters["refrigeration"] = {"label": "制冷方式", "status": "已确认"}
    for sku, series in (("A", "星"), ("B", "月"), ("X", "-")):
        catalog.materials[sku] += (
            Material(kind="parameter", label="product_series", value=series, source="test", evidence_id=sku+"-series"),
            Material(kind="parameter", label="refrigeration", value="风冷" if sku != "X" else "直冷",
                     source="test", evidence_id=sku+"-cold"),
        )
        catalog.retail[sku] = tuple(row.model_copy(update={"channel": "专业电商"}) if row.channel == "电商" else row
                                    for row in catalog.retail[sku])
    catalog.retail["X"] = tuple(row.model_copy(update={"quantity": Decimal(1), "amount": Decimal(85)})
                                if row.channel == "专业电商" and row.week == "26W02" else row
                                for row in catalog.retail["X"])
    for sku, title in (("A", "60cm宽度"), ("X", "620毫米宽度")):
        p = valued.knowledge.profiles[sku]
        q = p.questions[0]
        path = q.paths[0].model_copy(update={"response": title, "quote": title})
        p.questions[0] = q.model_copy(update={"paths": (path,)})
    return replace(valued, market_bands=valued.market_bands.model_copy(update={"channels": ("专业电商",)}))


def report(s, **kwargs):
    return get_product_value_map({"REFRIGERATOR": s}, ValueMapRequest(**(ARGS | kwargs)))


def test_named_and_full_group_have_separate_denominators(brands):
    data = report(brands)
    a = data.comparison
    assert (data.brand, data.compare_brand) == ("甲牌", "乙牌") and a.basis == "named"
    assert set(a.roster) == {"A", "B", "X"} and a.unknown_brand_count == 1
    l, r = a.sides
    assert l.common == ("A",) and l.unpriced == ("B",) and r.common == ("X",)
    assert l.results[0].counts.known == 1 and l.results[0].counts.n == 2
    assert l.results[0].grades == {"insufficient": 1, "not_comparable": 1}
    assert r.results[0].failures == ("X",) and not r.results[0].lagging_skus
    assert a.roster["X"].checks["body_width"].excess == 20
    row, = a.ranges[0].cells
    assert row.bounds.direction == "insufficient" and row.bounds.left.n == row.bounds.right.n == 1
    assert {c.registered_value for c in a.configurations} == {"风冷", "直冷"}
    assert "原文「620毫米宽度」" in data.text()
    assert not report(brands, configuration="energy_level").comparison.configurations
    opposite = report(brands, brand="乙牌", compare_brand="甲牌")
    assert opposite.analysis_id != data.analysis_id
    assert opposite.comparison.ranges[0].cells[0].left_skus == ("X",)
    one = report(brands, compare_brand=None)
    assert one.comparison.basis == "all_other_models" and one.comparison.sides[0].common is None
    assert not one.comparison.ranges and one.comparison.sides[0].results[0] == l.results[0]
    legacy = report(brands, compare_brand=None, capability_insights=False)
    assert legacy.method_version == "1.0" and "comparison" not in legacy.model_dump()


def test_missing_table_keeps_absolute_checks_and_no_synthetic_band_counts(brands):
    s = replace(brands, market_bands=None)
    d = report(s, conditions=[WIDTH, DRAWER])
    a = d.comparison
    assert not d.band_basis and not d.price_period and a.basis == "no_band_table"
    assert not a.ranges and not a.configurations and "缺同版价带表" in d.summary
    assert all(side.unpriced is side.common is side.exclusive is None for side in a.sides)
    assert all(m.reference is None and not m.band for m in a.roster.values())
    assert a.sides[1].results[0].failures == ("X",)
    assert a.sides[1].results[1].counts.unknown == 1
    assert "不能判断移除" in d.follow_ups[1].answer
    assert report(s, conditions=[]).selected_metric == "drawer_removal_90"
    assert report(s, compare_brand="丙牌").analysis_id != d.analysis_id
    assert report(s, conditions=[dict(metric="body_width", maximum="60", unit="cm")]).comparison.sides[1].results[0].failures
    assert "统一" not in d.summary
    for override in ({"brand": "甲"}, {"brand": "星"}, {"channel": "新渠道"}, {"version": "other"}):
        with pytest.raises((RoutingError, ValueError)):
            report(s, **override)


def test_two_observed_series_do_not_imply_a_flagship_or_a_named_brand_win(brands):
    q = ValueMapRequest(**ARGS)
    source, a = read_comparison(brands, q)
    members = dict(a.roster)
    for sku in ("A", "B"):
        m = members[sku]
        ref = m.reference["body_width"].model_copy(update={"status": "leading"})
        members[sku] = m.model_copy(update={"reference": {"body_width": ref}, "band": "低"})
    sample = _assemble(members, ("甲牌", "乙牌"), a.conditions, 1, True)
    assert len(sample.sides[0].results[0].leading_examples) == 2
    assert sample.flagship_identification == "unavailable" and sample.ranges[0].scope == "uncertain"
    d = describe_comparison(source, sample, q)
    assert "跨系列有领先样例" in d.follow_ups[2].answer and "不能判断" in d.follow_ups[2].answer
    assert "已有领先记录只覆盖一个确认系列" in d.follow_ups[2].answer
    brands.catalog.materials["A"] += (Material(kind="parameter", label="product_series",
        value="冲突", source="test", evidence_id="A-duplicate"),)
    assert report(brands).comparison.roster["A"].series.status == "conflicting"


def test_page_reconstruction_rejects_holes_opponent_changes_and_bad_requests(brands):
    def read(q):
        return get_product_value_map({"REFRIGERATOR": brands}, q)

    q = ValueMapRequest(**ARGS, limit=1)
    first = read(q)
    assert [m.sku for m in collect_comparison_pages(first, q, read, limit=2)] == ["A", "B", "X"]
    for fetch in (lambda _: first, lambda q: read(q.model_copy(update={"offset": 2})),
                  lambda q: read(q.model_copy(update={"compare_brand": "丙牌"})),
                  lambda q: read(q).model_copy(update={"analysis_id": "tampered"})):
        with pytest.raises(ValueError):
            collect_comparison_pages(first, q, fetch, limit=1)
    for bad in ({"compare_brand": "甲牌"}, {"conditions": [WIDTH, WIDTH]}, {"view": "members"},
                {"conditions": [WIDTH], "metric": "body_depth"}, {"week": "26W02"}, {"limit": 16},
                {"capability_insights": False}, {"offset": 1}, {"weeks": 2}, {"market": "厨房"}):
        with pytest.raises(ValueError):
            ValueMapRequest(**(ARGS | bad))


def paired_example(brands, *, omit=False):
    """Two common bands, only the second depends on a single passing model."""
    q = ValueMapRequest(**ARGS)
    source, a = read_comparison(brands, q)
    roster = {}
    for band, states in (("低", "PPPPFFFF"), ("高", "PFFFFFFF")):
        for i, state in enumerate(states):
            sku = f"{band}-{i}"
            brand = a.sides[int(i >= 4)].brand
            proto = a.roster["A" if state == "P" else "X"]
            status = "leading" if state == "P" else "lagging" if band == "低" else "comparable"
            passed = states.count("P") - (state == "P")
            ref = proto.reference["body_width"].model_copy(update={
                "status": status, "passed": passed, "failed": 7 - passed})
            roster[sku] = proto.model_copy(update={
                "sku": sku, "model": sku, "node": f"node-{sku}", "brand": brand, "band": band,
                "reference": {"body_width": ref}, "configurations": {}, "price_evidence": f"price-{sku}"})
    result = _assemble(roster, ("甲牌", "乙牌"), a.conditions, 0, True)
    r, = result.ranges
    assert r.scope == "local" and r.stable_count == 1
    assert r.cells[r.priority].sensitive[0].sku == "高-0"
    if omit:
        # Regenerate a consistent presentation signature over an incomplete trial list.
        cells = [c.model_copy(update={"sensitive": ()}) if c.sensitive else c for c in r.cells]
        result = result.model_copy(update={"ranges": (r.model_copy(update={"cells": tuple(cells)}),)})
    data = describe_comparison(source, result, q)
    if not omit:
        assert [m.sku for m in data.members] == ["低-0", "低-1", "低-2", "低-3", "高-0"]
        reordered = result.model_copy(update={"roster": dict(reversed(roster.items()))})
        assert describe_comparison(source, reordered, q).analysis_id == data.analysis_id
        all_rows = collect_comparison_pages(data, q, lambda page: describe_comparison(source, reordered, page), limit=3)
        assert [m.sku for m in all_rows] == [s for side in result.sides for s in side.skus]
        assert "原方向不再成立" in data.follow_ups[1].answer
        assert "高-0" in data.follow_ups[1].answer and "局部" in data.follow_ups[1].answer
    return data.model_dump(mode="json")


@pytest.mark.skipif(not shutil.which("node"), reason="Node needed to check study and card")
def test_sdk_adapter_card_follow_and_edited_receipts(brands):
    async def collect():
        rows = []
        for snapshot in (brands, replace(brands, market_bands=None)):
            async with client(cli.application(snapshot, "fixture")) as session:
                tool = next(t for t in (await session.list_tools()).tools if t.name == cli.VALUE_MAP.name)
                for args in (ARGS, {k: v for k, v in ARGS.items() if k != "compare_brand"},
                             {k: v for k, v in ARGS.items() if k != "conditions"},
                             ARGS | dict(configuration="refrigeration", conditions=[WIDTH, DRAWER]),
                             ARGS | dict(offset=1, limit=1, version=snapshot.version)):
                    validate(args, tool.inputSchema)
                    result = await session.call_tool(tool.name, args)
                    assert not result.isError, result.content
                    data = result.structuredContent
                    validate(data, tool.outputSchema)
                    rows.append([args, data, args == ARGS])
                    if args == ARGS:
                        for item in data["follow_ups"]:
                            follow = dict(analysis_id=data["analysis_id"], question=item["question"])
                            q = args | dict(version=data["version"], follow_up=follow)
                            response = await session.call_tool(tool.name, q)
                            assert response.structuredContent["reply"] == item
                            for change in ({"compare_brand": "丙牌"}, {"conditions": [WIDTH | {"maximum": "601"}]}):
                                assert (await session.call_tool(tool.name, q | change)).isError
        return rows, paired_example(brands), paired_example(brands, omit=True)

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import study from './studies/PR-02.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const [rows,example,omitted] = JSON.parse(readFileSync(0,'utf8'));
const signal = new AbortController().signal;
for(const [args,data,main] of rows){
  assert.equal(study.verify(data,{args}),true);
  assert.ok(study.present(data,{args}).primary.every(Boolean));
  if (!main) continue;
  const read = (name,q)=>{
    assert.equal(name,"get_product_value_map");
    assert.deepEqual(q,args);
    return captureReceipt(name,q,structuredClone(data));
  };
  const pick = (skill,payload)=>{
    assert.equal(skill,'catforge-product-definition'); assert.equal(payload.study,'PR-02');
    return data.band_basis ? 'PICK 0 1 2' : 'PICK 999 999 999';
  };
  const result = await dispatch('专业电商甲牌冰箱和乙牌冰箱，机身宽度最多600mm，谁更强？',signal,{read,pick});
  const evidence = followEvidence(result);
  assert.deepEqual(evidence.order,data.band_basis ? [2,1,3] : [1,2,3]);
  for(const [i,n] of evidence.order.entries()){
    const {question,answer}=data.follow_ups[n-1];
    const resolved=await resolveFollow(evidence,{number:i+1,question},signal,()=>assert.fail());
    assert.deepEqual(resolved,{question,answer});
  }
  const card = JSON.stringify(managerCard(result));
  assert.ok(Buffer.byteLength(card)<28000);
  for(const text of ['甲牌','乙牌','620毫米宽度','旗舰']) assert.ok(card.includes(text),text);
  if (!data.band_basis) assert.ok(card.includes('缺同版价带表'));
}
const [args,data] = rows[0];
assert.equal(study.verify(example,{args}),true);
assert.throws(()=>study.verify(omitted,{args}));
for (const alter of [
  d=>d.compare_brand="丙牌",
  d=>d.members.reverse(),
  d=>d.comparison.sides.reverse(),
  d=>d.comparison.roster.A.series.name="新",
  d=>d.comparison.roster.X.checks.body_width.observations[0].excerpt="60cm宽度",
  d=>d.comparison.roster.A.reference.body_width.status="leading",
  d=>d.comparison.ranges[0].cells[0].left_skus.push("B"),
  d=>d.comparison.ranges[0].cells[0].bounds.left.unknown++,
  d=>d.comparison.ranges[0].cells[0].bounds.high_pp="0",
  d=>d.report.findings[0].evidence_refs=d.report.findings[1].evidence_refs,
  d=>d.provenance.evidence[0].field_path=d.provenance.evidence[1].field_path,
  d=>d.provenance.weekly_version="different",
  d=>d.follow_ups[0].answer="another",
  d=>d.gaps.pop()
]){
  const changed=structuredClone(data);alter(changed);
  assert.throws(()=>study.verify(changed,{args}),String(alter));
}
for(const extra of [{category_code:"TV"},{version:"wrong"},{compare_brand:"丙牌"},{brand:"乙牌"},
  {channel:"平台电商"},{conditions:[]},{configuration:"refrigeration"},{limit:2},{capability_insights:false}]){
  assert.throws(()=>study.verify(data,{args:{...args,...extra}}));
}
"""
    run(["node", "--input-type=module", "-e", script], check=True, text=True,
        cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
        input=json.dumps(asyncio.run(collect())))
