"""Deterministic CR-03 checks. All markets, brands and weekly cells below are synthetic."""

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
from catforge_gtm.catalog import Weekly
from catforge_gtm.market_competition import rank_battlefields
from catforge_gtm.market_competition_report import collect_battlefields, competition_report
from catforge_gtm.market_size import read_market_study
from catforge_gtm.market_size_report import CompetitionInput
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def sample(sized, groups):
    """One synthetic brand per SKU. Each group is a list of (brand, prior, current)."""
    study = read_market_study(sized)
    catalog = study.market_map
    x = next(m for m in catalog.members if m.sku == "X")
    segment = catalog.markets[0]
    members, fields, cells = [], [], []
    for i, group in enumerate(groups, 1):
        code = f"M{i}"
        fields.append(segment.fields[0].model_copy(update=dict(code=code, count=len(group), name=f"场{i}")))
        participation = x.fields[0].model_copy(update=dict(code=code))
        for j, (brand, prior, current) in enumerate(group):
            sku = f"{code}:{j}"
            members.append(x.model_copy(update=dict(sku=sku, brand=brand, fields=(participation,))))
            for week, amount in zip(("26W02", "26W03"), (prior, current)):
                if amount is not None:
                    cells.append(Weekly(sku=sku, week=week, channel="电商", quantity=1, amount=amount,
                                        source="test", evidence_id=f"{sku}:{week}"))
    n = len(members)
    segment = segment.model_copy(update=dict(count=n, with_fields=n, fields=tuple(fields), supplement=0))
    catalog = catalog.model_copy(update=dict(members=tuple(members), markets=(segment,), authorized=n, matches=n,
                                             unassigned=0, conflicts=0))
    return study.model_copy(update=dict(market_map=catalog, observations=tuple(cells), channels=("电商",)))


def read(study, **kwargs):
    q = CompetitionInput(category_code="REFRIGERATOR", view="competition", **kwargs)
    return competition_report(study, q)


def test_unrounded_extremes_ties_exclusions_and_conflict_before_paging(sized):
    study = sample(sized, [
        [("A", 50, 51), ("B", 30, 45), ("C", 20, 4)],
        [("D", 0, 70)], [("E", 10, 5), ("F", 1, 5), ("G", 1, 4)],
        [("H", 10, 10)], [(None, 0, 1), ("I", 1, 99)], [("J", 8, 0)], [("K", 1, None)],
    ])
    first = read(study, channel="电商", limit=1)
    group, = first.channel_extremes
    assert group.highest == (1, 3) and group.lowest == (2,) and group.descending == (1, 3, 0, 2)
    assert group.narrowest_gap == (2,) and group.most_rivals == (0, 2)
    assert "差距最小" in first.report.findings[0].detail and "M1、M3接近对手最多" in first.report.findings[0].detail
    assert (group.eligible, group.comparable, group.total) == (4, 2, 7)
    assert [group.rows[i].exclusion for i in group.excluded] == ["unknown_brand", "zero_revenue", "missing_revenue"]
    assert group.rows[1].result.current.lead_gap_pp is None
    assert group.rows[1].result.comparable.change == "unavailable"
    tie = group.rows[2].result.current
    assert tie.leading_brands == ("E", "F") and tie.close_rivals == ("G",) and tie.lead_gap_pp == 0
    assert group.focus == 0 and group.conflicts == (0,)
    row = group.rows[0]
    assert row.result.current.hhi == 4642 and row.result.comparable.hhi_delta == 842
    assert row.head_changes.gap_delta_pp == -14 and row.head_changes.joined == ("B",)
    assert row.result.comparable.change == "closer"
    assert "M2、M4" in first.summary and "M3" in first.summary
    assert "信号有分歧" in first.report.findings[1].detail
    assert "M5因未知品牌" in first.follow_ups[-1].answer
    assert {e.field_path for e in first.provenance.evidence} >= {
        f"/channel_extremes/0/rows/{i}" for i in range(4)}
    pages = [first] + [read(study, channel="电商", limit=2, offset=i, version=first.version) for i in (1, 3, 5)]
    assert collect_battlefields(pages) == read(study, limit=30).battlefields
    for wrong in ([], pages[:-1], pages[1:], [first, *pages], pages[::-1],
                  [first, pages[1].model_copy(update={"version": "old"}), *pages[2:]],
                  [first, pages[1].model_copy(update={"battlefields": pages[1].battlefields[::-1]}), *pages[2:]]):
        with pytest.raises(ValueError):
            collect_battlefields(wrong)
    with pytest.raises(ValueError):
        rank_battlefields((first.battlefields[0],) * 2, "电商")


