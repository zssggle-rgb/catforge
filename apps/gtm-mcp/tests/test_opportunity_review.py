"""MR-02. Coverage sensitivity, overlapping positions, fixed-brand arithmetic and delivery."""
import asyncio
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.brand_opportunity import OpportunityRules, read_brand_opportunity
from catforge_gtm.market_size import read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.opportunity_review import OpportunityReview, prioritize_opportunities
from test_brand_landscape import landscape, post
from test_knowledge import bundle
from test_market import snap
from test_market_size import brand_sized, sized
from test_transport import client

REQUEST = dict(category_code="REFRIGERATOR", view="opportunity", brand="甲牌", weeks=1, opportunity_review=True)
PRO = "专业电商"


def read(data, **patch):
    return get_market_size({"REFRIGERATOR": data}, SizingRequest(**(REQUEST | patch)))


def test_whole_screen_within_channel_medians_and_lost_share(landscape):
    first = read(landscape, limit=1)
    review = first.review
    assert OpportunityReview.model_validate_json(review.model_dump_json()) == review
    assert first.row_count == len(review.entries) == 8 and len(first.rows) == first.next_offset == 1
    pro, platform = review.channels
    assert pro.access == platform.access == "unverified" and not platform.candidates
    assert platform.strong_slow and pro.candidates == pro.losing_share == (0,)
    assert pro.capacity_floor == 550 and pro.previous_median == 250
    assert pro.strong_slow and pro.incomplete and len(pro.selected) == 3
    entry = review.entries[0]
    assert entry.low_base and entry.cautions == ("低基数待核",)
    f = entry.bridge
    assert (f.market_delta, f.brand_previous, f.brand_current) == (800, 100, 80)
    assert (f.share_previous_pct, f.share_current_pct, f.share_delta_pp) == (50, 8, -42)
    assert f.market_effect == 400 and f.share_effect == -420 and f.brand_delta == -20
    assert "市场扩大但品牌失份额" in first.summary and "供货能力未核实" in first.text()
    single = read(landscape, market="客厅", channel=PRO)
    assert single.review.channels[0].benchmarks == pro.benchmarks
    assert single.review.entries == (entry,) and single.row_count == 1
    assert len(single.brand_position.rows) == 1 and single.brand_position.rows[0].market is None
    assert single.footprints[0].observed_capacity.current.revenue == 1000
    switched = read(landscape, market="客厅", channel=PRO, brand="乙牌")
    assert switched.rows[0].position.denominator == entry.row.position.denominator
    assert switched.review.entries[0].bridge.share_delta_pp == 42
    assert switched.review.channels[0].selected == (0,) and not switched.footprints
    assert "份额追赶" in switched.text() and "没有入选不等于没有空间" in switched.text()
    assert "review" not in read(landscape, opportunity_review=False).model_dump()


def test_growth_from_below_and_precise_thresholds(landscape):
    post(landscape, "Y", PRO, 2, 1, week="26W02")
    post(landscape, "Z", PRO, 2, 199, week="26W02")
    rules = dict(min_market_revenue="999.9999", min_matched_pct="60.001", fast_growth_pct="399.9999")
    page = read(landscape, channel=PRO, market="客厅", rules=rules)
    entry, = page.review.entries
    assert entry.row.status == "growth_candidate" and entry.row.position.revenue_share_gap_pp < 0
    assert entry.bridge.share_delta_pp == Decimal("7.5") and not page.review.channels[0].losing_share
    assert (entry.bridge.market_effect, entry.bridge.share_effect, entry.bridge.brand_delta) == (4, 75, 79)
    assert all(text in page.text() for text in ("份额追赶", "60.001%", "999.9999元", "399.9999%"))
    empty = read_market_study(landscape).model_copy(update={"channels": ()})
    with pytest.raises(ValueError, match="缺可核验的成交渠道"):
        prioritize_opportunities(empty, "甲牌", OpportunityRules())


def overlap(landscape, *, incomplete):
    post(landscape, "X", PRO, 4, 600)
    post(landscape, "Y", PRO, 30, 4000)
    if incomplete:
        post(landscape, "B", PRO, 3, None, week="26W02")
    study = read_market_study(landscape)
    x = next(m for m in study.market_map.members if m.sku == "X")
    members = tuple(m.model_copy(update={"fields": x.fields}) if m.sku == "A" else m
                    for m in study.market_map.members)
    return study.model_copy(update={"market_map": study.market_map.model_copy(update={"members": members})})


