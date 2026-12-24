"""Synthetic changes only. No product identity is used as a decision rule."""
from dataclasses import replace

from catforge_gtm.category_pack import CategoryPack, configured
from catforge_gtm.demonstration import demonstration
from catforge_gtm.expert_dispatch import CategoryImpact, CategoryProfile, dispatch
from catforge_gtm.message_strategy import MessageFocus
from catforge_gtm.products import PerformanceRequest, performance
from test_category_pack import CODE, _pack, samples
from test_diagnosis_findings import channel, report, two
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized


def pack_snapshot(snapshot):
    reason = dict(role="核心", standards=["q"], factors=["v"], text="容纳整盘",
                  quotes=[dict(text="抽屉净宽可核对", evidence_id="manufacturer")])
    card = dict(segment="segment", limits=[], fields={"t": dict(level="lead", reasons=["h"])}, reasons={"h": reason},
                tracking={"X": dict(rank=2, joint=["t"]), "outside": dict(rank=1, joint=[])})
    pack = CategoryPack("a"*64, "b"*64, {}, {"A": card}, {}, {}, {"t": "大盘收纳"}, {"v": "有效宽度"}, ())
    return replace(snapshot, category_pack=pack)


def test_prioritise_unrecovered_loss_and_limit_peers(two):
    result = report(pack_snapshot(two))
    plan = result.business_review
    assert (plan.channel, plan.action) == ("平台电商", "hold")
    assert "并不更高" in plan.basis
    assert all([r.sku for r in item.ordered] == ["X"] for item in plan.watch.channels)
    assert plan.choice in [r.detail for r in result.report.findings]


def test_recovered_channel_needs_same_question_before_copy_test(two):
    snapshot = pack_snapshot(two)
    plan = report(snapshot, channel="专业电商").business_review
    assert plan.action == "hold" and plan.proof_use == "analysis"
    assert plan.proof.evidence_id == "manufacturer"
    snapshot.category_pack.cards["A"]["limits"] = ["source_conflicts"]
    assert report(snapshot, channel="专业电商").business_review.action == "hold"


def test_recovered_channel_can_only_test_approved_lead(two, monkeypatch):
    snapshot = pack_snapshot(two)
    monkeypatch.setattr("catforge_gtm.business_priority._proof_use", lambda *_: "draft")
    plan = report(snapshot, channel="专业电商").business_review
    assert plan.action == "copy_test" and "容纳整盘" in plan.choice and "随机分流" in plan.verify
    monkeypatch.setattr("catforge_gtm.business_priority._proof_use", lambda *_: "internal")
    plan = report(snapshot, channel="专业电商").business_review
    assert plan.action == "hold" and "内部样机" in plan.choice and "不投放" in plan.verify


def test_local_hold_requires_an_independent_route_to_the_same_source(two):
    from catforge_gtm.business_priority import core_proofs

    pack = pack_snapshot(two).category_pack
    card = pack.cards["A"]
    card["limits"] = ["held"]
    card["reasons"]["h"]["refs"] = ["e"]
    assert not core_proofs(pack, "A")
    route = dict(sku="A", standard="q", ref="e", reasons=["h"], text="抽屉净宽可核对", evidence_id="manufacturer")
    pack.routes["A"] = [route]
    assert core_proofs(pack, "A")[0].code == "h"
    for key in route:
        pack.routes["A"] = [{**route, key: "other"}]
        assert not core_proofs(pack, "A")
    pack.routes["A"] = [dict(route, reasons=["other"])]
    assert not core_proofs(pack, "A")
    pack.routes["A"] = [route]
    card["limits"].append("disagreement")
    assert not core_proofs(pack, "A")


def test_price_experiment_requires_joint_value_and_full_change(two):
    snapshot = pack_snapshot(two)
    snapshot.catalog.retail = {}
    channel(snapshot, "平台电商", [25] * 4 + [15] * 4, [250] * 8, own_price=[100] * 4 + [108] * 4)
    plan = report(snapshot).business_review
    assert plan.action == "price_test" and "撤回" in plan.verify
    snapshot.category_pack.cards["A"]["tracking"]["X"]["joint"] = []
    assert report(snapshot).business_review.action == "hold"
    snapshot.catalog.retail["X"] = snapshot.catalog.retail["X"][:-1]
    plan = report(snapshot).business_review
    assert plan.action == "hold" and plan.watch.channels[0].missing == ("X",)


