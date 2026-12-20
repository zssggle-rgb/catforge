import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm.catalog import Selector
from catforge_gtm.cli import PROFILE, application
from catforge_gtm.observations import Selection
from catforge_gtm.profile import ProfileRequest, get_sku_profile
from catforge_gtm.purchase_decision import PurchaseDecision, read_purchase_decision
from catforge_gtm.purchase_decision_report import describe_purchase_decision
from test_demand import snap as contextual_snap  # noqa: F401
from test_knowledge import bundle  # noqa: F401
from test_profile import snap  # noqa: F401
from test_retail import extra, review
from test_transport import client


def check_adapter(receipt, prompt):
    # The CI workflow has Node, while a standalone Python distribution may not.
    module = Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer/studies/CI-05.mjs"
    if not module.exists() or not shutil.which("node"):
        pytest.skip("CI-05 cross-language check requires the repository and Node")
    result = subprocess.run(
        ["node", "--input-type=module", "-e", """
import study from "./CI-05.mjs";
import {readFileSync} from "node:fs";
const [data, prompt] = JSON.parse(readFileSync(0, "utf8"));
const models = [data.purchase_decision.product.model];
const ctx = {prompt, models, category:data.scope.category_code};
ctx.args = study.args(ctx);
if (study.verify(data, ctx) !== true) throw Error("CI-05 verification failed");
process.stdout.write(JSON.stringify(study.present(data, ctx)));
"""], cwd=module.parent, input=json.dumps([receipt, prompt]), text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_purchase_decision_reuses_only_the_linked_point(snap):
    sku = Selector(role="own", value="A")
    decision = read_purchase_decision(snap, sku)
    assert decision == PurchaseDecision.model_validate_json(decision.model_dump_json())
    assert decision.source_methods == {"CI-04": "1.0", "PR-05": "1.0"}
    factor, = decision.factors
    assert factor.stage == "shortlist" and factor.confidence == "conditional"
    assert factor.need.criteria[0].responses[0].point.node == decision.points["S1"].node
    assert decision.points["S1"].specifications[0].material.value == 0
    assert decision.status == "partial" and not decision.direct.reasons


def test_shortlist_uses_same_question_and_respects_missing_links(contextual_snap):
    # CI-04's fixture includes a group without the PR-05 membership edges.
    profile = contextual_snap.knowledge.profiles["A"]
    del profile.definitions["M1"]
    profile.relations[:] = [edge for edge in profile.relations if edge.target != "M1"]
    query = ProfileRequest(sku="A", profile_type="purchase_decision")
    d = read_purchase_decision(contextual_snap, Selector(role="own", value="A"))
    factor, = d.factors
    need = factor.need

    def detail(stage, criteria):
        item = factor.model_copy(update={"stage": stage, "need": need.model_copy(update={"criteria": criteria})})
        return describe_purchase_decision(d.model_copy(update={"factors": (item,)}), query)["report"].findings[0].detail

    text = detail("shortlist", need.criteria)
    assert all(v in text for v in ("重视节能的家庭", "夏季", "降低能耗", "核实不满足", "节能模式", "登记值为0"))
    assert "无关任务" not in text and "S1@T1" not in text
    assert "同等条件" in detail("compare", need.criteria)
    assert "尚未被列为" in detail("other", need.criteria)
    assert "缺少同题选择标准" in detail("shortlist", ())
    criterion, = need.criteria
    missing = criterion.responses[0].model_copy(update={"point": None, "quotes": ()})
    for responses, expected in (((missing,), "仍未知"), ((*criterion.responses, missing), "不能据此排除")):
        weak = detail("shortlist", (criterion.model_copy(update={"responses": responses}),))
        assert expected in weak and "补齐" in weak and "满足时可列入" not in weak


def test_explicit_reasons_and_choices_remain_separate(snap):
    a, x = (snap.catalog.view(sku).model for sku in ("A", "X"))
    selected = Selection(event="first", own="A", competitor="X", evidence_id="choice", source="fixture",
                         quote=f"看过{a}，最后因容量选{x}", day="2026-12-02",
                         choice_quote=f"选{x}", chosen="X", reason="因容量")
    compared = selected.model_copy(update={"event": "second", "evidence_id": "compared", "chosen": None,
                                            "choice_quote": None})
    s = extra(snap, reviews=[review(1, phase="reason"), review(2, phase="reason"),
                             review(3, phase="reason", event="pending", confidence="uncertain"),
                             review(4), review(5, sku="X", phase="reason")],
              selections=[selected, compared])
    report = get_sku_profile({"REFRIGERATOR": s}, ProfileRequest(sku="A", profile_type="purchase_decision"))
    direct = report.purchase_decision.direct
    reason, = direct.reasons
    assert reason.denominator == reason.support == reason.unknown == 1
    assert {r.evidence_id for r in reason.sources} == {"1", "2"}
    assert direct.choices == (selected,)
    assert "选择记录中的另一款" in report.text() and "因容量" in report.text()
    assert "可能影响入选" in report.text() and "消费者自述购买理由" in report.text()
    assert "1 条选择另一款" in report.summary and "缺少同条件可比报价" in report.text()


def test_mixed_review_shows_both_sides_and_choice_without_reason(snap):
    a, x = (snap.catalog.view(sku).model for sku in ("A", "X"))
    selected = Selection(event="event", own="A", competitor="X", evidence_id="choice", source="fixture",
                         quote=f"在{a}和{x}之间选{a}", choice_quote=f"选{a}", day="2026-12-02",
                         chosen="A", own_cny=500, competitor_cny=400, comparable=True, terms_evidence="same")
    s = extra(snap, reviews=[review(1, phase="reason"), review(2, phase="reason"),
                             review(3, phase="reason", stance="counter", excerpt="开门卡顿", quote="卡顿")],
              selections=[selected])
    report = get_sku_profile({"REFRIGERATOR": s}, ProfileRequest(sku="A", profile_type="purchase_decision"))
    reason, choice = report.report.findings[-2:]
    assert "混合 1" in reason.detail and "共 1 个事件" in reason.detail
    assert "2026-01-01 至 2026-12-31" in reason.detail and "卡顿" in reason.detail
    assert reason.detail.count("顺畅") == 1
    assert "同一事件" in reason.detail
    assert "未交代" in choice.detail and "选择本款" in choice.detail and "不能由" in choice.detail
    assert selected.quote in choice.detail and selected.evidence_id in choice.detail


def test_counterexample_is_independent_then_recent_and_bound_to_exact_excerpt(snap):
    s = extra(snap, reviews=[
        review(1, phase="reason", event="mixed", day="2026-12-08"),
        review(2, phase="reason", event="mixed", stance="counter", day="2026-12-08",
               excerpt="开门费劲", quote="费劲"),
        review(3, phase="reason", event="counter", stance="counter", day="2026-12-04",
               excerpt="开门困难", quote="困难"),
        review(4, phase="reason", event="prior", stance="counter", day="2026-12-01"),
        review(5, phase="reason", event="mixed", topic="噪声"),
        review(6, phase="experience", event="experience"),
    ])
    report = get_sku_profile({"REFRIGERATOR": s}, ProfileRequest(sku="A", profile_type="purchase_decision"))
    feedback = next(x for x in report.purchase_decision.direct.reasons if x.topic == "取放")
    assert (feedback.denominator, feedback.topic_known, feedback.counter, feedback.mixed) == (3, 3, 2, 1)
    row = next(x for x in report.report.findings if "「取放」" in x.detail)
    assert "困难" in row.detail and "费劲" not in row.detail
    refs = {e.evidence_id: e for e in report.provenance.evidence}
    assert [refs[key].excerpt for key in row.evidence_refs[1:]] == ["顺畅", "困难"]


def test_chosen_competitor_and_redacted_direction(snap):
    a, x = (snap.catalog.view(sku) for sku in ("A", "X"))
    selected = Selection(event="e", own="A", competitor="X", evidence_id="choice", source="fixture",
                         quote=f"看过{a.model}，因容量选{x.model}", day="2026-12-02",
                         choice_quote=f"选{x.model}", chosen="X", reason="因容量")
    s = extra(snap, selections=[selected])
    query = ProfileRequest(sku="X", profile_type="purchase_decision")
    result = get_sku_profile({"REFRIGERATOR": s}, query)
    direct = result.purchase_decision.direct
    assert direct.participants["X"].role == "competitor" and direct.participants["A"].brand == a.brand
    assert "选择本款" in result.report.findings[-1].detail
    card = check_adapter(result.model_dump(mode="json"), "消费者最后选了谁")
    assert card["subjects"] == [x.model] and a.model in card["primary"][0]["detail"]
    s.catalog.products["A"] = a.model_copy(update={"brand": None})
    limited = get_sku_profile({"REFRIGERATOR": s}, query)
    assert a.model not in limited.model_dump_json()
    assert not limited.purchase_decision.direct.choices and limited.purchase_decision.direct.directions[0].chose_target
    assert "仅核实选择方向" in limited.text()
    missing = check_adapter(limited.model_dump(mode="json"), "只看买家原话")
    assert [item["confidence"] for item in missing["primary"]] == ["coverage"]


def test_sdk_purchase_receipt_and_adapter_agree_on_direct_and_missing_evidence(snap):
    async def run(s):
        async with client(application(s, "fixture")) as session:
            for sku in ("A", "B"):
                result = await session.call_tool(PROFILE.name, {"sku": sku, "profile_type": "purchase_decision"})
                assert not result.isError
                data = result.structuredContent
                card = check_adapter(data, "只看买家原话")
                assert not card["optional"]
                assert all(item["confidence"] != "conditional" for item in card["primary"])
                assert "节能" not in json.dumps([card, data["follow_ups"], data["report"]["title"]], ensure_ascii=False)
                if sku == "B":
                    assert not card["primary"] and not data["follow_ups"]
                elif s.observations is None:
                    assert "暂未取得" in card["headline"] and "暂未取得" in data["report"]["title"]
                    assert all("没有" in q["answer"] or "暂未取得" in q["answer"] for q in data["follow_ups"])
                    inferred = check_adapter(data, "顾客为什么把它列入备选")
                    assert "核实不满足" in inferred["primary"][0]["detail"]
                else:
                    assert "顺畅" in card["primary"][0]["detail"]

    asyncio.run(run(snap))
    asyncio.run(run(extra(snap, reviews=[review(1, phase="reason")])))


def test_mcp_profile_query_alias_followup_and_no_evidence(snap):
    async def run():
        async with client(application(snap, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == PROFILE.name)
            args = {"sku": "A", "profile_type": "purchase_decision"}
            result = await session.call_tool(tool.name, args)
            data = result.structuredContent
            assert not result.isError and len(data["follow_ups"]) == 3
            validate(data, tool.outputSchema)
            assert data["purchase_decision"]["question_id"] == "CI-05"
            coverage = data["report"]["findings"][-1]
            assert coverage["confidence"] == "coverage" and "不能确认" in coverage["detail"]
            ref = next(e for e in data["provenance"]["evidence"] if e["evidence_id"] in coverage["evidence_refs"])
            assert ref["field_path"] == "/purchase_decision/direct"
            alias = await session.call_tool(tool.name, dict(args, sku="A型-1", lookup="model"))
            assert alias.structuredContent == data
            followup = {"analysis_id": data["analysis_id"], "question": data["follow_ups"][0]["question"]}
            reply = await session.call_tool(tool.name, dict(args, follow_up=followup, version=data["version"]))
            assert reply.structuredContent["reply"] == data["follow_ups"][0]
            empty = await session.call_tool(tool.name, dict(args, sku="B"))
            assert empty.structuredContent["status"] == "unavailable"
            assert empty.structuredContent["report"]["findings"] == []
            assert empty.structuredContent["follow_ups"] == []

    asyncio.run(run())
