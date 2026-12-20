"""BA-03: actual research, MCP and host projection on deterministic synthetic rows."""

import asyncio
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.catalog import Weekly
from catforge_gtm.consumer_map import read_consumer_map
from catforge_gtm.environment_changes import group_direction
from catforge_gtm.market_environment import read_environment
from catforge_gtm.market_size import read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from test_consumer_map import _link_tasks
from test_knowledge import bundle
from test_market import snap
from test_market_environment import _prepared
from test_market_size import sized
from test_product_diagnosis import with_history
from test_transport import client


QUERY = dict(category_code="REFRIGERATOR", view="environment", weeks=4)


def _facts(sized, series):
    _link_tasks(sized)
    snapshot = with_history(sized)
    snapshot.catalog.retail = {
        sku: tuple(Weekly(sku=sku, week=f"26W{i:02d}", channel="电商", quantity=int(value != 0),
                          amount=value, source="fixture", evidence_id=f"{sku}:{i}")
                   for i, value in enumerate(values, 1) if value != "-")
        for sku, values in series.items()
    }
    return snapshot


def _report(snapshot, **values):
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**(QUERY | values)))


def test_reporting_and_declining_but_gaining_rival(sized):
    snapshot = _facts(sized, {"A": [20]*4 + [15, 15, 15, 17], "X": [5]*4 + [4, 4, 5, 5],
                              "B": ["-"]*7 + [30]})
    result = _report(snapshot)
    row = result.changes[0]
    assert [g.members for g in row.reporting.groups] == [2, 1, 0, 0, 2]
    assert row.reporting.observed_delta.revenue == 10
    assert row.reporting.reporting_delta.revenue == 30 and row.market.revenue_delta == -20
    assert row.reporting.conflicts == ("revenue",)
    assert not result.shifts[0].channels[0].gaining_rivals
    rival, = row.rivals
    assert rival.movement.revenue_delta == -2 and rival.movement.share_delta_pp == Decimal("2.5")
    assert row.own_position == "lost_share" and row.own.share_delta_pp == Decimal("-2.5")
    assert not result.reviews[0].urgent
    assert "缩额但份额提高" in result.report.findings[0].detail and "先核报送" in result.summary
    assert "增额最多" not in result.summary
    assert result.overlap_pairs == result.demand_overlap_pairs == 1 and result.unclassified_demand_members == 4
    assert len(result.reviews[3].losses) == 2
    assert "并列" in result.report.findings[3].detail
    del snapshot.catalog.retail["B"]
    after = _report(snapshot).changes[0]
    assert after.market == row.market and after.reporting.reporting_delta.revenue == 0
    assert not after.reporting.conflicts


def test_partial_rows_null_and_zero_differ(sized):
    snapshot = _facts(sized, {"A": [0]*4 + [1]*4, "X": [10]*7 + [None], "B": [12, 10]})
    result = _report(snapshot)
    row = result.changes[0]
    assert [g.members for g in row.reporting.groups] == [1, 0, 1, 1, 2]
    assert row.reporting.groups[3].current.revenue_cells == 3
    assert row.market.previous_revenue == 0 and row.market.revenue_delta == 4
    assert row.direction == "unknown" and row.own_position == "unknown"
    assert row.observed.growth.revenue_pct is None
    assert row.reporting.reporting_delta.revenue == -32 and "分母或齐报不足" in result.report.findings[3].detail
    first = _report(snapshot, week="26W01", weeks=1)
    assert not first.windows.previous and first.changes[0].contrast is None
    assert first.changes[0].market.current_revenue is None
    assert "缺前期" in first.summary and "缺前窗" in first.follow_ups[0].answer
    assert not first.reviews[3].losses and not first.reviews[3].gains


