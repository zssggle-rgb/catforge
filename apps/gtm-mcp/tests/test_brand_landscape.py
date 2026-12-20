"""MR-01. Full-market evidence, filtered pages, channel reversals and stable follow-ups."""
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
from catforge_gtm.brand_landscape import BrandLandscape, select_brand_positions
from catforge_gtm.brand_position import read_brand_position
from catforge_gtm.catalog import Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.market_size import read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.semantic import Membership, Profile
from test_knowledge import bundle
from test_market import snap
from test_market_size import brand_sized, sized
from test_transport import client


def tag(data, sku, name):
    item = data.catalog.products[sku]
    data.catalog.products[sku] = item.model_copy(update={"brand": name})


def post(data, sku, channel, units, revenue, week="26W03"):
    others = [r for r in data.catalog.retail[sku] if (r.channel, r.week) != (channel, week)]
    row = Weekly(sku=sku, channel=channel, quantity=units, amount=revenue, week=week, source="fixture",
                 evidence_id=f"{sku}:{channel}:{week}")
    data.catalog.retail[sku] = (*others, row)


@pytest.fixture
def landscape(brand_sized):
    data = brand_sized
    tag(data, "Y", "甲牌")
    tag(data, "Z", "乙牌")
    tag(data, "X", "-")
    for sku in ("Y", "Z"):
        data.knowledge.profiles.setdefault(sku, Profile()).memberships.append(
            Membership(sku=sku, market="客厅", node="market:living", basis="reviewed"))
    data.catalog.retail = {sku: () for sku in "ABXYZ"}
    for channel, amounts in [("专业电商", [20, 60, 20, 80, 920]), ("平台电商", [10, 170, 20, 90, 110])]:
        for sku, qty, amount in zip("ABXYZ", [3, 1, 2, 8, 9], amounts, strict=True):
            post(data, sku, channel, qty, amount)
            post(data, sku, channel, 2, 100, "26W02")
    return replace(data, market_bands=None)


def read(data, **options):
    args = dict(category_code="REFRIGERATOR", view="size", brand="甲牌", brand_landscape=True)
    return get_market_size({"REFRIGERATOR": data}, SizingRequest(**(args | options)))


def test_all_members_first_and_channel_anchors(landscape):
    report = read(landscape, limit=1)
    table = report.landscape
    assert BrandLandscape.model_validate_json(table.model_dump_json()) == table
    assert report.row_count == 10 and report.next_offset == 1 and len(report.rows) == 1
    assert "主力市场有额份额偏弱" in report.summary and "跨渠道方向相反" in report.summary
    assert "缺同版分档" in report.text() and "量额名次不同" in report.text()
    for ch in table.channels:
        assert len(ch.reversals) == 2
        assert table.lines[ch.primary_markets[0]].row.market == "客厅"
        assert table.lines[ch.primary_markets[0]].contribution_pct == (80 if ch.channel == "专业电商" else 90)
        assert table.lines[ch.stronger[0]].row.market == ("厨房" if ch.channel == "专业电商" else "客厅")
        assert table.lines[ch.weaker[0]].row.market == ("客厅" if ch.channel == "专业电商" else "厨房")
    primary = read(landscape, channel="专业电商", market="厨房")
    other = read(landscape, channel="专业电商", market="厨房", brand="乙牌")
    assert primary.rows[0].denominator == other.rows[0].denominator
    assert primary.rows[0].denominator.revenue == 100 and primary.rows[0].brand.revenue == 20
    assert primary.rows[0].brands_with_revenue == 2 and primary.rows[0].revenue_rank == 2
    assert primary.rows[0].units_rank == 1
    base, kitchen, *_ = primary.landscape.lines
    assert base.row.market is None and base.row.denominator.revenue == 1100 and base.row.brand.revenue == 100
    assert kitchen.unidentified.revenue == 20 and kitchen.contribution_pct == 20 and kitchen.thin
    assert kitchen.row.baseline_revenue_share_pct == base.row.brand.revenue_share_pct
    assert kitchen.row.revenue_share_gap_pp == 20 - Decimal(10000) / 1100
    assert all(not line.contribution_pct for line in primary.landscape.lines if line.row.field)
    assert "landscape" not in read(landscape, brand_landscape=False).model_dump()


