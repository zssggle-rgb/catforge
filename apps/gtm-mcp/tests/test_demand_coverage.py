"""Joint question, synthetic receipts only. The isolated full graph has a separate acceptance pass."""

import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli, demand_coverage
from catforge_gtm.consumer_map_report import ConsumerMapRequest, consumer_map_handler
from catforge_gtm.demand_coverage import CoverageStudy, _priorities, project_coverage
from catforge_gtm.demand_coverage_report import collect_coverage_pages, describe_coverage
from test_layout_findings import bundle, change, linked, maps, sized, snap, valued  # noqa: F401
from test_transport import client

ARGS = dict(category_code="REFRIGERATOR", view="demand_coverage", weeks=1, limit=5)


@pytest.fixture
def paired_layout(linked):
    left, right = (linked.knowledge.profiles[s] for s in ("A", "X"))
    for k in ("U1", "S"):
        right.definitions[k] = left.definitions[k]
    for edge in left.relations:
        if edge.name == "使用场景":
            right.relations.append(edge.model_copy(update={"source": right.questions[0].node}))
        elif edge.name == "归入通用场景":
            right.relations.append(edge)
    return linked


def query(snapshot, **kwargs):
    return consumer_map_handler({"REFRIGERATOR": snapshot})(ConsumerMapRequest(**(ARGS | kwargs)))


def test_full_channel_first_role_sets_overlap_and_ties(paired_layout):
    report = query(paired_layout)
    page = report.consumer_map
    assert page.total == 3 and len(page.roster) == 5
    other, retail = page.channels
    assert other.associated.current.revenue == 140 and not other.bands_available
    assert other.associated.current.revenue_cells == 1 and other.associated.current.expected_cells == 2
    assert retail.associated.current.revenue == 800 and retail.associated.current.units == 7
    assert retail.unclassified.skus == ("B", "Y", "Z") and retail.assigned["A"] == "高"
    first, second, third = page.groups
    assert first.need == "task:b" and first.sales[1].own.current.revenue == 300
    assert first.sales[1].reference.current.revenue == 500 and first.sales[1].unanswered.skus == ()
    assert first.sales[1].complete.skus == ("A", "X")
    assert first.sales[1].removed == "X" and first.sales[1].remaining.skus == ("A",)
    assert any(b.status == "covered" for b in first.sales[1].bands)
    assert any(b.partial == ("A",) for b in second.sales[1].bands)
    assert not any(b.investigate for b in second.sales[1].bands)
    assert retail.reference_only in (second.key, third.key) and retail.positive == 3
    assert retail.overlap.shared.skus == retail.overlap.same_question_skus == ("X",)
    assert retail.overlap.union.skus == ("A", "X")
    assert second.sales[1].increment.rank == third.sales[1].increment.rank == 2
    assert second.sales[1].increment.additional_skus == third.sales[1].increment.additional_skus == ()
    assert retail.tied_totals[0].additional_skus == ()
    assert other.tied_totals[0].additional_skus == ("A", "X")
    assert len(report.follow_ups) == 3 and "成交依赖单款" in report.follow_ups[-1].answer


def test_missing_scene_not_borrowed_and_unknown_supply(linked):
    page = query(linked, channel="电商").consumer_map
    one, = page.groups
    assert one.sales[0].associated.skus == ("A",) and one.sales[0].reference.skus == ()
    assert page.missing["缺客群、场景或唯一适用关系"][0].sku == "X"
    linked.knowledge.versions.pop("claim")
    result = query(linked)
    assert not result.consumer_map.value_evidence and "缺同版产品价值" in result.gaps[0]
    assert result.consumer_map.groups[0].sales[0].unanswered.skus == ("A",)