def test_short_reversal_common_roster_and_paging(sized):
    snapshot = _facts(sized, {"A": [25]*4 + [8, 8, 8, 20], "X": [10]*4 + [20]*4, "B": ["-"]*6 + [5, 6]})
    data = _report(snapshot, channel="电商", limit=1)
    assert data.reviews[0].urgent == (0,)
    need = data.reviews[3]
    assert need.short_only == need.reversals == need.indices
    item = data.changes[need.indices[0]]
    assert item.direction == "contraction"
    assert item.contrast.short.direction == "expansion" and item.contrast.membership_changed
    assert item.contrast.short.scope_skus == 3 and item.contrast.common_short.scope_skus == 2
    assert item.contrast.common_reversed_metrics == ("revenue_delta", "weight_delta_pp")
    assert "共同名单" in data.report.findings[3].detail and "控制电费" in data.follow_ups[2].answer
    page = _report(snapshot, channel="电商", limit=1, offset=data.total_shifts-1, version=data.version)
    assert data.next_offset == 1 and page.next_offset is None
    assert (page.changes, page.summary, page.report.findings) == (data.changes, data.summary, data.report.findings)
    assert page.analysis_id != data.analysis_id
    select = _report(snapshot, market="厨房", fields=["M1"])
    assert select.coverage.members == 1 and select.own_members == 0
    assert not select.reviews[3].indices and "未覆盖" in select.report.findings[3].detail
    assert all(r.direction == "same_scope" and not r.competition for r in select.changes)
    assert select.changes[select.reviews[2].leaders[0]].key == "M1"
    assert all(data.changes[i].competition.skus == 1 for i in data.reviews[2].indices)
    explicit = _report(snapshot, weeks=1, week="26W08", compare_week="26W02")
    assert explicit.windows.previous == ("26W02",) and explicit.changes[0].contrast.prior_week == "26W07"
    snapshot.catalog.retail["A"] += (snapshot.catalog.retail["A"][6],)
    with pytest.raises(ValueError, match="重复"):
        _report(snapshot, weeks=1, week="26W08", compare_week="26W02")


def test_moving_market_changes_denominator_and_rival_not_benefiting(sized):
    snapshot = _facts(sized, {"A": [10]*4 + [30]*4, "X": [10]*4 + [15]*4, "B": [20]*4 + [10]*4})
    product = snapshot.knowledge.profiles["B"]
    product.memberships[-1] = product.memberships[-1].model_copy(update={"market": "客厅"})
    result = _report(snapshot)
    assert {result.changes[i].direction for i in result.reviews[1].indices} == {"expansion", "contraction"}
    assert "增额但失份额" in result.report.findings[1].detail
    assert result.changes[0].rivals[0].movement.share_delta_pp > 0
    kitchen, living = (_report(snapshot, market=name) for name in ("厨房", "客厅"))
    assert kitchen.changes[0].market.current_revenue == 180 and living.changes[0].market.current_revenue == 40
    assert kitchen.changes[0].rivals[0].movement.share_delta_pp < 0
    assert not living.changes[0].rivals
    assert kitchen.changes[kitchen.reviews[1].indices[0]].direction == "same_scope"


@pytest.mark.parametrize("delta,weight,expected", [
    (Decimal(".0001"), 1, "expansion"), (-2, 1, "resilient"), (1, -2, "lagging"),
    (-1, -1, "contraction"), (0, 1, "flat"), (1, 0, "flat"), (1, None, "unknown"),
])
def test_classification_before_rounding(delta, weight, expected):
    assert group_direction(delta, weight, False) == expected


