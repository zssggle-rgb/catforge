import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm.catalog import Material, canonical_hash
from catforge_gtm.categories import RoutingError
from catforge_gtm.cli import VALUE_MAP, application
from catforge_gtm.brand_value import (BrandProductValue, project_brand_product_value, read_brand_product_value,
                                     summarize_value_breadth)
from catforge_gtm.brand_value_report import collect_brand_pages, describe_brand_value
from catforge_gtm.product_value_report import ValueMapInput
from catforge_gtm.product_value import read_product_value_map
from test_product_value import bundle, sized, snap, valued
from test_transport import client


@pytest.fixture
def same_brand(valued):
    for sku in ("A", "X", "B"):
        p = valued.catalog.products[sku]
        valued.catalog.products[sku] = p.model_copy(update={"brand": "测试品牌", "sub_brand": "非系列名"})
    valued.knowledge.parameters["product_series"] = {"label": "产品系列", "status": "已确认"}
    for sku, series in (("A", "甲系列"), ("X", "乙系列"), ("B", "-")):
        valued.catalog.materials[sku] += (
            Material(evidence_id=sku + "-series", kind="parameter", source="fixture",
                     label="product_series", value=series),)
    return valued


def test_brand_projection_preserves_value_evidence_and_series_gaps(same_brand):
    data = read_product_value_map(same_brand)
    result = project_brand_product_value(same_brand, data, "测试品牌")
    assert result.model_dump_json() == BrandProductValue.model_validate_json(result.model_dump_json()).model_dump_json()
    assert set(result.members) == {"A", "B", "X"} and result.members["X"].member.role == "competitor"
    assert result.unknown_series_skus == ("B",)
    first, second = result.values
    assert first.basis == "multiple_series" and second.basis == "one_series"
    assert {s.name for s in first.series} == {"甲系列", "乙系列"}
    assert first.unknown_series_skus == ("B",) and first.missing_solution_skus == ("B",)
    assert result.members["A"].member.values["VALUE1"][0].solutions[0].point_node
    with pytest.raises(RoutingError):
        project_brand_product_value(same_brand, data.model_copy(update={"version": "older"}), "测试品牌")
    with pytest.raises(RoutingError):
        read_brand_product_value(same_brand, "非系列名")
    same_brand.knowledge.parameters["product_series"]["status"] = "待核"
    limited = project_brand_product_value(same_brand, data, "测试品牌")
    assert limited.values[0].basis == "series_unresolved" and len(limited.unknown_series_skus) == 3


