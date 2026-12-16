"""First-layer release contract. All SKUs and comparisons here are synthetic."""

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from decimal import Decimal as D

from mcp import types

from catforge_gtm.catalog import Grant, Material
from catforge_gtm.cli import application, PAIR, PERFORMANCE
from catforge_gtm.follow_up import personalize
from catforge_gtm.performance_metrics import runs
from catforge_gtm.products import PairRequest, PerformanceRequest, compare, performance
from catforge_gtm.ranking import Pair
from catforge_gtm.sample import sample
from catforge_gtm.retail import WeeklyEdition
from test_knowledge import bundle, load
from test_retail import period
from test_suggestions import weekly
from test_transport import client


def single(s, **kw):
    return performance(s, PerformanceRequest(own="A", **kw)).layer1


def double(s, **kw):
    return compare(s, PairRequest(own="A", competitor="X", **kw)).layer1


def edition(s, weeks):
    hashes = {f: "0" * 64 for f in ("version", "release_sha256", "input_sha256", "weekly_sha256")}
    return replace(s, weekly_edition=WeeklyEdition(weeks=weeks, **hashes))


def test_sdk_indexes_are_resolvable_and_deterministic():
    async def run():
        async with client(application(weekly(), "fixture")) as session:
            for spec, args, keys in [
                (PERFORMANCE, dict(own="A"), "A01 A11 A06 C01 M01 M02 X02 X03 X04"),
                (PAIR, dict(own="A", competitor="X"), "8A01 8A04 8X03 8M03 8A09 8A10 8C01 8C04"),
            ]:
                first = await session.call_tool(spec.name, args)
                assert not first.isError, first.content
                data = first.structuredContent
                index = data["layer1"]["questions"]
                assert set(index) == set(keys.split())
                paths = {right["evidence_id"]: right["field_path"] for right in data["provenance"]["evidence"]}
                for a in index.values():
                    assert a["status"] == "answered" or a["gaps"]
                    assert [paths[i] for i in a["evidence_refs"]] == a["result_refs"]
                    for pointer in a["result_refs"]:
                        value = data
                        for name in pointer[1:].split("/"):
                            value = value[name]
                        assert value
                fallback = await session.call_tool(spec.name, dict(args, ai=True))
                assert fallback.structuredContent["layer1"] == data["layer1"]
                assert len(data["follow_ups"]) == 3

    asyncio.run(run())


def test_one_pair_two_tools_and_independent_revenue():
    s = weekly()
    left, right = single(s), double(s)
    assert left.products.own == right.products.own and left.own == right.own
    assert left.board.peers[0].channels == right.pair
    assert right.aggregate.units.net_change == 24
    assert right.aggregate.units.own_change == 25 and right.aggregate.units.other_change == 1
    assert right.aggregate.revenue.net_change == 1850 - (-210)
    assert right.own.split.within == -10 and right.own.split.mix == D("6.67")
    assert right.own.change_units == 25 and right.own.largest == ("专业",)
    assert sum(c.change_units for c in right.own.distribution) == 25
    for split in (right.own.split, right.other.split, right.price_gap):
        assert split.within + split.mix + split.rounding_residual == split.change_cny
    assert double(s, channel="专业").price_gap.mix is None
    rows = s.catalog.retail["X"]
    s.catalog.retail["X"] = (*rows[:-1], rows[-1].model_copy(update={"amount": None}))
    right = double(s)
    assert right.aggregate.units.net_change == 24 and right.aggregate.revenue is None and not right.price_gap
    assert right.questions["8A10"].status == "partial"
    assert right.pair[-1].weeks[-1].gaps


def test_authorized_intersection_equal_counts_and_member_swap():
    s = weekly()
    s.catalog.retail["A"] = (period("A", "26W01", 1, 120), period("A", "26W02", 3, 320))
    s.catalog.retail["B"] = (period("B", "26W01", 5, 250),)
    s.catalog.retail["X"] = (period("X", "26W02", 5, 120),)
    s.catalog.retail["private"] = (period("private", "26W01", 1000, 100),)
    layer = double(s)
    f, t = layer.sample.reported
    assert f.authorized == 3 and f.reported == t.reported == 2
    assert (f.sample_units, t.sample_units) == (6, 8)
    (c,) = layer.sample.comparable
    assert c.members == c.previous_only == c.current_only == 1 and c.sample_units == (1, 3)
    assert c.own.direction == "same" and c.own.share_change_pp == 0 and c.other is None
    assert t.own.share_pct == D("37.5")
    assert layer.questions["8M03"].status == "partial"
    assert "private" not in layer.model_dump_json()
    assert "共同" in performance(s, PerformanceRequest(own="A")).model_dump_json()
    s.catalog.grant = Grant(own={"A"}, competitors={"X"}, evidence=True)
    assert single(s).sample.reported[0].sample_units == 1


def test_lead_ties_cross_year_breaks_and_sign_changes():
    path = runs(
        [("25W52", 3), ("26W01", 0), ("26W02", -2), ("26W03", -4), ("26W04", None), ("26W05", 1), ("26W07", -1)],
        gap=True,
    )
    assert [right.event for right in path] == [None, "tied", "overtook", None, None]
    assert path[2].weeks == 2
    s = weekly()
    s.catalog.retail["A"] = tuple(
        period("A", f"26W0{i}", q, a) for i, (q, a) in enumerate([(4, 400), (6, 540), (9, 990)], 1)
    )
    d = single(s)
    assert d.trend.units[0].weeks == 2
    assert d.trend.prices[1].event == "turned" and d.trend.prices[1].start == "26W03"
    assert d.questions["A06"].status == "answered"
    right = double(edition(s, ["26W01", "26W02", "26W03"]))
    assert all(p.units is None for p in right.pair)
    assert right.questions["8A10"].status == "unavailable"