def test_sample_sensitivity_and_mixed_directions(sized):
    study = sample(sized, [
        [("A", 50, 30), ("B", 40, "23.5"), ("C", 10, "23.3"), ("D", 0, "23.2")],
        [("A", 60, 30), ("B", 40, 70), ("C", None, 100)],
        [("A", 10, 10), ("B", 8, 8)], [("A", 50, 50), ("B", 50, "49.9999")],
    ])
    group, = read(study).channel_extremes
    mixed, changed, same, tiny = group.rows
    assert group.focus == 0 and mixed.result.comparable.change == "mixed"
    assert mixed.head_changes.departed == ("B",) and mixed.head_changes.count_delta == -1
    assert changed.sample_leaders_changed and changed.sample_order_changed and changed.head_changes.leaders_changed
    assert changed.result.comparable.current.leading_brands == ("B",) and changed.result.current.leading_brands == ("C",)
    assert changed.result.comparable.change == "less_close"
    assert same.result.comparable.change == "stable" and same.result.current.close_rivals == ("B",)
    assert tiny.result.current.hhi > 5000 and tiny.head_changes.retained == ("A", "B")
    selected = read(study, market="厨房", fields=["M2"])
    assert not selected.channel_extremes[0].highest and "不作横向排名" in selected.summary
    assert "同款未覆盖全场" in selected.report.findings[1].detail
    assert "结论受样本影响" in selected.report.findings[1].detail
    assert "从A变为B" in selected.report.findings[1].detail


def test_missing_revenue_ties_overlap_and_no_price_bands(sized):
    study = read_market_study(replace(sized, market_bands=None))
    result = read(study)
    assert result.coverage.members == 5 and result.coverage.with_multiple_fields == 1
    assert result.intersections[0].members == 1
    other, current = result.channel_extremes
    assert other.highest == other.lowest == (0, 1)
    assert other.rows[0].result.comparable.previous.hhi is None
    assert not current.eligible and current.focus is None and not current.highest
    assert current.rows[0].result.channel_size.current.revenue_cells == 0
    assert current.rows[0].result.channel_size.current.units_cells == 1
    assert "并列" in result.summary and "缺少销额记录" in result.report.findings[1].detail
    assert "不能判断" in result.follow_ups[1].answer
    assert read(study, channel="电商").channel_extremes == (current,)
    assert read(study, fields=["M1"], market="厨房").coverage.members == 1


def test_wrong_version_duplicate_cells_or_partial_authorization(sized):
    study = read_market_study(sized)
    for kwargs in (dict(week="26W02"), dict(version="stale"), dict(channel="未知"), dict(offset=1),
                   dict(fields=["M1", "M2"], market="厨房")):
        with pytest.raises(ValueError):
            read(study, **kwargs)
    catalog = study.market_map
    for bad in (dict(observations=study.observations * 2), dict(channels=("电商", "电商")),
                dict(weekly_edition=study.weekly_edition.model_copy(update={"version": "b" * 64})),
                dict(market_map=catalog.model_copy(update={"members": catalog.members[:-1]})),
                dict(observations=(study.observations[0].model_copy(update={"sku": "other"}),))):
        with pytest.raises(ValueError):
            read(study.model_copy(update=bad))



