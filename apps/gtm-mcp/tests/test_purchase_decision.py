import asyncio

from jsonschema import validate

from catforge_gtm.catalog import Selector
from catforge_gtm.cli import PROFILE, application
from catforge_gtm.observations import Selection
from catforge_gtm.profile import ProfileRequest, get_sku_profile
from catforge_gtm.purchase_decision import PurchaseDecision, read_purchase_decision
from test_knowledge import bundle  # noqa: F401
from test_profile import snap  # noqa: F401
from test_retail import extra, review
from test_transport import client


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
            alias = await session.call_tool(tool.name, dict(args, sku="A型-1", lookup="model"))
            assert alias.structuredContent == data
            followup = {"analysis_id": data["analysis_id"], "question": data["follow_ups"][0]["question"]}
            reply = await session.call_tool(tool.name, dict(args, follow_up=followup, version=data["version"]))
            assert reply.structuredContent["reply"] == data["follow_ups"][0]
            empty = await session.call_tool(tool.name, dict(args, sku="B"))
            assert empty.structuredContent["status"] == "unavailable"
            assert empty.structuredContent["follow_ups"] == []

    asyncio.run(run())
