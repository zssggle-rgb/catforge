import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm.benchmark import PeerCheck, _capability, read_product_benchmarks
from catforge_gtm.catalog import Selector
from catforge_gtm.cli import PAIR, PROFILE, application
from catforge_gtm.conditions import Check, Dimension, Observation
from catforge_gtm.iteration_plan import IterationPlan, _current_candidates, build_iteration_plan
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
    with pytest.raises(ValueError, match="票数"):
        build_iteration_plan(benchmark.model_copy(update={"capabilities": (cap.model_copy(update={"target": check}),)}), pair)
    cap = _capability(check, cap.peer_checks, benchmark.market.band)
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
    with pytest.raises(ValueError, match="选购问题"):
        build_iteration_plan(benchmark, pair.model_copy(update={"own": own}))
    candidate, = _current_candidates(own.demand)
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

def _condition(snapshot, sku, title):
    profile = snapshot.knowledge.profiles[sku]
    need = profile.questions[0]
    path = need.paths[0]
    change = dict(response=title, quote=title, standard="核对机身宽度")
    profile.questions[0] = need.model_copy(update={"paths": (path.model_copy(update=change),),
                                                "text": "机身能否满足宽度限制？", "factor": "机身宽度"})
    point = next(x for x in profile.definitions.values() if x.kind == "sku_parsed_selling_point")
    point.attributes["name"] = title
    edge = next(x for x in profile.relations if x.name == "提炼自")
    edge.evidence["excerpt"] = title
    snapshot.catalog.materials[sku] = tuple(
        x.model_copy(update={"value": title}) if x.evidence_id == edge.target else x
        for x in snapshot.catalog.materials[sku])


@pytest.fixture
def measured(sized):
    for sku, brand, model, title in (("A", "样牌", "AB-505EX", "61cm宽度"), ("X", "乙牌", "XY-502WW", "600mm宽度")):
        _condition(sized, sku, title)
        item = sized.catalog.products[sku]
        sized.catalog.products[sku] = item.model_copy(update={"model": model, "brand": brand})
        sized.catalog.retail[sku] = tuple(
            row.model_copy(update={"channel": "专业电商", "quantity": Decimal(1), "amount": Decimal(80)})
            if row.channel == "电商" else row for row in sized.catalog.retail[sku])
    bands = sized.market_bands.model_copy(update={"channels": ("专业电商",)})
    return replace(sized, market_bands=bands)


WIDTH = {"metric": "body_width", "maximum": "600", "unit": "mm"}
DEPTH = {"metric": "body_depth", "maximum": "60", "unit": "cm"}
DRAWER = {"metric": "drawer_removal_90"}


def _report(snapshot, *conditions, competitor="X"):
    return compare(snapshot, PairRequest(own="A", competitor=competitor, view="iteration_plan",
                                         channel="专业电商", conditions=conditions))


def test_same_task_measurements_gate_trials_and_ranking(measured):
    r = _report(measured, WIDTH, DEPTH, DRAWER)
    p = r.iteration_plan
    assert p == IterationPlan.model_validate_json(p.model_dump_json())
    assert p.reference_state == "grouped" and p.in_group and p.benchmark_cohort == 1
    assert p.capabilities[0].benchmark is None and "同档强弱暂不可判" in r.text()
    assert p.obstacles[0].competitor_source == "peer" and p.obstacles[0].verdict == "alternative"
    assert p.requirement == "fail" and p.obstacles[1].target.status == p.obstacles[2].target.status == "unknown"
    assert p.actions["improve"][0].condition_index == 0 and p.actions["add"][0].comparison_row == 0
    assert [x.action for x in p.order] == ["improve", "retain", "verify", "verify", "add"]
    assert "10 mm" in r.text() and "柜位" in r.text()
    assert p.alignments[0].question_nodes == p.actions["add"][0].question_nodes
    cm = _report(measured, WIDTH | {"maximum": "60", "unit": "cm"}).iteration_plan
    assert cm.obstacles[0].target.excess == 1 and cm.obstacles[0].verdict == "alternative"
    for conditions in ((), (WIDTH | {"maximum": "610"},), (DEPTH,)):
        result = _report(measured, *conditions).iteration_plan
        assert not result.actions["add"] and not result.actions["improve"]
        assert result.alignments[0].status == "verify_equivalence"
    _condition(measured, "X", "612mm宽度")
    both = _report(measured, WIDTH).iteration_plan
    assert both.actions["improve"] and not both.actions["add"] and both.obstacles[0].verdict == "both_blocked"