@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_mcp_and_card_with_independent_replay(sized):
    async def collect():
        rows = []
        async with client(cli.application(sized, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_market_size")
            for scope in ({}, {"channel": "电商"}, {"market": "厨房", "fields": ["M1"]}, {"week": "26W02"},
                          {"weeks": 2}, {"channel": "另渠道", "limit": 1},
                          {"channel": "另渠道", "limit": 1, "version": sized.version, "offset": 1}):
                args = dict(category_code="REFRIGERATOR", view="competition", weeks=1, limit=30) | scope
                response = await session.call_tool(tool.name, args)
                assert not response.isError
                data = response.structuredContent
                if not rows:
                    validate(data, tool.outputSchema)
                rows.append([args, data])
            args, data = rows[0]
            for item in data["follow_ups"]:
                query = dict(args, version=data["version"],
                             follow_up={"analysis_id": data["analysis_id"], "question": item["question"]})
                assert (await session.call_tool(tool.name, query)).structuredContent["reply"] == item
                assert (await session.call_tool(tool.name, dict(query, channel="电商"))).isError
        study = sample(sized, [[("A", 50, 51), ("B", 30, 45), ("C", 20, 4)], [("D", 0, 70)],
                               [("A", 50, 30), ("B", 40, "23.5"), ("C", 10, "23.3"), ("D", 0, "23.2")],
                               [("A", 10, 5), ("B", 1, 5), ("C", 0, 4)], [(None, 10, 1), ("H", 1, 100)],
                               [("A", 60, 30), ("B", 40, 70), ("C", None, 100)]])
        rows.append([args, read(study, limit=30).model_dump(mode="json")])
        return rows

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import study from './studies/CR-03.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const rows = JSON.parse(readFileSync(0,'utf8'));
for (const [args, data] of rows) {
  assert.equal(study.verify(data,{args}),true);
  assert.equal(study.present(data,{args}).primary.length,data.channel_extremes.length+2);
}
const [args,data] = rows[0];
const signal = new AbortController().signal;
const original = '冰箱哪些价值战场竞争最集中，哪些最分散？';
const read = (tool,q) => {
  assert.equal(tool,'get_market_size');
  assert.deepEqual(q,args);
  return captureReceipt(tool,q,structuredClone(data));
};
const pick = (skill,payload) => {
  assert.equal(skill,'catforge-market-competition');
  assert.equal(payload.study,'CR-03');
  return 'PICK 1 1 2';
};
const result = await dispatch(original,signal,{read,pick});
const evidence = followEvidence(result);
assert.deepEqual(evidence.order,[2,1,3]);
const card = managerCard(result);
const visible = JSON.stringify(card.body.elements.filter(e=>e.tag!=='collapsible_panel'));
for (const s of ['并列','缺少销额记录','同款','HHI']) assert.ok(visible.includes(s),s);
assert.ok(Buffer.byteLength(JSON.stringify(card))<28000);
for (const [i,n] of evidence.order.entries()) {
  const {question,answer}=data.follow_ups[n-1];
  const resolved=await resolveFollow(evidence,{number:i+1,question},signal,()=>assert.fail());
  assert.deepEqual(resolved,{question,answer});
}
const fallback = await dispatch(original,signal,{read,pick:()=> 'PICK 99 99 99'});
assert.ok(JSON.stringify(managerCard(fallback)).includes('缺少销额记录'));
for (const mutate of [
  d=>d.channel_extremes.pop(), d=>d.channel_extremes[0].highest.pop(),
  d=>d.channel_extremes[0].most_rivals.push(0), d=>d.channel_extremes[0].narrowest_gap.push(0),
  d=>d.channel_extremes[0].rows[0].result.current.hhi='9999',
  d=>d.channel_extremes[1].rows[0].result.channel_size.current.revenue='0',
  d=>d.channel_extremes[0].rows[0].result.matched.member_skus[0]='A',
  d=>d.battlefields.reverse(), d=>d.battlefields[0].member_skus.push('A'),
  d=>d.roster.pop(), d=>d.intersections.pop(), d=>d.next_offset=1,
  d=>d.windows.current=['26W02'], d=>d.weekly_edition.version='old', d=>d.version='old',
  d=>d.report.findings[1].evidence_refs=d.report.findings[2].evidence_refs,
  d=>d.provenance.evidence[1].field_path=d.provenance.evidence[2].field_path,
  d=>d.follow_ups[1].answer='other', d=>d.follow_ups[0].evidence_refs=d.follow_ups[1].evidence_refs,
  d=>d.gaps=[], d=>d.summary='全部战场都能比较'
]) {
  const changed=structuredClone(data); mutate(changed);
  assert.throws(()=>study.verify(changed,{args}),String(mutate));
}
for(const override of [{market:'厨房'},{category_code:'TV'},{view:'size'},{weeks:2},{offset:1},{channel:'电商'},
  {week:'26W02'},{fields:['M1']},{version:'old'},{compare_week:'26W01'}]) {
  assert.throws(()=>study.verify(data,{args:{...args,...override}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(collect())), text=True)