def test_no_cross_standard_or_cartesian_product(linked):
    product, index, consumer = maps(linked)
    profile = consumer.members["A"]
    q = profile.needs[0]
    criterion = q.criteria[0]
    response = criterion.responses[0]

    def alter(**kwargs):
        member = profile.model_copy(update={"needs": (q.model_copy(update=kwargs),)})
        demand = consumer.model_copy(update={"members": consumer.members | {"A": member}})
        return project_coverage(linked, product, index, demand)

    restricted = criterion.model_copy(update={"local_audiences": {"other": "另一个客群"}})
    no_proof = response.model_copy(update={"quotes": ()})
    unknown = criterion.model_copy(update={"node": "eligible", "responses": (no_proof,)})
    result = alter(criteria=(restricted, unknown))
    path, = result.groups[0].paths
    assert path.criterion == "eligible" and not path.proofs
    assert result.groups[0].sales[1].unanswered.skus == ("A",)
    other = q.audiences[0].model_copy(update={"local": "other", "tags": (
        q.audiences[0].tags[0].model_copy(update={"code": "other"}),)})
    second = q.scenes[0].model_copy(update={"node": "extra", "tags": (
        q.scenes[0].tags[0].model_copy(update={"code": "winter"}),)})
    general = criterion.model_copy(update={"local_audiences": {}})
    assert not alter(audiences=(*q.audiences, other), scenes=(*q.scenes, second), criteria=(general,)).groups
    assert not alter(criteria=(restricted,)).groups
    with pytest.raises(ValueError):
        project_coverage(linked, product.model_copy(update={"version": "stale"}), index, consumer)
    member, *rest = product.members
    bad = member.model_copy(update={"role": "competitor"})
    with pytest.raises(ValueError):
        project_coverage(linked, product.model_copy(update={"members": (bad, *rest)}), index, consumer)


def test_unbanded_multiperiod_and_zero_vs_unknown(paired_layout):
    snap = replace(paired_layout, market_bands=None)
    change(snap, "X", amount=None)
    report = query(snap, channel="电商")
    assert "未分档" in report.text()
    channel, = report.consumer_map.channels
    assert not channel.priority and not channel.assigned and channel.units_only == 2
    assert channel.associated.current.revenue == 300 and channel.associated.current.units == 7
    assert channel.associated.current.revenue_cells == 1 and channel.associated.current.units_cells == 2
    assert not any(g.sales[0].bands for g in report.consumer_map.groups)
    change(snap, "X", amount=Decimal(0), quantity=Decimal(0))
    two = query(paired_layout, weeks=2, channel="电商")
    assert "一个业务周" in two.gaps[0] and not two.consumer_map.channels[0].bands_available
    assert two.consumer_map.groups[0].sales[0].reference.current.revenue == 0
    assert two.consumer_map.channels[0].associated.current.revenue == 460
    assert two.consumer_map.channels[0].units_only == 0


def test_pages_do_not_recompute_or_change_scope(paired_layout, monkeypatch):
    from catforge_gtm import consumer_map_report as module
    original, calls = module.read_coverage, []

    def counted(*args):
        calls.append(args[2:])
        return original(*args)

    monkeypatch.setattr(module, "read_coverage", counted)
    fetch = consumer_map_handler({"REFRIGERATOR": paired_layout})
    q = ConsumerMapRequest(**(ARGS | {"limit": 1}))
    first = fetch(q)
    rows = collect_coverage_pages(first, q, fetch, limit=2)
    assert len(rows) == 3 and len(calls) == 1 and first.consumer_map.total == 3
    for fn in (lambda _: first, lambda x: fetch(x.model_copy(update={"offset": 2})),
               lambda x: fetch(x.model_copy(update={"channel": "电商"})),
               lambda x: fetch(x).model_copy(update={"analysis_id": "changed"})):
        with pytest.raises(ValueError):
            collect_coverage_pages(first, q, fn)
    for bad in ({"version": "old"}, {"channel": "未发布"}, {"offset": 1}, {"layout_insights": True},
                {"section": "members"}, {"group": "task:b"}, {"compare_week": "26W01"}, {"rank_dimension": "scene"}):
        with pytest.raises(ValueError):
            fetch(ConsumerMapRequest(**(ARGS | bad)))
    # Same release and period, but the earlier reader's evidence grant no longer applies.
    paired_layout.catalog.grant = paired_layout.catalog.grant.model_copy(update={"evidence": False})
    with pytest.raises(ValueError):
        fetch(q)