def test_no_table_and_unassigned_models_are_not_empty_cohorts(measured):
    missing = replace(measured, market_bands=None)
    result = _report(missing)
    assert not result.iteration_plan.obstacles and "未绑定价格带表" in result.summary
    p = _report(missing, WIDTH).iteration_plan
    assert p.reference_state == "no_band_table" and p.benchmark_cohort is None and not p.capabilities
    assert p.obstacles[0].competitor_source == "direct" and p.obstacles[0].competitor.status == "pass"
    assert p.obstacles[0].target.status == "fail" and not any(p.actions.values()) and not p.order
    measured.catalog.retail.pop("X")
    outside = _report(measured, WIDTH).iteration_plan
    assert not outside.in_group and outside.obstacles[0].competitor_source == "direct"
    assert outside.benchmark_cohort == 0 and outside.actions["improve"]
    measured.catalog.retail.pop("A")
    single = _report(measured, WIDTH).iteration_plan
    assert single.reference_state == "unassigned" and single.same_market_without_band >= 2
    assert not single.order and not any(single.actions.values()) and single.benchmark_cohort is None

@pytest.mark.skipif(not shutil.which("node"), reason="Node required for full adapter")
def test_iteration_sdk_dispatch_and_bound_follow_ups(measured):
    from catforge_gtm.iteration_plan import IterationReport

    async def receive():
        receipts = []
        for snapshot in (measured, replace(measured, market_bands=None)):
            async with client(application(snapshot, "fixture")) as session:
                for conditions in ([], [WIDTH]):
                    args = dict(own="AB-505EX", competitor="XY-502WW", lookup="model", channel="专业电商",
                                view="iteration_plan", conditions=conditions)
                    reply = await session.call_tool(PAIR.name, args)
                    assert not reply.isError, reply.content
                    data = reply.structuredContent
                    validate(data, PAIR.outputSchema)
                    assert IterationReport.model_validate(data).model_dump(mode="json") == data
                    assert "algorithm" not in data["scope"] and "period" not in data["iteration_plan"]["scope"]
                    sources = data["iteration_plan"]["source_analyses"]
                    if not snapshot.market_bands and conditions:
                        for side in ("own", "competitor"):
                            for category, view in (("PR-06", "product_benchmark"), ("CI-04", "consumer_demand")):
                                fields = {"sku": args[side], "lookup": "model", "profile_type": view,
                                          "version": data["version"]}
                                if category == "PR-06":
                                    fields.update(conditions=conditions, channel=args["channel"])
                                upstream = await session.call_tool(PROFILE.name, fields)
                                assert upstream.structuredContent["analysis_id"] == sources[category + "/" + side]
                        comparison = await session.call_tool(PAIR.name, dict(
                            args, view="competitive_comparison", conditions=[], version=data["version"]))
                        assert comparison.structuredContent["analysis_id"] == sources["CR-06"]
                    receipts.append([args, data])
                    first = data["follow_ups"][0]
                    again = await session.call_tool(PAIR.name, dict(
                        args, version=data["version"], follow_up=dict(analysis_id=data["analysis_id"],
                                                                     question=first["question"])))
                    assert again.structuredContent["reply"] == first
                    wrong = dict(args, conditions=[DEPTH], version=data["version"],
                                 follow_up=dict(analysis_id=data["analysis_id"], question=first["question"]))
                    assert (await session.call_tool(PAIR.name, wrong)).isError
        return receipts

    receipts = asyncio.run(receive())
    root = Path(__file__).resolve().parents[3]
    subprocess.run(["node", "--input-type=module", "-e", """
        import assert from 'node:assert/strict';
        import { readFileSync } from 'node:fs';
        import { dispatch } from './tools/openclaw/manager-answer/dispatch.mjs';
        import { managerCard } from './tools/openclaw/feishu-expert/card.mjs';
        import { captureReceipt, followEvidence, resolveFollow } from './tools/openclaw/manager-answer/follow-binding.mjs';
        const signal = new AbortController().signal;
        for (const [args,data] of JSON.parse(readFileSync(0, 'utf8'))) {
          const prompt = 'AB-505EX 与 XY-502WW 相比，专业电商下次迭代最应补什么？' +
            (args.conditions.length ? '机身宽度上限600毫米' : '');
          const run = (receipt, pick) => dispatch(prompt, signal, {
            read: (tool, q) => {
              assert.equal(tool,'compare_products');
              assert.deepEqual({...q,conditions:q.conditions??[]},args);
              return captureReceipt(tool,q,structuredClone(receipt));
            }, pick,
          });
          const out = await run(data, (skill, req) => {
            assert.equal(skill,'catforge-competitive-comparison');
            assert.equal(req.study,'PI-02');
            return 'PICK 0 1 1';
          });
          assert.equal(out.question,'PI-02');
          assert.deepEqual(out.subjects,[args.own,args.competitor]);
          const card = JSON.stringify(managerCard(out));
          assert.ok(card.includes(data.summary));
          if (args.conditions.length) assert.ok(card.includes('超出 10 mm'));
          if (!data.iteration_plan.reference_scope) assert.doesNotMatch(card,/先处理|领先|落后|同档参考 [0-9]/);
          assert.equal(out.followUps.length,3);
          const saved = followEvidence(out);
          for (const [index, item] of out.followUps.entries()) {
            const row = await resolveFollow(saved,{number:index+1,question:item.question},signal);
            assert.equal(row.answer,data.follow_ups.find(x=>x.question===item.question).answer);
          }
          for (const change of [
            x => x.iteration_plan.comparison.own.definition.product.sku='X',
            x => x.iteration_plan.comparison.comparison.other_role='own',
            x => x.iteration_plan.comparison.competitor.demand.scope.project_id='other',
            x => x.iteration_plan.comparison.own.demand.needs[0].criteria[0].responses[0].quotes=[],
            x => x.iteration_plan.channel='平台电商',
            x => x.iteration_plan.benchmark_cohort=99,
            x => x.iteration_plan.benchmark_week='88W02',
            x => x.iteration_plan.source_analyses['CR-06']=x.iteration_plan.source_analyses['PR-06/own'],
            x => x.report.findings[0].evidence_refs=x.report.findings[1].evidence_refs,
            x => x.follow_ups[1].answer='不可追溯的答复',
            x => x.summary='竞品功能更好',
            x => x.gaps=[],
            ...(args.conditions.length ? [
              x => x.iteration_plan.obstacles[0].target.condition.unit='cm',
              x => x.iteration_plan.obstacles[0].competitor.status='fail',
              x => x.iteration_plan.obstacles[0].target.observations[0].excerpt='620mm宽度',
            ] : []),
          ]) {
            const copy = structuredClone(data);
            change(copy);
            let chosen = false;
            await assert.rejects(run(copy, () => { chosen = true; }));
            assert.equal(chosen,false);
          }
        }
    """], cwd=root, input=json.dumps(receipts, ensure_ascii=False), text=True, check=True)