def test_zero_and_incomplete_windows():
    s = weekly()
    s.catalog.retail["X"] = (period("X", "26W01", 1, 10), period("X", "26W02", 0, 0))
    s.catalog.retail["A"] = (period("A", "26W01", 0, 0), period("A", "26W02", 0, 0))
    layer = double(s)
    assert not layer.sample.comparable[0].own.direction
    assert layer.sample.reported[1].own.share_pct is None
    assert layer.pair[0].weeks[1].own_minus_other_units == 0
    assert layer.price_gap is None and not layer.own.largest
    assert single(s).questions["X03"].status == "unavailable"
    assert single(s).trend.prices == ()
    assert double(s, channel="缺").questions["8C01"].status == "unavailable"


def test_original_direction_ties_truncation_and_missing_board():
    s = sample()
    s.catalog.grant = Grant(own={"A"}, competitors={"X", "B"}, evidence=True)
    for sku in ("X", "B"):
        s.rankings.pairs["A", sku] = Pair(outcome="认定", rank=10, tied=2)
    assert [(i.sku, i.rank) for i in single(s).board.peers] == [("B", 10), ("X", 10)]
    s.rankings.boards["A"] = s.rankings.boards["A"].model_copy(update={"top_n": 3})
    assert single(s).board.status == "truncated"
    s.rankings.boards.pop("A")
    assert single(s).board.status == "board_missing"
    assert double(s).pair[0].units


def test_product_paths_do_not_borrow_ranks(tmp_path, bundle):
    s = load(tmp_path, bundle())
    profile = s.knowledge.profiles["A"]
    q = profile.questions[0]
    first = q.paths[0]
    second = first.model_copy(update={"position": 2, "common": ("CR2",)})
    missing = first.model_copy(update={"evidence_ids": ("missing",)})
    profile.questions[0] = q.model_copy(update={"paths": (missing, second)})
    right = double(s)
    assert right.products.own == single(s).products.own
    assert right.products.own.topics[0].ranks == (1,)
    (item,) = right.products.axes
    assert not item.own.ranks and item.own.status == "incomplete" and item.other.ranks == (1,)
    assert right.questions["8X03"].status == "partial"
    assert item.own.paths[0].unresolved == ("missing",)
    profile.questions[0] = q
    s.catalog.materials["A"] = tuple(
        i.model_copy(update={"role": "其他厂家卖点", "display_rank": None}) if i.slot == 4 else i
        for i in s.catalog.materials["A"]
    )
    result = performance(s, PerformanceRequest(own="A"))
    assert result.layer1.products.own.topics[0].status == "outside_ranked_copy"
    assert "其他厂家卖点" in result.summary and "未定位到有序商详" in result.summary


def test_contribution_rounding_ties_and_no_spurious_aggregate():
    s = weekly()
    left = single(s)
    assert left.own.distribution[0].net_contribution_pct == 80
    assert double(s).aggregate.weeks[-1].other_minus_own_cny == D("-23.33")
    rows = s.catalog.retail["A"]
    s.catalog.retail["A"] = (*rows[:2], period("A", "26W02", 10, 800), period("A", "26W02", 10, 800, "平台"))
    d = single(s).own
    assert d.largest == ("专业", "平台") and all(c.net_contribution_pct is None for c in d.distribution)
    assert single(s, channel="专业").own.distribution[0].share_pct is None


def test_campaign_material_periods_and_direct_placement(tmp_path, bundle):
    snap = load(tmp_path, bundle())
    for sku, month in (("A", "2026-09"), ("X", "2026-10")):
        cols = snap.catalog.materials[sku]
        snap.catalog.materials[sku] = tuple(i.model_copy(update={"period": month}) for i in cols) + (
            Material(
                evidence_id="text-" + sku, kind="audience_text", period=month, source="demo", value="目标家庭"
            ),
        )
    report = compare(snap, PairRequest(own="A", competitor="X"))
    assert "2026-09、2026-10" in report.summary
    assert "目标家庭" in report.text()
    assert report.layer1.products.axes[0].own.ranks == (1,)
    assert report.layer1.questions["8A04"].status == "partial"
    assert any("资料期" in s for s in report.layer1.questions["8A01"].gaps)


def test_untrusted_followup_cannot_invent_cause_number_or_reference():
    s = weekly()
    report = performance(s, PerformanceRequest(own="A"))
    request = PerformanceRequest(
        own="A",
        ai=True,
        version=report.version,
        follow_up={"analysis_id": report.analysis_id, "question": "观察到了什么？"},
    )

    async def sample_reply(**kwargs):
        payload = {"answers": [{"question": request.follow_up.question, "answer": answer, "evidence_refs": [ref]}]}
        return SimpleNamespace(content=types.TextContent(type="text", text=json.dumps(payload)))

    session = SimpleNamespace(create_message=sample_reply, check_client_capability=lambda _: True)
    for answer, ref in [("竞品导致销量下降。", "E1"), ("多卖了 987654 台。", "E1"), ("某一款", "FAKE")]:
        result = asyncio.run(personalize(session, report, request))
        assert result.generation == "fallback" and result.layer1 == report.layer1
        assert answer not in result.reply.answer