def test_reject_swapped_groups_rosters_and_week_rows(sized):
    snapshot = _prepared(sized)
    study, consumer = read_market_study(snapshot), read_consumer_map(snapshot)
    a, b = consumer.groups
    for patch in (dict(groups=(a.model_copy(update={"skus": ("X",)}), b)),
                  dict(groups=(a.model_copy(update={"label": b.label}), b)),
                  dict(members={}), dict(ungrouped=("A",)), dict(intersections=()), dict(version="other")):
        with pytest.raises(ValueError):
            read_environment(snapshot, study, consumer.model_copy(update=patch))
    snapshot.catalog.retail["A"] = snapshot.catalog.retail["A"][:-1]
    with pytest.raises(ValueError, match="周行不一致"):
        read_environment(snapshot, study, consumer)


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required for host receipt checks")
def test_environment_mcp_dispatch_and_original_followups(sized):
    async def receipts():
        snapshot = _facts(sized, {"A": [25]*4 + [8, 8, 8, 20], "X": [10]*4 + [20]*4, "B": ["-"]*6 + [5, 6]})
        for sku, rows in snapshot.catalog.retail.items():
            snapshot.catalog.retail[sku] = rows + tuple(
                r.model_copy(update={"channel": "另渠道", "evidence_id": "other:" + r.evidence_id,
                                     "amount": Decimal(100) if sku == "A" else r.amount}) for r in rows)
        cases, replies = [], []
        async with client(cli.application(snapshot, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)

            async def read(**patch):
                args = QUERY | patch
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content[0].text[:200]
                return args, result.structuredContent

            cases.append(await read())
            data = cases[0][1]
            validate(data, tool.outputSchema)
            for q in data["follow_ups"]:
                _, result = await read(version=data["version"], ai=False, follow_up=dict(
                    analysis_id=data["analysis_id"], question=q["question"]))
                assert result["reply"] == q
                replies.append(result)
            cases.append(await read(channel="电商", week="26W08", compare_week="26W02", weeks=1))
            cases.append(await read(channel="电商", version=data["version"], limit=1, offset=2))
            cases.append(await read(market="厨房", fields=["M1"]))
            cases.append(await read(week="26W01", weeks=1))
            for patch in [dict(version="old"), dict(channel="门店"), dict(compare_week="26W07"),
                          dict(market="厨房", fields=["M5"]), dict(offset=1), dict(weeks=14)]:
                assert (await session.call_tool(tool.name, QUERY | patch)).isError
        return cases, replies

    script = """
        import { readFileSync } from "node:fs";
        import assert from "node:assert/strict";
        import { dispatch } from "./dispatch.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import { skillInstructions } from "./runtime.mjs";
        const { default: study } = await import("./studies/BA-03.mjs");
        const [cases, replies] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, data] of cases) assert.equal(study.verify(data, { args }), true);
        const [args, data] = cases[0];
        for (const change of [
          d => d.scope.snapshot = "x", d => d.version = "old", d => d.weekly_edition.version = "old",
          d => d.channels[0] = "店铺", d => d.changes[0].channel = "门店", d => d.next_offset = 3,
          d => d.changes[0].reporting.groups.reverse(), d => d.reviews[7].leaders.reverse(),
          d => d.changes[0].own.current_revenue = "1", d => d.changes[1].rivals[0].movement.share_delta_pp = "0",
          d => d.changes[3].contrast.last_week = "26W06", d => d.shifts[0].members.pop(),
          d => d.source_methods["CR-03"] = "1.0", d => d.windows.current.reverse(),
          d => d.provenance.evidence[0].field_path = "/changes/1", d => d.gaps.pop(),
          d => d.report.findings[3].evidence_refs = d.report.findings[2].evidence_refs,
          d => d.follow_ups[2].answer = "换答", d => d.follow_ups.reverse(),
        ]) {
          const bad = structuredClone(data);
          change(bad);
          assert.throws(() => study.verify(bad, { args }));
        }
        for (const patch of [{version:"old"}, {channel:"平台电商"}, {market:"厨房"}, {brand:"甲"}, {offset:2},
          {category_code:"TV"}, {weeks:1}, {week:"26W06"}, {compare_week:"26W03"}, {view:"size"}])
          assert.throws(() => study.verify(data, {args:{...args,...patch}}));
        const signal = new AbortController().signal;
        const ask = draft => dispatch("最近四周冰箱市场、需求和竞争发生了什么变化？", signal, {
          read(tool, query) {
            assert.equal(tool, "get_market_size");
            assert.deepEqual(query, args);
            return captureReceipt(tool, query, structuredClone(data));
          },
          pick(skill, input) {
            assert.equal(skill, "catforge-market-map");
            assert.equal(input.study, "BA-03");
            assert.match(skillInstructions(skill, input.study), /BA-03 市场、需求与竞争变化/);
            assert.doesNotMatch(JSON.stringify(input), /members_sha256|evidence_ids|weekly_edition|analysis_id/);
            return draft;
          },
        });
        const brief = await ask("PICK 1 1 3");
        assert.equal(brief.question, "BA-03");
        assert.equal(brief.actionSource, "agent");
        assert.equal((await ask("PICK 8 8 8")).actionSource, "default");
        const card = JSON.stringify(managerCard(brief));
        for (const text of ["全范围", "基础市场", "价值战场", "需求关联货品", "共同名单", "仅末周双升",
          "对手双升", "非可比记录", "控制电费", "需求待归", "偏好改变"]) assert.ok(card.includes(text), text);
        assert.doesNotMatch(card, /members_sha256|analysis_id|weekly_edition/);
        const proof = followEvidence(brief);
        assert.ok(proof && brief.followUps[0].question === data.follow_ups[2].question);
        for (const [i, item] of brief.followUps.entries()) {
          const choice = {number:i + 1, question:item.question};
          const source = replies.find(r => r.reply.question === item.question);
          const read = (tool, query) => {
            assert.deepEqual(query, {...args, version:data.version, ai:false,
              follow_up:{analysis_id:data.analysis_id, question:item.question}});
            return captureReceipt(tool, query, structuredClone(source));
          };
          assert.deepEqual(await resolveFollow(proof, choice, signal, () => assert.fail()), item);
          assert.deepEqual(await resolveFollow(structuredClone(proof), choice, signal, read), item);
          const changed = await resolveFollow(structuredClone(proof), choice, signal, (tool, query) => {
            const bad = structuredClone(source);
            bad.reply.answer = "换答";
            return captureReceipt(tool, query, bad);
          });
          assert.ok(changed.clarification);
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