def test_same_condition_new_peer_missing_proof_and_invalid_comparison(measured):
    result = _report(measured, WIDTH, competitor="Y")
    p = result.iteration_plan
    assert p.comparison.competitor.definition.product.sku == "Y"
    assert not p.in_group and p.obstacles[0].competitor.status == "unknown"
    assert not p.alignments and not p.actions["add"] and p.actions["improve"]
    assert "缺少同条件原文" in result.text()
    pair = _report(measured, WIDTH).iteration_plan.comparison
    benchmark = read_product_benchmarks(measured, [Selector(role="own", value="A")], channel="专业电商",
                                        conditions=(Dimension(**WIDTH),))["A"]
    demand = pair.own.demand
    n = demand.needs[0]
    c = n.criteria[0]
    r = c.responses[0]

    def update_response(changes):
        changed = c.model_copy(update={"responses": (r.model_copy(update=changes),)})
        need = n.model_copy(update={"criteria": (changed,)})
        own = pair.own.model_copy(update={"demand": demand.model_copy(update={"needs": (need,)})})
        return pair.model_copy(update={"own": own})

    withdrawn = build_iteration_plan(benchmark, update_response({"quotes": ()}))
    assert not withdrawn.actions["retain"] and not withdrawn.actions["add"]
    assert withdrawn.alignments[0].status == "verify_evidence"
    with pytest.raises(ValueError, match="引文"):
        build_iteration_plan(benchmark, update_response({"quotes": pair.competitor.demand.needs[0].criteria[0].responses[0].quotes}))
    with pytest.raises(ValueError, match="引文"):
        build_iteration_plan(benchmark, update_response({"common_codes": ("other",)}))
    with pytest.raises(ValueError, match="双品身份"):
        build_iteration_plan(benchmark, pair.model_copy(update={"own": pair.competitor, "competitor": pair.own}))
    with pytest.raises(ValueError, match="版本"):
        build_iteration_plan(benchmark.model_copy(update={"weekly_version": "bad"}), pair)