def test_ties_jump_separate_metrics_and_partially_observed(landscape):
    channel = "专业电商"
    tag(landscape, "X", "丙牌")
    post(landscape, "X", channel, 3, 60)
    kitchen = lambda: read(landscape, channel=channel, market="厨房").rows[0]
    assert kitchen().revenue_rank == 3 and kitchen().units_rank == 1
    post(landscape, "A", channel, 0, None)
    assert kitchen().revenue_rank is None and kitchen().brand.units_share_pct == 0
    assert kitchen().relative_position == "unknown"
    post(landscape, "A", channel, None, 0)
    assert kitchen().units_rank is None and kitchen().brand.revenue_share_pct == 0
    for sku in "ABX":
        post(landscape, sku, channel, 0, 0)
    report = read(landscape, channel=channel, market="厨房")
    assert "零分母指标不判领先" in report.text() and report.rows[0].brand.revenue_share_pct is None
    assert report.rows[0].relative_position == "unknown"


def test_unassigned_and_conflict_are_not_markets(landscape):
    landscape.knowledge.profiles["Y"].memberships.clear()
    profile = landscape.knowledge.profiles["A"]
    profile.memberships.append(Membership(sku="A", market="歧义", node="other", basis="test"))
    report = read(landscape, channel="专业电商")
    ch, = report.landscape.channels
    assert not ch.primary_markets
    assert [(g.source, g.revenue, g.contribution_pct) for g in ch.gaps] == [
        ("unassigned", 80, 80), ("conflict", 20, 20)]
    assert "归属冲突" in report.text() and "未归属" in report.text()


def test_same_roster_evidence_reversal_and_zero_baseline(landscape):
    channel = "专业电商"
    report = read(landscape, channel=channel, brand_comparison=True)
    base = report.landscape.lines[0].change
    assert base.matched_skus == 5 and base.previous.market_revenue == 500 and base.current.market_revenue == 1100
    assert base.previous.revenue_rank == 1 and base.current.revenue_rank == 2
    assert base.revenue_pp == Decimal(10000) / 1100 - 40
    assert "同款5款" in report.text()
    post(landscape, "Y", channel, 2, None, "26W02")
    base = read(landscape, channel=channel, brand_comparison=True).landscape.lines[0].change
    assert base.matched_skus == 4 and base.current.market_revenue == 1020 and base.current.brand.revenue == 20
    for sku in "ABXYZ":
        post(landscape, sku, channel, 1, 0, "26W02")
    base = read(landscape, channel=channel, brand_comparison=True).landscape.lines[0].change
    assert base.revenue_pp is None and base.units_pp is not None
    one = read(landscape, week="26W01", brand_comparison=True)
    assert all(line.change is None for line in one.landscape.lines) and "缺完整对照窗" in one.text()


def test_bound_band_equality_direct_field_and_both_periods(brand_sized):
    report = read(brand_sized, channel="电商", market="厨房", brand_band="高", brand_comparison=True)
    table = report.landscape
    ch, = table.channels
    line = table.lines[ch.selected[0]]
    assert line.row.band == "高" and line.row.brand.revenue == 300 and line.row.denominator.expected_cells is None
    assert line.change.matched_skus == 0 and line.change.revenue_pp is None
    assert line.row.market_growth is None and line.thin and line.contribution_pct is None
    assert "仅供核查" in report.text()
    bands = read(brand_sized, channel="电商", brand_breakdown="price_band").landscape
    assert {bands.lines[i].row.band for i in bands.channels[0].selected} == {"低", "高"}
    by_name = read(brand_sized, brand="丙牌", brand_field="温控", channel="电商")
    assert by_name.landscape == read(brand_sized, brand="丙牌", brand_field="温控", channel="电商", limit=1).landscape
    assert by_name.landscape.lines[by_name.landscape.channels[0].selected[0]].row.field == "M2"
    wrong = replace(brand_sized, market_bands=brand_sized.market_bands.model_copy(update={"period": "25W50"}))
    assert not any(line.row.band for line in read(wrong).landscape.lines)
    with pytest.raises(RoutingError):
        read(brand_sized, market="厨房", brand_band="错误价带")