def test_sensitivity_uses_keys_and_deduplicated_channel_capacity(landscape):
    study = overlap(landscape, incomplete=True)
    rules = OpportunityRules(min_matched_pct=60, min_market_revenue=100)
    result, plan = prioritize_opportunities(study, "甲牌", rules, channel=PRO, market="厨房")
    assert read_brand_opportunity(study, "甲牌", rules, market="厨房", channel=PRO) == result
    group, = plan.channels
    assert len(group.candidates) == 3 and len(group.added) == 1 and not group.removed
    assert plan.entries[group.added[0]].row.position.field is None
    assert "仅放宽覆盖门槛后入选" in plan.entries[group.added[0]].cautions
    footprint, = result.footprints
    assert footprint.members == 3 and footprint.market_rows == 3
    assert footprint.observed_capacity.current.revenue == 680
    assert sum(r.position.denominator.revenue for r in result.rows) == 1920
    assert len({plan.entries[i].members_sha256 for i in group.candidates}) == 2
    assert len(group.selected) == len({plan.entries[i].members_sha256 for i in group.selected})
    strict, original = prioritize_opportunities(study, "甲牌", OpportunityRules(min_market_revenue=100),
                                                channel=PRO, market="厨房")
    assert len(original.channels[0].candidates) == 2 and strict.footprints[0].members == 2
    assert strict.footprints[0].observed_capacity.current.revenue == 620


def test_exact_gates_and_stricter_coverage(landscape):
    rules = dict(min_market_revenue=1000, min_matched_pct=100)
    options = dict(market="客厅", channel=PRO)
    assert read(landscape, **options, rules=rules).rows[0].status == "growth_candidate"
    for patch in [dict(fast_growth_pct=400), dict(min_market_revenue="1000.0001")]:
        assert read(landscape, **options, rules=rules | patch).rows[0].status == "other"
    post(landscape, "A", PRO, 3, 8)
    post(landscape, "B", PRO, 3, 72)
    equal = read(landscape, **options)
    assert equal.rows[0].position.revenue_share_gap_pp == 0 and equal.rows[0].status == "other"
    post(landscape, "A", PRO, 3, 20)
    post(landscape, "Y", PRO, 2, 80, week="26W02")
    post(landscape, "Z", PRO, 2, 920, week="26W02")
    flat = read(landscape, **options)
    assert flat.rows[0].position.market_growth.revenue_pct == 0 and flat.rows[0].status == "other"
    assert "份额持平" in flat.text()
    # Add three members, only two with both windows. Exactly four of five are comparable.
    study = read_market_study(landscape)
    living = next(m for m in study.market_map.members if m.sku == "Z")
    more = tuple(living.model_copy(update={"sku": sku}) for sku in "CDE")
    members = (*study.market_map.members, *more)
    extra = tuple(r.model_copy(update={"sku": sku, "evidence_id": sku + r.week,
                                        "amount": Decimal(100 if r.week == "26W02" else 1000)})
                  for r in study.observations if r.channel == PRO and r.sku == "Z"
                  for sku in "CD")
    study = study.model_copy(update={"market_map": study.market_map.model_copy(
        update={"members": members, "matches": 8, "authorized": 8}), "observations": study.observations + extra})
    _, plan = prioritize_opportunities(study, "甲牌", OpportunityRules(min_matched_pct=90), **options)
    c, = plan.channels
    assert plan.entries[0].row.comparable_members_pct == 80 and c.removed == (0,) and not c.candidates


def test_market_zero_or_missing_brand_does_not_create_a_bridge(landscape):
    opts = dict(market="客厅", channel=PRO)
    for sku in "YZ":
        post(landscape, sku, PRO, 3, 0, week="26W02")
    zero = read(landscape, **opts)
    assert zero.rows[0].status == "unknown" and "前期为零" in zero.text()
    assert zero.review.entries[0].bridge.market_effect is None
    post(landscape, "Z", PRO, 2, 100, week="26W02")
    post(landscape, "Y", PRO, None, 200, week="26W02")
    unknown = read(landscape, **opts, rules={"min_matched_pct": 50})
    item = unknown.review.entries[0]
    assert item.row.status == "growth_candidate" and item.bridge.market_delta == 820
    assert item.bridge.brand_previous is item.bridge.share_delta_pp is item.bridge.share_effect is None
    assert item.cautions and "仅放宽覆盖门槛后入选" in unknown.text()
    assert "新增客厅" in unknown.text()
    no_data = read(landscape, week="26W01")
    assert not no_data.footprints and "缺完整前期" in no_data.summary
    assert all(e.bridge.evidence_sha256 is None and e.row.status == "unknown" for e in no_data.review.entries)


@pytest.mark.parametrize("patch", [
    {"view": "size"}, {"brand": None}, {"channel": "专卖"}, {"market": "未知"}, {"access": "approved"},
    {"opportunity_review": 1}, {"rules": {"min_matched_pct": 0}}, {"rules": {"min_matched_pct": 101}},
    {"rules": {"min_market_revenue": 0}}, {"rules": {"fast_growth_pct": 2, "slow_growth_pct": 3}},
    {"brand_landscape": True}, {"offset": 1}, {"version": "old"}, {"fields": ["M2"]},
])
def test_reject_unverified_and_wrong_conditions(landscape, patch):
    with pytest.raises(ValueError):
        read(landscape, **patch)