def test_excludes_unsupported_condition_and_claims_missing_evidence(measured):
    for invalid in ([WIDTH, WIDTH], [WIDTH | {"maximum": 0}], [WIDTH | {"unit": "m"}]):
        with pytest.raises(ValueError):
            _report(measured, *invalid)
    with pytest.raises(ValueError, match="渠道"):
        PairRequest(own="A", competitor="X", view="iteration_plan")
    _condition(measured, "A", "超薄设计")
    result = _report(measured, WIDTH, DRAWER)
    assert result.iteration_plan.requirement == "unknown"
    assert not result.iteration_plan.actions["improve"] and not result.iteration_plan.actions["add"]
    assert "先补" in result.summary


def test_known_majority_never_substitutes_for_the_named_competitor(measured):
    _condition(measured, "X", "620mm宽度")
    result = _report(measured, WIDTH)
    base = read_product_benchmarks(measured, [Selector(role="own", value="A")], channel="专业电商",
                                   conditions=(Dimension(**WIDTH),))["A"]
    cap, = base.capabilities
    target = cap.target
    passed = Check(condition=target.condition, status="pass", reason="within_limit", excess=0,
                   observations=[Observation(value=600, unit="mm", excerpt="600mm宽度", evidence_ids=["test"])])
    for count, majority in ((1, None), (3, "pass")):
        peers = tuple(base.peers[0].model_copy(update={"sku": str(i), "model": f"test-{i}"}) for i in range(count))
        checks = tuple(PeerCheck(sku=x.sku, check=passed) for x in peers)
        votes = _capability(target, cap.peer_checks + checks, base.market.band)
        projected = base.model_copy(update={"peers": base.peers + peers, "capabilities": (votes,)})
        p = build_iteration_plan(projected, result.iteration_plan.comparison)
        assert p.capabilities[0].benchmark == majority and not p.actions["add"]
        assert p.obstacles[0].verdict == "both_blocked" and p.actions["improve"]
    tied = _capability(target, cap.peer_checks + checks[:2] + (PeerCheck(sku="tie", check=target),), base.market.band)
    projected = base.model_copy(update={"peers": base.peers + peers[:2] + (peers[2].model_copy(update={"sku": "tie"}),),
                                        "capabilities": (tied,)})
    p = build_iteration_plan(projected, result.iteration_plan.comparison)
    assert p.capabilities[0].benchmark is None and p.obstacles[0].competitor.status == "fail"