def test_tied_main_markets_and_incomplete_graph(landscape):
    post(landscape, "A", "专业电商", 2, 80)
    report = read(landscape, channel="专业电商")
    assert len(report.landscape.channels[0].primary_markets) == 2 and "并列最高" in report.summary
    study = read_market_study(landscape)
    raw = read_brand_position(study, "甲牌")
    actual, _ = select_brand_positions(study, "甲牌")
    assert actual == raw
    bad = study.market_map.model_copy(update={"members": study.market_map.members[:-1]})
    with pytest.raises(ValueError, match="不完整"):
        select_brand_positions(study.model_copy(update={"market_map": bad}), "甲牌")
    with pytest.raises(ValueError):
        select_brand_positions(study.model_copy(update={"observations": study.observations * 2}), "甲牌")


@pytest.mark.parametrize("bad", [
    {"brand_breakdown": "field", "brand_band": "高", "market": "厨房"}, {"brand_breakdown": "sku"},
    {"brand": None}, {"view": "competition"}, {"view": "opportunity"}, {"dimension": "brand"},
    {"brand": "同名系列"}, {"brand": "未知品牌"}, {"channel": "错误渠道"}, {"market": "错误市场"},
    {"brand_field": "M9"}, {"brand_band": "高"}, {"brand_field": "M1", "brand_band": "高", "market": "厨房"},
    {"brand_comparison": True, "brand_landscape": False}, {"brand_landscape": "true"}, {"offset": 1},
    {"version": "old"}, {"compare_week": "26W01"}, {"period_comparison": True},
])
def test_ambiguous_or_unpublished_scope(landscape, bad):
    with pytest.raises(ValueError):
        read(landscape, **bad)