def test_mcp_pages_and_original_follow(landscape):
    async def run():
        async with client(cli.application(landscape, "fixture")) as session:
            tool = cli.MARKET_SIZE
            q = REQUEST | dict(limit=2)
            validate(q, tool.inputSchema)
            rows = []
            while True:
                item = await session.call_tool(tool.name, q)
                assert not item.isError, item.content
                page = item.structuredContent
                validate(page, tool.outputSchema)
                if not rows:
                    first = page
                assert page["review"] == first["review"] and page["report"] == first["report"]
                rows.extend(page["rows"])
                if page["next_offset"] is None:
                    break
                assert page["next_offset"] == len(rows)
                q.update(version=page["version"], offset=page["next_offset"])
            assert rows == [e["row"] for e in page["review"]["entries"]] and len(rows) == page["row_count"] == 8
            for reply in page["follow_ups"]:
                follow = dict(analysis_id=page["analysis_id"], question=reply["question"])
                answer = await session.call_tool(tool.name, q | dict(follow_up=follow))
                assert answer.structuredContent["reply"] == reply
            for patch in [dict(offset=0), dict(brand="乙牌"), dict(channel=PRO), dict(weeks=2),
                          dict(rules={"min_matched_pct": "60"})]:
                assert (await session.call_tool(tool.name, q | patch | dict(follow_up=follow))).isError
    asyncio.run(run())


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_opportunity_receipts_and_cards(landscape):
    async def receipts():
        cases, replies = [], []
        request = REQUEST
        async with client(cli.application(landscape, "fixture")) as session:
            for patch in [{}, dict(brand="乙牌"), dict(channel="平台电商"), dict(market="厨房", channel="专业电商"),
                          dict(week="26W01"), dict(weeks=2), dict(week="26W03", compare_week="26W01"),
                          dict(limit=1, offset=1),
                          dict(rules={"min_matched_pct": "60"}),
                          dict(rules={"min_matched_pct": "60.001", "min_market_revenue": "999.9999"}),
                          dict(rules={"min_market_revenue": "100", "fast_growth_pct": "5.5", "slow_growth_pct": "-1"})]:
                args = request | patch
                if args.get("offset"):
                    args.update(version=cases[0][1]["version"])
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
        import study from "./studies/MR-02.mjs";
        const [cases, replies] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, row] of cases) assert.equal(study.verify(row, { args }), true);
        const [args, row] = cases[0];
        for (const mutate of [
          d => d.rows.pop(), d => d.rows.reverse(), d => d.next_offset += 1, d => d.row_count -= 1,
          d => d.brand_position.brand_name = "乙牌", d => d.brand_position.windows.current.pop(), d => d.version = "wrong",
          d => d.review.entries.pop(), d => d.review.channels.reverse(), d => d.review.entries[0].row.position.channel = "错",
          d => d.review.entries[0].row.position.denominator.revenue = "0", d => d.review.channels[0].access = "approved",
          d => d.review.channels[0].losing_share = [], d => d.review.entries[0].bridge.share_effect = "0",
          d => d.review.entries[0].bridge.evidence_sha256 = "a".repeat(64),
          d => d.footprints[0].observed_capacity.current.revenue = "500", d => d.rules.min_matched_pct = "60",
          d => d.report.findings[1].evidence_refs = d.report.findings[0].evidence_refs,
          d => d.follow_ups[0].answer = "换答", d => d.follow_ups[0].evidence_refs = ["E2"],
          d => d.provenance.evidence[2].field_path = "/rows/1", d => d.gaps.push("伪缺口"),
        ]) {
          const changed = structuredClone(row);
          mutate(changed);
          assert.throws(() => study.verify(changed, { args }));
        }
        for (const patch of [{ brand: "乙牌" }, { view: "portfolio" }, { market: "厨房" }, { channel: "专业电商" },
           { weeks: 2 }, { opportunity_review: false }, { rules: { min_matched_pct:"60" } }, { version: "stale" }, { offset: 5 }])
          assert.throws(() => study.verify(row, { args: { ...args, ...patch } }));
        const signal = new AbortController().signal;
        const brief = await dispatch("甲牌冰箱的增长空间主要在哪些市场？", signal, {
          read(tool, query) {
            assert.equal(tool, "get_market_size");
            assert.deepEqual(query, args);
            return captureReceipt(tool, query, structuredClone(row));
          },
          pick(skill, payload) {
            assert.equal(skill, "catforge-market-map");
            assert.equal(payload.study, "MR-02");
            return "PICK 0 1 1";
          },
        });
        assert.equal(brief.actionSource, "agent");
        const card = JSON.stringify(managerCard(brief));
        for (const s of ["专业电商", "平台电商", "优先核查", "客厅", "厨房", "市场扩大但品牌失份额", "400.00元",
          "-420.00元", "-20.00元", "优势低增长", "低基数待核", "供货能力未核实", "80.00%"]) assert.ok(card.includes(s), s);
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