def test_operational_watch_preserves_direction_and_signed_followups(tmp_path, monkeypatch):
    original = samples()
    _pack(tmp_path, original[CODE], monkeypatch)
    snapshots = configured(original)
    q = CategoryImpact(own="A", view="both", compact=True, plan=True, with_evidence=True,
                       prompt="这周最该盯谁，为什么？")
    brief = dispatch(snapshots, q)
    record = brief.record["category"]
    assert record["primary"] == ["X"]  # Out-of-scope first rank stays hidden.
    assert "peer-0" not in str(record["operating_watch"])
    assert record["operating_watch"]["sku"] == "A"
    assert "本周先看" in brief.sections[0].label
    assert "operating_watch" in brief.sections[0].evidence_refs[0]
    assert dispatch(snapshots, q.model_copy(update={"with_evidence": False})).analysis_id == brief.analysis_id
    assert "operating_watch" not in dispatch(snapshots, q.model_copy(update={"prompt": "主要竞品？"})).record["category"]


def test_cut_comparison_uses_requested_channel_and_rejects_sparse_anchor(two):
    snapshot = pack_snapshot(two)
    def trial():
        result = performance(snapshot, PerformanceRequest(view="price_adjustment", own="A",
                                                         channel="平台电商", price_step_pct="5"))
        watch = result.price_adjustment.operating_watch
        assert [row.channel for row in watch.channels] == ["平台电商"]
        return next(r.detail for r in result.report.findings if r.label == "下调试算")
    assert "不建议再跟降" in trial()
    snapshot.catalog.retail = {}
    channel(snapshot, "平台电商", [15] * 8, [18] * 4 + [15, 15, 15, 16])
    assert "不跟零星低价" in trial()


def test_last_week_concentration_is_not_persistent_growth(two):
    snapshot = pack_snapshot(two)
    snapshot.catalog.retail = {}
    channel(snapshot, "专业电商", [15] * 4 + [3, 3, 3, 75], [200] * 8)
    action = report(snapshot).business_review
    assert action.action == "hold" and "成交集中" in action.basis
    assert "供货" not in action.choice


def test_only_observed_break_against_trading_group_is_a_supply_lead():
    from types import SimpleNamespace
    from catforge_gtm.business_priority import _timing

    own = [SimpleNamespace(units=u) for u in [4, 4, 4, 4, 2, 0, 2, 20]]
    group = [SimpleNamespace(units=u.units * 2) for u in own]
    panel = SimpleNamespace(series={"a": own}, included=["a"], totals=group)
    assert _timing(panel, "a") == ("组内其余款末周占比83.33%。", False)
    group[5].units = 2
    assert _timing(panel, "a")[1]
    panel.included.clear()
    assert _timing(panel, "a") == ("", False)


def test_first_screen_uses_matching_quote_without_elevating_missing_context(tmp_path, monkeypatch):
    original = samples()
    original[CODE].knowledge.parameters["width"] = dict(label="宽度", status="已确认", unit="mm")
    _pack(tmp_path, original[CODE], monkeypatch, anchored=True)
    snapshots = configured(original)
    def read(sku):
        return dispatch(snapshots, CategoryProfile(sku=sku, profile_type="message_strategy",
                                                  category_code=CODE, message_focus=MessageFocus())).strategy
    first = read("A")
    assert first.messages[0].routes[0].use == "draft"
    assert "逐项核验" in first.messages[0].reason
    assert first.messages[0].routes[0].standard in first.messages[0].reason
    pending = read("B")
    assert pending.messages[0].routes[0].use == "internal"
    assert pending.selection == "missing" and pending.reviews[0].suggestion is None
    assert "内部样机" in pending.messages[0].reason
    snapshots[CODE].category_pack.cards["A"]["reasons"]["H1"]["quotes"][0]["text"] = "unmatched"
    assert "逐项核验" not in read("A").messages[0].reason


def test_demonstration_follows_supplied_criterion_in_any_category():
    text = demonstration("对话清晰", "对白可辨度", scene="夜间观影", task="听清台词",
                         requirement="固定播放音量", parameter="输出功率")
    assert all(term in text for term in ("对白可辨度", "夜间观影", "听清台词", "固定播放音量", "输出功率"))
    assert "装载" not in text and "开门" not in text


def test_sibling_is_not_a_competitor_or_proof_of_substitution(two):
    snapshot = pack_snapshot(two)
    pack = snapshot.category_pack
    pack.cards["B"] = dict(pack.cards["A"])
    snapshot.catalog.retail["B"] = tuple(
        row.model_copy(update={"sku": "B", "evidence_id": "B" + row.evidence_id})
        for row in snapshot.catalog.retail["X"])
    plan = report(snapshot).business_review
    assert plan.sibling_check.sku == "B" and "不能证明分流" in plan.basis
    assert "合计成交" in plan.verify and "选购分工" in plan.choice
    pack.cards["B"]["segment"] = "elsewhere"
    assert report(snapshot).business_review.sibling_check is None