def test_serial_mcp_pages_and_original_answers(landscape):
    async def run():
        tool = cli.MARKET_SIZE
        async with client(cli.application(landscape, "fixture")) as session:
            q = dict(category_code="REFRIGERATOR", brand="甲牌", view="size", brand_landscape=True, limit=2)
            validate(q, tool.inputSchema)
            rows = []
            while True:
                item = await session.call_tool(tool.name, q)
                assert not item.isError, item.content
                data = item.structuredContent
                validate(data, tool.outputSchema)
                if not rows:
                    first = data
                assert data["landscape"] == first["landscape"] and data["summary"] == first["summary"]
                assert data["report"] == first["report"] and data["version"] == first["version"]
                rows.extend(data["rows"])
                if data["next_offset"] is None:
                    break
                assert data["next_offset"] == len(rows)
                q.update(version=data["version"], offset=data["next_offset"])
            assert len(rows) == first["row_count"] == 10
            assert [x["row"] for x in data["landscape"]["lines"]] == rows
            for question in data["follow_ups"]:
                follow = dict(analysis_id=data["analysis_id"], question=question["question"])
                answer = await session.call_tool(tool.name, dict(q, follow_up=follow))
                assert answer.structuredContent["reply"] == question
            for changed in [dict(brand="乙牌"), dict(channel="专业电商"), dict(weeks=2), dict(offset=0)]:
                bad = dict(q | changed, follow_up=follow)
                assert (await session.call_tool(tool.name, bad)).isError
    asyncio.run(run())


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_brand_receipts_and_cards(landscape):
    async def receipts():
        cases, replies = [], []
        request = dict(category_code="REFRIGERATOR", brand="甲牌", view="size", brand_landscape=True, weeks=1)
        async with client(cli.application(landscape, "fixture")) as session:
            for patch in [{}, dict(brand="乙牌"), dict(channel="平台电商"), dict(market="厨房", channel="专业电商"),
                          dict(brand_breakdown="field"), dict(brand_breakdown="price_band"),
                          dict(brand_field="M2", limit=1), dict(brand_comparison=True, week="26W03"),
                          dict(week="26W01", brand_comparison=True), dict(brand_band="高", market="厨房")]:
                args = request | patch
                item = await session.call_tool(cli.MARKET_SIZE.name, args)
                assert not item.isError, item.content
                cases.append([args, item.structuredContent])
            first = cases[0][1]
            for question in first["follow_ups"]:
                follow = dict(analysis_id=first["analysis_id"], question=question["question"])
                args = dict(request, version=first["version"], ai=False, follow_up=follow)
                item = await session.call_tool(cli.MARKET_SIZE.name, args)
                assert not item.isError and item.structuredContent["reply"] == question
                replies.append(item.structuredContent)
        return cases, replies

    script = """
        import assert from "node:assert/strict";
        import { readFileSync } from "node:fs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { dispatch } from "./dispatch.mjs";
        import study from "./studies/MR-01.mjs";
        const [cases, replies] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, row] of cases) assert.equal(study.verify(row, { args }), true);
        const [args, row] = cases[0];
        for (const mutate of [
          d => d.rows.pop(), d => d.rows.reverse(), d => d.next_offset += 1, d => d.row_count -= 1,
          d => d.brand_name = "乙牌", d => d.windows.current.pop(), d => d.version = "wrong",
          d => d.landscape.lines.pop(), d => d.landscape.lines.at(-1).row.channel = "错误渠道",
          d => d.landscape.lines[0].row.denominator.revenue = "100", d => d.landscape.channels.reverse(),
          d => d.landscape.lines[1].row.brand.revenue = "0", d => d.landscape.lines[2].row.units_rank++,
          d => d.landscape.channels[0].primary_markets = [], d => d.landscape.channels[0].reversals.pop(),
          d => d.landscape.lines[2].row.weekly_evidence_sha256 = "a".repeat(64),
          d => d.report.findings[1].evidence_refs = d.report.findings[0].evidence_refs,
          d => d.follow_ups[0].answer = "换答", d => d.follow_ups[0].evidence_refs = ["E2"],
          d => d.provenance.evidence[2].field_path = "/rows/1", d => d.gaps.push("伪缺口"),
        ]) {
          const changed = structuredClone(row);
          mutate(changed);
          assert.throws(() => study.verify(changed, { args }));
        }
        for (const patch of [{ brand: "乙牌" }, { view: "portfolio" }, { market: "厨房" }, { channel: "专业电商" },
           { weeks: 2 }, { brand_comparison: true }, { brand_field: "M2" }, { version: "stale" }, { offset: 5 }])
          assert.throws(() => study.verify(row, { args: { ...args, ...patch } }));
        const signal = new AbortController().signal;
        const brief = await dispatch("甲牌冰箱主要在哪些市场有地位？", signal, {
          read(tool, query) {
            assert.equal(tool, "get_market_size");
            assert.deepEqual(query, args);
            return captureReceipt(tool, query, structuredClone(row));
          },
          pick(skill, payload) {
            assert.equal(skill, "catforge-market-map");
            assert.equal(payload.study, "MR-01");
            return "PICK 0 1 1";
          },
        });
        assert.equal(brief.actionSource, "agent");
        const card = JSON.stringify(managerCard(brief));
        for (const s of ["专业电商", "平台电商", "品类基线", "客厅", "厨房", "主力市场", "量额名次不同",
          "跨渠道方向相反", "品牌未知", "缺同版分档依据", "已归属销额最高", "80.00%"]) assert.ok(card.includes(s), s);
        const proof = followEvidence(brief);
        assert.ok(proof && brief.followUps.length);
        for (const [i, item] of brief.followUps.entries()) {
          const chosen = { number: i+1, question: item.question };
          const original = replies.find(r => r.reply.question === item.question);
          const read = (tool, query) => {
            assert.deepEqual(query, { ...args, version:row.version, ai:false,
              follow_up: { analysis_id:row.analysis_id, question:item.question } });
            return captureReceipt(tool, query, structuredClone(original));
          };
          assert.deepEqual(await resolveFollow(proof, chosen, signal, () => assert.fail()), item);
          assert.deepEqual(await resolveFollow(structuredClone(proof), chosen, signal, read), item);
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