def test_no_published_channel_is_distinct_from_missing_observations(paired_layout):
    paired_layout.catalog.retail.clear()
    with pytest.raises(ValueError, match="没有已发布的成交渠道"):
        query(replace(paired_layout, market_bands=None))
    # A channel with a published basis and no reported amounts can still show the linked SKUs.
    report = query(paired_layout)
    result, = report.consumer_map.channels
    assert result.positive == 0 and not result.priority and not result.leaders
    assert result.associated.skus == ("A", "X") and result.associated.current.revenue is None
    assert result.associated.current.revenue_cells == 0 and result.associated.current.expected_cells == 2
    assert "双方均有同题回应" in report.text() and "销额未知" in report.text()
    assert "不能判断同档缺口" in report.text()


def supported(monkeypatch):
    direct = demand_coverage._response_proofs

    def supported_responses(*args):
        for i, proof in direct(*args):
            yield i, proof.model_copy(update={"support": "本规格可核", "prerequisites": ("同环境",),
                                              "evidence_scope": "linked_parameters"})

    monkeypatch.setattr(demand_coverage, "_response_proofs", supported_responses)


def test_banded_requires_paid_same_sku_and_keeps_every_tie(paired_layout, monkeypatch):
    supported(monkeypatch)
    page = query(paired_layout, channel="电商").consumer_map
    result, = page.channels
    assert len(result.priority) == 2 and all(p.value == "VALUE2" and p.reference.skus == ("X",)
                                             and p.reference.current.revenue == 500 for p in result.priority)
    assert {p.group for p in result.priority} == {g.key for g in page.groups[1:]}
    for qty, amount in ((None, 500), (0, 500), (4, None), (4, 0)):
        change(paired_layout, "X", quantity=Decimal(qty) if qty is not None else None,
               amount=Decimal(amount) if amount is not None else None)
        report = query(paired_layout, channel="电商")
        assert not report.consumer_map.channels[0].priority and "优先核查" not in report.text()
        assert report.consumer_map.groups[1].sales[0].reference.skus == ("X",)


def test_card_uses_the_winning_cell_not_the_first_band(paired_layout, monkeypatch):
    supported(monkeypatch)
    study = project_coverage(paired_layout, *maps(paired_layout), "电商")
    channel, = study.header.channels
    group = study.groups[1]
    row, = group.sales
    template = next(b for b in row.bands if b.investigate)
    low = template.model_copy(update={"market": "甲市场", "band": "甲档", "reference": ("Y",)})
    high = template.model_copy(update={"market": "乙市场", "band": "乙档"})
    for cells in ((low, high), (high, low)):
        for amount in (100, 900):
            def observe(skus):
                t = row.reference.current.model_copy(update={"revenue": Decimal(900 if skus == ("X",) else amount)})
                return row.reference.model_copy(update={"current": t, "skus": skus})
            changed = row.model_copy(update={"bands": cells})
            winners = _priorities({group.key: changed}, observe, {"VALUE2": "模拟价值"})
            assert {p.market for p in winners} == ({"乙市场"} if amount == 100 else {"甲市场", "乙市场"})
            header = study.header.model_copy(update={"channels": (channel.model_copy(update={"priority": winners}),)})
            body = describe_coverage(CoverageStudy(header=header, groups=study.groups),
                                     ConsumerMapRequest(**ARGS, channel="电商")).report.findings[0].detail
            assert "乙市场" in body and "乙档" in body and "900元" in body and "模拟价值" in body
            assert ("甲市场" in body) == ("并列优先" in body) == (amount == 900)


