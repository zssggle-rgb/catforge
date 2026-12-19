import asyncio

import pytest
from jsonschema import validate

from catforge_gtm.benchmark import read_product_benchmarks
from catforge_gtm.catalog import Selector
from catforge_gtm.cli import PAIR, application
from catforge_gtm.conditions import Check, Dimension, Observation
from catforge_gtm.iteration_plan import IterationPlan, build_iteration_plan
from catforge_gtm.products import PairInput, PairRequest, compare
from test_knowledge import bundle  # noqa: F401
from test_market import snap  # noqa: F401
from test_market_size import sized  # noqa: F401
from test_transport import client


def test_confirmed_condition_gives_an_upgrade_candidate_with_measurement(sized):
    condition = Dimension(metric="body_width", maximum=600, unit="mm")
    benchmark = read_product_benchmarks(sized, [Selector(role="own", value="A")], channel="电商",
                                        conditions=(condition,))["A"]
    pair = compare(sized, PairRequest(own="A", competitor="X", channel="电商", view="competitive_comparison"))
    original = build_iteration_plan(benchmark, pair)
    assert not original.actions["improve"]
    assert original.actions["retain"][0].evidence_ids
    check = Check(condition=condition, status="fail", reason="above_limit", excess=10,
                  observations=[Observation(value=610, unit="mm", evidence_ids=["measured"])])
    cap, = benchmark.capabilities
    cap = cap.model_copy(update={"target": check})
    actionable = build_iteration_plan(benchmark.model_copy(update={"capabilities": (cap,)}), pair)
    added, = actionable.actions["improve"]
    assert added.evidence_ids == ("measured",) and "600 mm" in added.acceptance
    assert "实际" in actionable.gaps[0]
    with pytest.raises(ValueError, match="版本"):
        build_iteration_plan(benchmark.model_copy(update={"version": "other"}), pair)
    with pytest.raises(ValueError, match="版本"):
        build_iteration_plan(benchmark.model_copy(update={"channel": "其他"}), pair)

    demand = pair.own.demand
    need = demand.needs[0]
    criterion = need.criteria[0]
    response = next(r for r in criterion.responses if r.point)
    second = response.model_copy(update={"point": response.point.model_copy(update={"node": "second"})})
    extra = criterion.model_copy(update={"responses": (response, second)})
    need = need.model_copy(update={"role": "辅助考虑因素", "criteria": (extra,)})
    own = pair.own.model_copy(update={"demand": demand.model_copy(update={"needs": (need,)})})
    candidate, = build_iteration_plan(benchmark, pair.model_copy(update={"own": own})).actions["simplify"]
    assert candidate.evidence_ids and "独立收益" in candidate.constraint and "成功率" in candidate.acceptance


def test_iteration_mcp_and_prior_request_signature(sized):
    baseline = PairInput(own="A", competitor="X").model_dump()
    assert PairRequest(own="A", competitor="X").model_dump(exclude={"view"}) == baseline
    args = {"own": "A", "competitor": "X", "channel": "电商", "view": "iteration_plan"}

    async def run():
        async with client(application(sized, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == PAIR.name)
            reply = await session.call_tool(tool.name, args)
            assert not reply.isError, reply.content
            data = reply.structuredContent
            validate(data, tool.outputSchema)
            plan = IterationPlan.model_validate(data["iteration_plan"])
            assert plan.question_id == "PI-02" and plan.comparison.own.definition.product.sku == "A"
            assert set(plan.actions) == {"retain", "improve", "add", "simplify"}
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            repeat = await session.call_tool(tool.name, dict(args, version=data["version"], follow_up=follow))
            assert repeat.structuredContent["reply"] == data["follow_ups"][0]
            bad = await session.call_tool(tool.name, dict(args, own="X"))
            assert bad.isError
            bad = await session.call_tool(tool.name, dict(args, channel=None))
            assert bad.isError

    asyncio.run(run())
