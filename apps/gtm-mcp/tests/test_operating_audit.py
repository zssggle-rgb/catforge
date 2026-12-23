"""Reconstruct a synthetic market without the generators or model clients."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "tools/category_pipeline"))
    from check_operating_decisions import Auditor

    weeks = list("abcdefgh")
    nodes = []
    for i, week in enumerate(weeks):
        for sku, n in (("A", 2), ("X", 3), ("B", 5)):
            nodes.append({"data": dict(model_code=sku, channel="商城", period_label=week,
                                        amount_cny=n * 100, quantity_units=n)})
    roster = [dict(model_code=s, own=s != "X") for s in "AXB"]
    weekly = dict(nodes=nodes, roster=roster, edition={"weeks": weeks})
    market = dict(members={s: dict(segment=1) for s in "AXB"})
    profiles = {s: dict(identity=dict(model=s + "型", brand="乙" if s == "X" else "甲"),
                        passages={}, parameters={}) for s in "AXB"}
    profiles["A"]["passages"]["P.1"] = dict(slot="P", evidence_id="claim", text="可拆卸")
    profiles["A"]["sources"] = {"P": dict(kind="selling_point", title="可拆卸结构", evidence_id="claim")}
    peers = dict(tracking=dict(main={"A": [dict(sku="X")]}))
    audit = Auditor(weekly, market, dict(profiles=profiles), peers, edition="ed", version="v")
    fact = dict(text="商城固定3/3款，全组40→40台，本款8→8台，量份额20→20%，额份额20→20%，"
                     "按原份额相对差0台。成交均价前期、本期、末周100→100→100元。本款销量持平，量份额持平。",
                kind="market", sku="A", channel="商城", id="F1")
    peer = dict(text="商城主榜第1位 乙 X型，对方12→12台（销量持平）。本款占双方销量40→40%，双方合计占固定组50→50%。"
                "本款减对方均价（元），前期、本期0→0，末两周依次0→0。"
                "成交均价对比，前期、本期、倒数第二周、末周依次为同价、同价、同价、同价。",
                kind="peer", sku="X", channel="商城", id="F2")
    final = dict(support="F1", counter="F2", peer="F2", issue="守势", reason="稳定", switchIf="若走弱",
                 action="observe", value="V1")
    decision = dict(key="k", status="reviewed", cited=[fact, peer], market=[fact], evidence="claim/P.1",
                    scope=dict(sku="A", weeks=weeks, goal="份额", version="v", edition="ed"),
                    calls=[dict(phase=p) for p in ("diagnose", "challenge", "diagnose", "decide")],
                    final=final, diagnosis=final, challenge=final, action="守住")
    text = "守势，稳定，若走弱。厂家原文「可拆卸」。至 95.00 元，至少卖 9 台，需多卖 1 台。同渠道末周成交均价100元。"
    answer = dict(id="t", version="v", decision=decision, action="守住", report=text + fact["text"] + peer["text"],
                  question="PS-01", cardOK=True)
    return audit, {"t": dict(prompt="A型 商城降价5%", question="PS-01")}, {"t": answer}


def test_check_action_without_model(study):
    audit, _, answers = study
    decision = deepcopy(answers["t"]["decision"])
    fact = decision["cited"][0]
    focus = "商城 · 跟踪下一完整周。固定组持平，份额变化0至0个百分点，末周销量占比本款25%、组内其余款25%。"
    report = ("维持价格和页面。"+focus+"可比市场保持稳定。"
              "商城本期本款8台，固定组40台，各周份额20→20→20→20%，未呈单向连续变化。")
    decision.update(selected=dict(channel="商城", sku="A", market="F1", ref="F1", trend="持平", action="observe",
                                  ownLast=25, restLast=25, shift=[0,0]),
                    references=[fact], external="维持价格和页面", focus=focus, comparison=None,
                    quotes=[], action="守住现有优势。维持价格和页面。商城 · 跟踪下一完整周。")
    decision["final"].update(pick="observe-F1", priority="defend", instead=None, whyFirst="可比市场保持稳定",
                             ifYes="若恢复则保留", ifNo="若减弱则核实", switchIf="若恢复则保留。若减弱则核实", quotes=[])
    audit.check_action(decision, report)
    for text in (report.replace("8台", "18台"),report.replace("未呈单向连续变化","逐周上升")):
        with pytest.raises(ValueError):
            audit.check_action(decision, text)
    for change in [dict(action="price"), dict(priority="recover"), dict(priority="test"),
                   dict(whyFirst=""), dict(ifNo="若恢复则保留"), dict(instead="observe-F1")]:
        bad = deepcopy(decision)
        bad["final"].update(change)
        with pytest.raises(ValueError):
            audit.check_action(bad, report)
    for change in [dict(channel="其他"), dict(trend="持续弱"), dict(ownLast=90), dict(shift=[0,1])]:
        bad = deepcopy(decision)
        bad["selected"].update(change)
        with pytest.raises(ValueError):
            audit.check_action(bad, report)
    bad = deepcopy(decision)
    bad["final"].update(pick="supply-F1", action="supply")
    bad["selected"].update(action="supply", breaks=["e"])
    bad["focus"] = focus.replace("跟踪下一完整周","核查成交中断期间的可售条件")
    with pytest.raises(ValueError, match="独立核查依据"):
        audit.check_action(bad, report.replace(focus,bad["focus"]))


def test_pinned_replay_rejects_wrong_digest_and_mixed_receipts(study, tmp_path):
    from hashlib import sha256
    from check_action_replay import load_checked, verify_replay

    f = tmp_path / "sample.json"
    f.write_bytes(b'{"status":1}')
    assert load_checked(f, sha256(f.read_bytes()).hexdigest())["status"] == 1
    with pytest.raises(ValueError, match="摘要"):
        load_checked(f, "wrong")
    audit, _, answers = study
    item = answers["t"]
    item.update(synthetic=True, prompt="样例")
    item["decision"].update(method="action-review-v3")
    item["decision"]["final"]["pick"] = "observe-F1"
    with pytest.raises(ValueError, match="混用"):
        verify_replay(audit, [item], {"A"}, mock=False)
    with pytest.raises(ValueError, match="未授权"):
        verify_replay(audit, [item], {"B"}, mock=True)
    with pytest.raises(ValueError, match="覆盖"):
        verify_replay(audit, [], {"A"}, mock=True)


def test_verify_revenue_and_reject_mismatched_graph(study):
    audit, prompts, answers = study
    assert audit.check(prompts, answers) == dict(questions=1, decisions=1, prices=1, quotes=1, checked=2,
                                                 channel_rows=1, review={})
    for key, replacement in [("至少卖 9", "至少卖 8"), ("「可拆卸」", "「更安全」"),
                             ("末周成交均价100", "末周成交均价105"), ("全组40", "全组80")]:
        other = deepcopy(answers)
        other["t"]["report"] = other["t"]["report"].replace(key, replacement)
        with pytest.raises(ValueError):
            audit.check(prompts, other)
    with pytest.raises(ValueError, match="原题"):
        audit.check(prompts, {})
    audit.profiles["A"]["sources"]["P"]["evidence_id"] = "another"
    with pytest.raises(ValueError, match="引文"):
        audit.check(prompts, answers)


def test_scope_order_and_consistency(study):
    audit, prompts, answers = study
    for change in (dict(calls=[dict(phase="diagnose")]), dict(market=[]), dict(challenge=None), dict(status="limited")):
        other = deepcopy(answers)
        other["t"]["decision"].update(change)
        with pytest.raises(ValueError):
            audit.check(prompts, other)
    prompts["b"] = prompts["t"]
    answers["b"] = deepcopy(answers["t"])
    answers["b"].update(id="b", action="试价")
    answers["b"]["decision"].update(action="试价")
    with pytest.raises(ValueError, match="冲突"):
        audit.check(prompts, answers)


def test_week_removal_membership_and_gaps(study):
    audit, _, answers = study
    one = dict(sku="A", channel="商城", kind="sensitivity", text="商城末周占四周销量，本款25%，全组25%。分别变化0、0、0、0个百分点。")
    audit._check_fact("A", one)
    pair = answers["t"]["decision"]["cited"][1]
    with pytest.raises(ValueError, match="名次"):
        audit._check_fact("A", dict(pair, text=pair["text"].replace("第1", "第2")))
    with pytest.raises(ValueError, match="成交价方向"):
        audit._check_fact("A", dict(pair, text=pair["text"].replace("同价", "本款较高")))
    gap = dict(one, kind="gap", text="商城固定2/3款，本款缺完整可比基线。")
    with pytest.raises(ValueError, match="降级"):
        audit._check_fact("A", gap)
    audit.rows["A", "商城"].pop("a")
    audit._check_fact("A", gap)
    audit._check_fact("A", dict(pair, kind="incomplete", text="商城主榜第1位 乙 X型，对方近四周有报4周"))
    with pytest.raises(ValueError, match="缺报"):
        audit._check_fact("A", pair)


def test_review_unreported_counterevidence_without_editing_decision(study):
    audit, _, answers = study
    decision = answers["t"]["decision"]
    decision["cited"].append(dict(kind="sibling", channel="其他", sku="B"))
    baseline = deepcopy(decision)
    for w in "efg":
        audit.rows["A", "商城"][w] = (Decimal(1), Decimal(200))
    audit.rows["A", "商城"]["h"] = (Decimal(8), Decimal(720))
    warnings = audit.review_priorities(decision)
    assert [w["kind"] for w in warnings] == ["week_reversal", "price_reversal"]
    assert warnings[0]["weeks"] == ["h"] and warnings[1]["other"] == "B"
    assert decision == baseline
    audit.rows["B", "商城"]["h"] = (Decimal(0), Decimal(0))
    assert all(w["kind"] != "price_reversal" for w in audit.review_priorities(decision))
    decision["cited"].append(dict(kind="sensitivity", channel="商城", sku="A"))
    assert audit.review_priorities(decision) == []


def test_comparison_partners_need_separate_price_conclusions(study):
    audit, _, answers = study
    decision = answers["t"]["decision"]
    decision["cited"].append(dict(kind="sibling", channel="商城", sku="B"))
    for w in audit.weeks:
        audit.rows["B", "商城"][w] = (Decimal(5), Decimal(900))
        audit.rows["X", "商城"][w] = (Decimal(3), Decimal(270 if w in "abcd" else 360))
    assert audit.review_priorities(decision) == [
        dict(kind="mixed_order", channel="商城", reversed=["X"], unchanged=["B"])]
    audit.rows["X", "商城"]["h"] = (Decimal(3), Decimal(120))
    assert not audit.review_priorities(decision)


def test_countercheck_uses_original_group_and_exact_pair(study):
    audit, _, _ = study
    def pair(s, role, qty, share, joint, without):
        return dict(sku=s, role=role, model=s+"型", share=[share]*6, other=[qty]*2,
                    joint=[joint]*2, without=without, gaps=[0]*6, byWeek=[0]*4,
                    reversed=False, lastOpposes=False, fragile=[])
    row = dict(channel="商城", comparable=3, missing=[], metric="量", status="comparable",
               weeks=list("efgh"), observed=[8, 8], weekly=[2]*4, shares=[20]*2,
               relative=[0]*5, turns=[], excluded=["B"], excluding=[40]*2,
               pairs=[pair("B", "sibling", 20, 28.57, 70, [40]*2), pair("X", "peer", 12, 40, 50, None)])
    result = dict(sku="A", split=False, rows=[row])
    assert audit.check_stress("A", "销量", result) == 2
    limits = [dict(channel="商城", sku="A", text="量份额20→20%，相对差0台。剔除其余可比同门后的本款占比40→40%"),
              dict(channel="商城", sku="B", text="商城对B型，本款占双方销量比重28.57→28.57%，去h后28.57%。"
                   "在同一固定组中，本款占比20→20%，两款合计占比70→70%，固定组仅剔除该款后本款占比40→40%。本款减该款成交均价0→0元")]
    assert audit.check_stress("A", "销量", result, limits=limits) == 2
    for old, new in (("B型", "X型"), ("70→70", "70→40"), ("去h后28.57", "去h后0")):
        with pytest.raises(ValueError):
            audit.check_stress("A", "销量", result, limits=[limits[0], dict(limits[1], text=limits[1]["text"].replace(old, new))])
    for tamper in (dict(turns=["h"]), dict(excluding=[20]*2), dict(pairs=[])):
        with pytest.raises(ValueError):
            audit.check_stress("A", "销量", dict(result, rows=[dict(row, **tamper)]))
    audit.rows["A", "商城"].pop("b")
    with pytest.raises(ValueError):
        audit.check_stress("A", "销量", result)
    missing = dict(channel="商城", comparable=2, missing=["b"], metric="量", status="limited")
    assert audit.check_stress("A", "销量", dict(result, rows=[missing])) == 0


def test_disposition_retains_actual_objection_and_channel(study):
    audit, prompts, answers = study
    a = answers["t"]
    d = a["decision"]
    d.update(method="premise-review-v1", disposition="维持", limits=deepcopy(d["market"]),
             diagnosis=dict(d["final"], priority="defend", premise="仍有优势", alternative="先核报送"),
             challenge=dict(outcome="limit", ref="F1", reason="不应外推"),
             calls=[dict(phase=p) for p in ("diagnose", "challenge", "decide")])
    d["final"].update(priority="defend", outcome="keep", ref="F1", response="只守本渠道")
    a["report"] += "不应外推，维持，只守本渠道。"
    assert audit.check(prompts, answers)["decisions"] == 1
    for key, change in (("limits", []), ("method", "unknown"), ("calls", list(reversed(d["calls"]))),
                        ("final", dict(d["final"], ref="F2")), ("final", dict(d["final"], priority="test")),
                        ("final", dict(d["final"], response="换掉反馈")),
                        ("limits", [dict(d["limits"][0], channel="其他")])):
        bad = deepcopy(answers)
        bad["t"]["decision"][key] = change
        with pytest.raises(ValueError):
            audit.check(prompts, bad)