def test_mcp_brand_uses_existing_map_tool(same_brand):
    async def run():
        async with client(application(same_brand, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == VALUE_MAP.name)
            args = {"category_code": "REFRIGERATOR", "brand": "测试品牌", "limit": 1}
            first = await session.call_tool(tool.name, args)
            assert not first.isError, first.content
            report = first.structuredContent
            validate(report, tool.outputSchema)
            assert report["question_id"] == "PR-01" and report["authorized_members"] == 3
            members = await session.call_tool(tool.name, args | {"value_code": "VALUE1", "view": "members",
                                                                 "version": report["version"], "offset": 2})
            assert members.structuredContent["members"][0]["member"]["market"]["sku"] == "X"
            original = await session.call_tool(tool.name, {"category_code": "REFRIGERATOR"})
            empty_brand = await session.call_tool(tool.name, {"category_code": "REFRIGERATOR", "brand": None})
            assert original.structuredContent["question_id"] == "PR-03"
            assert original.structuredContent == empty_brand.structuredContent
    asyncio.run(run())



def report(data, **options):
    return describe_brand_value(data, ValueMapInput(category_code="REFRIGERATOR", brand=data.brand, **options))


def add_unknown(data, count):
    members = dict(data.members)
    missing = []
    b = members["B"]
    for i in range(count):
        sku = f"unknown-{i}"
        market = b.member.market.model_copy(update=dict(sku=sku, model=f"型号{i}"))
        item = b.member.model_copy(update=dict(market=market, values={}, coverage="claim_review_missing"))
        members[sku] = b.model_copy(update={"member": item})
        missing.append(sku)
    return data.model_copy(update=dict(members=members, unmapped_skus=tuple(missing),
                                        unknown_series_skus=data.unknown_series_skus + tuple(missing)))


def test_two_denominators_and_strict_majority_after_removal(same_brand):
    full = read_brand_product_value(same_brand, "测试品牌")
    b = summarize_value_breadth(full)
    assert b.broad_codes == b.common_codes == ("VALUE1",)
    assert b.single_codes == ("VALUE2",)
    first, second = b.rows
    assert first.after_removal == 2 and first.repeated_after_removal and first.with_solution == 2
    assert first.widest_solutions == (first.value.solutions[0].code,)
    assert not second.after_removal and not second.repeated and not second.broad_candidate
    assert "只见于" in report(full).report.findings[0].detail
    assert summarize_value_breadth(add_unknown(full, 1)).broad_codes == ("VALUE1",)
    thin = report(add_unknown(full, 2))
    assert "3/3" in thin.summary and "3/5" in thin.summary
    assert thin.value_breadth.common_codes == ("VALUE1",) and not thin.value_breadth.broad_codes
    assert thin.value_breadth.rows[0].upper_supported == 5
    assert "2/4" in thin.follow_ups[1].answer and "未占" in thin.follow_ups[1].answer
    assert "跨2个已确认系列" in thin.follow_ups[2].answer
    assert "共2款" in thin.follow_ups[0].answer
    selected = report(full, value_code="VALUE2")
    assert selected.value_breadth.mapped == 3 and selected.authorized_members == 3
    assert "1/3" in selected.summary and "消失" in selected.follow_ups[1].answer
    with pytest.raises(RoutingError):
        report(full, value_code="missing")


def test_two_supports_zero_coverage_and_series_conflict(same_brand):
    catalog = same_brand.catalog
    catalog.products["X"] = catalog.products["X"].model_copy(update={"brand": "另一个品牌"})
    catalog.materials["A"] += (Material(evidence_id="conflict", kind="parameter", source="fixture",
                                        label="product_series", value="冲突系列"),)
    pair = report(read_brand_product_value(same_brand, "测试品牌"))
    r, = pair.value_breadth.rows
    assert pair.value_breadth.roster["A"].series.status == "conflicting"
    assert r.value.basis == "series_unresolved" and r.repeated and not r.repeated_after_removal
    assert "只剩一款" in pair.follow_ups[1].answer and "系列均待核" in pair.follow_ups[2].answer
    catalog.products["A"] = catalog.products["A"].model_copy(update={"brand": "另一个品牌"})
    only = report(read_brand_product_value(same_brand, "测试品牌"))
    assert "唯一一款" in only.follow_ups[1].answer and "实现方案待核" in only.report.findings[2].detail
    for sku in ("Y", "Z"):
        catalog.products[sku] = catalog.products[sku].model_copy(update={"brand": "待核品牌"})
    empty = report(read_brand_product_value(same_brand, "待核品牌"))
    assert empty.value_breadth.mapped == 0 and not empty.value_breadth.top_codes and empty.matches == 0
    assert "暂无资料" in empty.summary and "不能做删款" in empty.follow_ups[1].answer
    assert collect_brand_pages([empty]) == ()


def test_page_order_version_drift_and_inconsistent_support(same_brand):
    data = read_brand_product_value(same_brand, "测试品牌")
    first = report(data, limit=1)
    second = report(data, offset=1, version=data.version)
    assert first.value_breadth == second.value_breadth and collect_brand_pages([first, second]) == data.values
    assert first.report.findings[3] == second.report.findings[3]
    assert any("/roster/X/values/VALUE2/" in e.field_path for e in first.provenance.evidence)
    members = [report(data, view="members", limit=1), report(data, view="members", version=data.version, offset=1)]
    assert [r.member.market.sku for r in collect_brand_pages(members)] == ["A", "B", "X"]
    reordered = data.model_copy(update={"members": dict(reversed(data.members.items())), "values": data.values[::-1]})
    assert report(reordered, limit=1) == first
    assert report(reordered, view="members", limit=1) == members[0]
    assert report(reordered, view="members", value_code="VALUE1") == report(data, view="members", value_code="VALUE1")
    original = members[0].members[0]
    market = original.member.market.model_copy(update={"model": "错款"})
    wrong = original.model_copy(update={"member": original.member.model_copy(update={"market": market})})
    for pages in ([], [first], [second], [first, first], [first, members[1]],
                  [members[0].model_copy(update={"members": (wrong,)}), members[1]],
                  [first, second.model_copy(update={"version": "old"})],
                  [first, second.model_copy(update={"values": first.values})],
                  [members[0], members[1].model_copy(update={"members": members[1].members[::-1]})]):
        with pytest.raises(ValueError):
            collect_brand_pages(pages)
    with pytest.raises(RoutingError):
        report(data, version=data.version, offset=3)
    value = data.values[0]
    for patch in (dict(skus=("A", "X")), dict(missing_solution_skus=()), dict(solutions=())):
        with pytest.raises(ValueError):
            summarize_value_breadth(data.model_copy(update={"values": (value.model_copy(update=patch), data.values[1])}))


def test_duplicate_members_wrong_roles_and_swapped_materials(same_brand):
    source = read_product_value_map(same_brand)
    member = source.members[0]
    proof = member.values["VALUE1"][0]
    different = source.members[1].values["VALUE1"][0].source
    wrong = proof.model_copy(update={"source": different})
    for bad in (dict(editions={}), dict(members=source.members + (member,)),
                dict(members=(member.model_copy(update={"role": "competitor"}), *source.members[1:])),
                dict(members=(member.model_copy(update={"values": {"VALUE1": (wrong,)}}), *source.members[1:]))):
        with pytest.raises((ValueError, RoutingError)):
            project_brand_product_value(same_brand, source.model_copy(update=bad), "测试品牌")


def many_values_for_brand(same_brand, brand):
    # Same display title, different registered codes. Every repeated proof still counts only once per product.
    for sku in ("A", "X", "B"):
        p = same_brand.knowledge.profiles[sku]
        original = next(d for d in p.definitions.values() if d.code == "VALUE1")
        edges = [r for r in p.relations if r.target == original.node]
        for i in range(3, 19):
            code = f"VALUE{i:02}"
            node = "claim:" + code
            p.definitions[node] = original.model_copy(update=dict(code=code, node=node, title="同名" if i < 5 else code,
                                                                  attributes={"weight": 1.0}))
            p.relations.extend(edge.model_copy(update={"target": node}) for edge in edges)
    return read_brand_product_value(same_brand, brand)


def test_every_tie_before_limit_and_different_implementation(same_brand):
    data = many_values_for_brand(same_brand, "测试品牌")
    first = report(data, limit=5)
    assert first.matches == 18 and first.next_offset == 5
    assert len(first.value_breadth.top_codes) == 17 and first.summary.count("同名") == 2
    assert collect_brand_pages([first, report(data, limit=15, offset=5, version=data.version)]) == data.values
    v = data.values[0]
    member = data.members["A"]
    proof = member.member.values[v.definition.code][0]
    key = canonical_hash([v.definition.node, "另一做法"])
    alt = proof.solutions[0].model_copy(update=dict(name="另一做法", solution_id=key, evidence_scope="linked_parameters"))
    changed = proof.model_copy(update={"solutions": (*proof.solutions, alt)})
    values = {**member.member.values, v.definition.code: (changed,)}
    alternate = member.model_copy(update={"member": member.member.model_copy(update={"values": values})})
    second = v.solutions[0].model_copy(update=dict(name="另一做法", code=key, skus=("A",)))
    result = report(data.model_copy(update=dict(members={**data.members, "A": alternate},
        values=(v.model_copy(update={"solutions": (*v.solutions, second)}), *data.values[1:]))))
    row = result.value_breadth.rows[0]
    assert row.with_solution == 2 and [x.sku for x in row.examples] == ["A", "X"]
    assert row.examples[0].solution_index == len(proof.solutions)
    assert "有关联参数" in result.report.findings[2].detail


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language receipt validation needs Node")
def test_brand_mcp_to_card_and_tamper_rejection(same_brand):
    async def collect():
        rows = []
        for sku in ("A", "B", "X"):
            p = same_brand.catalog.products[sku]
            same_brand.catalog.products[sku] = p.model_copy(update={"brand": "甲甲"})
        async with client(application(same_brand, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == VALUE_MAP.name)
            for scope in ({}, {"limit": 1}, {"value_code": "VALUE1", "view": "members"},
                          {"value_code": "VALUE2"}, {"view": "members", "version": same_brand.version, "offset": 1}):
                args = dict(category_code="REFRIGERATOR", brand="甲甲", view="solutions", limit=15) | scope
                response = await session.call_tool(tool.name, args)
                assert not response.isError, response.content
                if not rows:
                    validate(response.structuredContent, tool.outputSchema)
                rows.append([args, response.structuredContent])
            args, d = rows[0]
            for item in d["follow_ups"]:
                query = dict(args, version=d["version"],
                             follow_up={"analysis_id": d["analysis_id"], "question": item["question"]})
                assert (await session.call_tool(tool.name, query)).structuredContent["reply"] == item
                assert (await session.call_tool(tool.name, dict(query, value_code="VALUE1"))).isError
            for bad in (dict(args, brand="非系列名"), dict(args, version="stale"), dict(args, value_code="missing"),
                        dict(args, view="brand"), dict(args, offset=1), dict(args, channel="电商")):
                assert (await session.call_tool(tool.name, bad)).isError
        plain = read_brand_product_value(same_brand, "甲甲")
        rows.append([args, report(add_unknown(plain, 2), limit=15).model_dump(mode="json")])
        many = many_values_for_brand(same_brand, "甲甲")
        rows.append([args, report(many, limit=15).model_dump(mode="json")])
        for sku in ("Y", "Z"):
            p = same_brand.catalog.products[sku]
            same_brand.catalog.products[sku] = p.model_copy(update={"brand": "乙乙"})
        empty = read_brand_product_value(same_brand, "乙乙")
        rows.append([dict(args, brand="乙乙"), report(empty, limit=15).model_dump(mode="json")])
        return rows

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import study from './studies/PR-01.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const rows = JSON.parse(readFileSync(0,'utf8'));
for (const [args,d] of rows) {
  assert.equal(study.verify(d,{args}),true);
  const {primary,optional} = study.present(d,{args});
  assert.ok(primary.length && new Set([...primary,...optional]).size === primary.length+optional.length);
}
const signal = new AbortController().signal;
const [args,data] = rows[0];
const original = '甲甲冰箱反复提供的核心产品价值是什么？';
const read = (tool,q) => {
  assert.equal(tool,'get_product_value_map');
  assert.deepEqual(q,args);
  return captureReceipt(tool,q,structuredClone(data));
};
const pick = (skill,payload) => {
  assert.equal(skill,'catforge-market-map');
  assert.equal(payload.study,'PR-01');
  return 'PICK 0 1 2';
};
const result = await dispatch(original,signal,{read,pick});
const evidence = followEvidence(result);
assert.deepEqual(evidence.order,[2,1,3]);
const card = managerCard(result);
assert.ok(Buffer.byteLength(JSON.stringify(card))<28000);
const visible = JSON.stringify(card.body.elements.filter(e=>e.tag!=='collapsible_panel'));
for (const s of ['甲甲','3/3','移去','厂家','系列待核','仅一款']) assert.ok(visible.includes(s),s);
for (const [i,n] of evidence.order.entries()) {
  const {question,answer}=data.follow_ups[n-1];
  assert.deepEqual(await resolveFollow(evidence,{number:i+1,question},signal,()=>assert.fail()),{question,answer});
}
const fallback=await dispatch(original,signal,{read,pick:()=> 'PICK 999 99 999'});
assert.ok(JSON.stringify(managerCard(fallback)).includes('系列待核'));
for (const mutate of [
  d=>d.brand='other', d=>d.version='old', d=>d.scope.snapshot='stale', d=>d.editions.claim.version='old',
  d=>d.value_breadth.roster.A.series.status='conflicting', d=>d.value_breadth.roster.A.values.VALUE1[0].quote='other',
  d=>d.value_breadth.roster.A.values.VALUE1[0].source.evidence_id='other',
  d=>d.value_breadth.roster.A.values.VALUE1[0].solutions[0].point_node='other',
  d=>d.value_breadth.roster.A.role='competitor', d=>d.value_breadth.rows[0].value.solutions[0].skus.pop(),
  d=>d.value_breadth.rows[0].value.basis='one_series', d=>d.value_breadth.rows[0].after_removal=1,
  d=>d.value_breadth.rows[0].upper_supported=4, d=>d.value_breadth.rows[0].examples[0].sku='B',
  d=>d.value_breadth.mapped=2, d=>d.value_breadth.top_codes.pop(), d=>d.values.reverse(), d=>d.next_offset=1,
  d=>d.report.findings[1].evidence_refs=d.report.findings[0].evidence_refs,
  d=>d.provenance.evidence[1].field_path=d.provenance.evidence[0].field_path,
  d=>d.follow_ups[0].answer='other', d=>d.follow_ups[1].evidence_refs=d.follow_ups[0].evidence_refs,
  d=>d.gaps=[], d=>d.summary='unknown',
]) {
  const changed=structuredClone(data); mutate(changed);
  assert.throws(()=>study.verify(changed,{args}),String(mutate));
}
for(const override of [{brand:'乙乙'},{category_code:'TV'},{view:'members'},{value_code:'VALUE1'},
  {limit:1},{offset:1},{version:'old'},{rank_by:'units'},{channel:'电商'}]) {
  assert.throws(()=>study.verify(data,{args:{...args,...override}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(collect())), text=True)