@pytest.mark.skipif(not shutil.which("node"), reason="Node needed for the installed adapter")
def test_sdk_card_evidence_and_original_answers(paired_layout, monkeypatch):
    supported(monkeypatch)
    for sku, rows in paired_layout.catalog.retail.items():
        paired_layout.catalog.retail[sku] = tuple(r.model_copy(update={"channel": "专业电商"}) if r.channel == "电商"
                                                  else r for r in rows)
    bands = paired_layout.market_bands.model_copy(update={"channels": ("专业电商",)})

    async def run():
        receipts = []
        for basis in (bands, None):
            async with client(cli.application(replace(paired_layout, market_bands=basis), "fixture")) as session:
                tool = next(t for t in (await session.list_tools()).tools if t.name == "get_consumer_map")
                for args in (ARGS | {"channel": "专业电商"}, ARGS):
                    validate(args, tool.inputSchema)
                    result = await session.call_tool(tool.name, args)
                    assert not result.isError, result.content
                    data = result.structuredContent
                    validate(data, tool.outputSchema)
                    receipts.append((args, data))
                    for item in data["follow_ups"]:
                        follow = dict(analysis_id=data["analysis_id"], question=item["question"])
                        q = args | dict(version=data["version"], follow_up=follow)
                        response = await session.call_tool(tool.name, q)
                        assert response.structuredContent["reply"] == item
                        assert (await session.call_tool(tool.name, q | {"channel": "另渠道"})).isError
        return receipts

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import study from './studies/CI-03.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const rows = JSON.parse(readFileSync(0, 'utf8'));
const signal = new AbortController().signal;
for (const [args, data] of rows) {
  assert.equal(study.verify(data, {args}), true);
  const prompt = (args.channel ? "只看专业电商，" : "") + "在冰箱市场，哪些人群和场景对应的需求有成交规模？哪些已有我品，哪些被对手占据？";
  const result = await dispatch(prompt, signal, {
    read: (name, q) => {
      assert.equal(name, "get_consumer_map");
      assert.deepEqual(q, args);
      return captureReceipt(name, q, structuredClone(data));
    },
    pick: (skill, payload) => {
      assert.equal(skill, "catforge-consumer-demand");
      assert.equal(payload.study, "CI-03");
      return "PICK 1 1 2";
    }
  });
  const card = JSON.stringify(managerCard(result));
  assert.ok(Buffer.byteLength(card) < 28000 && card.includes("同题回应") && card.includes("跨组去重"));
  assert.equal(card.includes("另渠道"), !args.channel);
  assert.equal(card.includes("并列优先"), data.consumer_map.channels.some(c => c.priority.length));
  if (!data.consumer_map.band_basis) assert.ok(card.includes("未分档") && !card.includes("优先核查"));
  const source = followEvidence(result);
  assert.deepEqual(source.order, [2, 1, 3]);
  for (const [i, n] of source.order.entries()) {
    const {question, answer} = data.follow_ups[n - 1];
    assert.deepEqual(await resolveFollow(source, {number:i + 1,question}, signal, () => assert.fail()), {question,answer});
  }
}
const [args, original] = rows[0];
for (const modify of [
  d => d.consumer_map.channels[0].priority[0].market = "另一市场",
  d => d.consumer_map.channels[0].priority[0].band = "另一档",
  d => d.consumer_map.channels[0].priority[0].reference.skus = ["A"],
  d => d.consumer_map.channels[0].priority.pop(),
  d => d.consumer_map.groups[0].scene.code = "winter",
  d => d.consumer_map.groups[0].paths[0].scene_node = "邻题",
  d => d.consumer_map.groups[0].paths[0].response_index++,
  d => d.consumer_map.groups[0].paths[0].proofs[0].criterion = "另一标准",
  d => d.consumer_map.groups[0].sales[0].reference.current.revenue = "0",
  d => d.consumer_map.groups[0].sales[0].associated.skus.pop(),
  d => d.consumer_map.groups.pop(),
  d => d.consumer_map.roster.A.role = "competitor",
  d => d.provenance.evidence[0].field_path = "/consumer_map/examples",
  d => d.report.findings[0].evidence_refs = d.report.findings[1].evidence_refs,
  d => d.follow_ups[0].answer = "改写原答",
  d => d.gaps.pop()
]) {
  const data = structuredClone(original);
  modify(data);
  assert.throws(() => study.verify(data,{args}),String(modify));
}
for (const change of [{channel:"另渠道"}, {week:"26W02"}, {category_code:"TV"}, {version:"stale"},
  {limit:20}, {view:"demand"}, {view:"layout"}, {rank_dimension:"scene"}, {group:"task:b"}]) {
  assert.throws(() => study.verify(original,{args:{...args,...change}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(run())), text=True)
