"""Wave 6. Run the real study builders and transport on in-memory test graphs."""

import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli, impact_report, need_choice
from catforge_gtm.catalog import ProductScope
from catforge_gtm.demand import Target
from catforge_gtm.market_size import SizingFilter
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.need_current import _peer_questions, check_copy
from catforge_gtm.need_supply import common_trial, reconcile
from catforge_gtm.new_product import read_new_product_plan
from catforge_gtm.observations import CopyRevision, Observations, Window
from catforge_gtm.portfolio_coverage_review import Standard
from catforge_gtm.profile import ProfileRequest, get_sku_profile
from test_iteration_plan import WIDTH, measured
from test_layout_findings import bundle, linked, sized, snap, valued  # noqa: F401
from test_message_strategy import profiles  # noqa: F401
from test_portfolio_coverage_review import store
from test_script_delivery import FOCUS as KITCHEN, _case
from test_transport import client

CAT = "REFRIGERATOR"
FOCUS = dict(topics=[], terms=[], audience=None)
PROFILE = dict(category_code=CAT, profile_type="message_strategy", message_focus=FOCUS, need_choice={"weeks": 4})
LINE = dict(category_code=CAT, channel="专业电商", brand="样牌", market="厨房", weeks=4,
            view="portfolio_plan", line_need="task:b")
GOAL = "针对同一项消费需求，已有产品能否解决？应调整卖点、迭代现款还是补一款新品？"


@pytest.mark.parametrize(("tool", "model", "included", "excluded"), [
    (cli.TOOL, impact_report.ChoiceReport, "coverage", "decision"),
    (cli.PROFILE, need_choice.ChoiceReport, "strategy", "coverage"),
    (cli.MARKET_SIZE, need_choice.LineReport, "decision", "strategy"),
])
def test_tool_output_uses_its_own_choice_model(tool, model, included, excluded):
    # Two different models are named ChoiceReport. Check each tool's actual
    # union branch, not just whether a definition with that name exists.
    schema = tool.outputSchema
    name = model.__name__
    assert {"$ref": f"#/$defs/{name}"} in schema["anyOf"]
    branch = schema["$defs"][name]
    expected = model.model_json_schema(mode="serialization")
    assert branch["properties"].keys() == expected["properties"].keys()
    assert set(branch["required"]) == set(expected["required"])
    assert included in branch["properties"] and excluded not in branch["properties"]


def profile(s, **changes):
    return get_sku_profile({CAT: s}, ProfileRequest(**(PROFILE | dict(sku="A") | changes)))


def test_hard_condition_before_comparison_and_no_automatic_fit(measured):
    result = profile(measured, conditions=[WIDTH])
    assert result.decision.outcome == "iterate"
    assert result.strategy.checks[0].excess == 10
    assert not result.strategy.claim and not result.strategy.competitor
    assert not result.decision.sources[1].analysis_id
    equal = profile(measured, conditions=[WIDTH | dict(maximum="61", unit="cm")])
    assert equal.strategy.checks[0].status == "pass" and equal.decision.outcome == "verify"
    opening = profile(measured, need_choice=dict(opening=dict(axis="宽", value="60", unit="cm")))
    assert not opening.strategy.checks and "柜位净宽60cm" in opening.decision.sources[1].fact
    assert len({opening.analysis_id, result.analysis_id, equal.analysis_id}) == 3
    for snap in [measured, replace(measured, market_bands=None)]:
        compared = profile(snap, competitor="X", channel="专业电商", conditions=[WIDTH])
        assert compared.strategy.product.sku == "A" and compared.strategy.competitor.sku == "X"
        assert compared.strategy.peer_checks[0].status == "pass"
        assert compared.strategy.checks == result.strategy.checks
        assert compared.decision.sources[1].analysis_id and compared.decision.outcome == "iterate"
        assert not compared.strategy.peer_nodes  # same Q1 alone never constitutes a matched task
    with pytest.raises(ValueError):
        profile(measured, conditions=[WIDTH], competitor="B")
    with pytest.raises(ValueError):
        profile(measured, conditions=[WIDTH], sku="X")


def test_sku_and_full_line_keep_different_windows_and_do_not_authorize_removal(store):
    def full(snapshot, **changes):
        return get_market_size({CAT: snapshot}, SizingRequest(**(LINE | changes)))

    negative = full(store)
    assert not negative.decision.supply.alternatives and negative.decision.outcome == "verify"
    assert any(link.sku == "A" and link.need == "task:b" and link.evidence_ids and not link.fields
               for link in negative.coverage_review.links)
    # A has a response but no battlefield. Supply the exact edge from
    # an existing field to A's own question, never X's question with the same Q1.
    a, x = [store.knowledge.profiles[s] for s in ("A", "X")]
    field = next(m for m in x.memberships if m.field == "M1")
    edge = next(r for r in x.relations if r.name == "购买问题支持入场" and r.source == field.node)
    a.memberships.append(field.model_copy(update={"sku": "A"}))
    a.definitions[field.node] = x.definitions[field.node]
    a.relations.append(edge.model_copy(update={"target": a.questions[0].node}))
    answer = full(store)
    assert any(link.sku == "A" and link.need == "task:b" and link.fields == ("M1",)
               for link in answer.coverage_review.links)
    s = answer.decision.supply
    assert s.current == ("26W05", "26W06", "26W07", "26W08") and s.previous[-1] == "26W04"
    assert s.price_period == "26W02" and s.members == ("A", "B") and s.alternatives == ("A",)
    assert s.union == ("A", "X") and float(s.revenue) == 8000 and float(s.units) == 70
    assert answer.decision.outcome == "supply" and not s.value_tests
    assert [r.question_id for r in answer.decision.sources] == ["PI-03", "PI-01"]
    short = full(store, week="26W06", weeks=2)
    assert short.decision.supply.current == ("26W05", "26W06") and short.analysis_id != answer.analysis_id
    a = profile(store, channel="专业电商", focus_need="Q1", need_choice=dict(need="task:b", market="厨房"))
    assert a.decision.supply == s and a.decision.sources[-2:] == answer.decision.sources
    missing = full(replace(store, market_bands=None))
    assert not missing.decision.supply.comparable and not missing.decision.supply.value_tests
    assert not missing.decision.supply.union and "无可比价带" in missing.decision.sources[-1].fact
    for kw in [dict(line_need="Q1"), dict(line_need="task:bad"), dict(brand=None), dict(market=None),
               dict(portfolio_trial=dict(remove_skus=["A", "B"]), version=store.version)]:
        with pytest.raises(ValueError):
            full(store, **kw)
    for bad in [dict(brand="其他", market="厨房"), dict(need="task:c")]:
        with pytest.raises(ValueError):
            profile(store, focus_need="Q1", channel="专业电商", need_choice=bad)


def test_only_two_independent_peers_in_the_same_field_survive_both_reviews(store):
    result = get_market_size({CAT: store}, SizingRequest(**LINE))
    review = result.coverage_review
    plan = result.portfolio_plan
    new = read_new_product_plan(store, SizingFilter(week="26W08"), market="厨房", channel="专业电商")
    with pytest.raises(ValueError, match="成员"):
        reconcile(plan, review, new.model_copy(update={"selected_need": LINE["line_need"]}),
                  LINE["line_need"], plan.business.members[:-1])
    # Synthetic decision boundary. The fixture alone only has one X. Add
    # another independent match to the two structured paths, then revoke it.
    gap = next(g for g in review.opportunities if not g.partial and not g.unresolved)
    decision = next(d for d in new.review.directions if d.cell.need == gap.need_key and d.cell.value == gap.value_code)
    source, = gap.competitors
    peer = source.model_copy(update=dict(sku="Z", model="ZZ-555", evidence_id="synthetic-weekly-Z"))
    roster = new.review.roster | {"Z": new.review.roster["X"].model_copy(
        update=dict(model=peer.model, evidence_id=peer.evidence_id))}
    peers = ("X", "Z")
    field = gap.fields[0].model_copy(update={"reference_skus": peers})
    standard = Standard(standard="耗电", prerequisites=("同一工况",), support="本规格可核",
                        evidence_ids=("synthetic-test-X", "synthetic-test-Z"))
    both = gap.model_copy(update=dict(direction="test_new", comparable=True, standards=(standard,), fields=(field,),
                                      competitors=(source, peer)))
    cell = decision.cell.model_copy(update={"market_reference": peers})
    joint = decision.model_copy(update=dict(cell=cell, action="prototype", fields={field.code: peers}, supported=peers))
    trial = common_trial(joint, both, roster)
    assert trial and trial.skus == peers and trial.standard == standard.standard
    assert common_trial(joint, gap, roster) is None
    for change in [dict(supported=("X",)), dict(fields={"other": peers}), dict(action="verify")]:
        assert common_trial(joint.model_copy(update=change), both, roster) is None
    for change in [dict(evidence_id="another-week"), dict(revenue=0), dict(role="own")]:
        assert common_trial(joint, both, roster | {"Z": roster["Z"].model_copy(update=change)}) is None


def test_copy_conditions_stay_in_one_title_and_in_the_authorized_window(store):
    scope = ProductScope(**store.scope.model_dump(include=set(ProductScope.model_fields)))
    def row(sku, day, titles):
        return CopyRevision(sku=sku, source="详情页", period=day, evidence_id=sku+day, titles=titles)

    earlier = row("A", "2026-01-01", ["指定模式下节能"])
    later = row("A", "2026-01-02", ["节能", "指定模式下"])
    unrelated = row("B", "2026-01-03", ["节能"])
    history = Observations(scope=scope, windows={"revisions": Window(start="2026-01-01", end="2026-01-03")},
                           revisions=[later, unrelated, earlier])

    def read(*rows):
        snap = replace(store, observations=history.model_copy(update={"revisions": rows}))
        return check_copy(snap, "A", ["节能"], ["指定模式下"])

    assert read(earlier)[0].qualified == (0,)
    audit, = read(*history.revisions)
    assert audit.revision == later and audit.quoted == (0,) and not audit.qualified
    assert read(unrelated) == ()
    with pytest.raises(ValueError, match="授权窗口"):
        read(row("A", "2026-01-04", ["错日"]))
    current = profile(replace(store, observations=history), focus_need="Q1")
    assert "历史记录" in current.decision.sources[0].limitation
    assert current.decision.sources[0].evidence_ids[-1] == later.evidence_id
    assert current.analysis_id != profile(store, focus_need="Q1").analysis_id


def assets(withdrawn=False):
    row = dict(channel="short_video", availability="available", resources=["同款样机"])
    if withdrawn:
        row["withdrawn"] = ["素材许可"]
    else:
        row["resources"].append("素材许可")
    return dict(weeks=4, campaign=dict(goal="comparison", channels=[row]),
                script=dict(channel="short_video", audience=None, scene=None))


def test_question_codes_cannot_replace_the_locked_task_or_the_selected_response(store, profiles, monkeypatch):
    identity = dict(product=store.catalog.view("A"), version=store.version, scope=store.scope)
    definition, demand = [p.model_copy(update=identity) for p in _case(profiles)]
    need, = demand.needs
    criterion, = need.criteria
    response, = criterion.responses
    selected = Target(node="fit", code="fit", name="嵌入尺寸")
    linked = response.model_copy(update=dict(common=(selected,), common_codes=("fit",)))
    criterion = criterion.model_copy(update=dict(responses=(linked,)))
    need = need.model_copy(update=dict(criteria=(criterion,), tasks=()))
    demand = demand.model_copy(update=dict(needs=(need,)))
    monkeypatch.setattr("catforge_gtm.profile.read_product_definitions", lambda *a, **k: {"A": definition})
    for module in ("profile", "need_current"):
        monkeypatch.setattr(f"catforge_gtm.{module}.read_consumer_demands", lambda *a, **k: {"A": demand})
    args = dict(focus_need="Q1", message_focus=KITCHEN, need_choice={"need": "concern:fit"})
    report = profile(store, **args)
    assert report.strategy.claim and report.strategy.task_keys == ("concern:fit",)
    moved = criterion.model_copy(update=dict(responses=(response, linked.model_copy(update={"point": None}))))
    demand = demand.model_copy(update=dict(needs=(need.model_copy(update=dict(criteria=(moved,))),)))
    with pytest.raises(ValueError, match="直接回应"):
        profile(store, **args)
    # With a task mapped, CI-03 stops using the fallback criterion. A peer
    # sharing only the other task on the same question cannot take its place.
    task = need.scenes[0].model_copy(update=dict(tags=(selected,)))
    demand = demand.model_copy(update=dict(needs=(need.model_copy(update=dict(tasks=(task,))),)))
    with pytest.raises(ValueError, match="需求键"):
        profile(store, **args)
    assert _peer_questions(demand, "task:fit", report.strategy) == (need.node,)
    assert not _peer_questions(demand, "task:other", report.strategy)
    assert not _peer_questions(demand, "concern:fit", report.strategy)


def test_same_claim_does_not_keep_withdrawn_script_approval(store, profiles, monkeypatch):
    # The layout fixture has no guaranteed usable script claim. Feed exact
    # same-SKU products and contexts to the real CS-01/02/03 builders.
    identity = dict(product=store.catalog.view("A"), version=store.version, scope=store.scope)
    definition, demand = [p.model_copy(update=identity) for p in _case(profiles)]
    monkeypatch.setattr("catforge_gtm.profile.read_product_definitions", lambda *a, **k: {"A": definition})
    monkeypatch.setattr("catforge_gtm.profile.read_consumer_demands", lambda *a, **k: {"A": demand})
    focus = dict(focus_need="Q1", message_focus=KITCHEN)
    yes = profile(store, **focus, need_choice=assets())
    no = profile(store, **focus, need_choice=assets(True))
    assert yes.analysis_id != no.analysis_id
    assert [s.question_id for s in yes.decision.sources[-2:]] == ["CS-02", "CS-03"]
    assert yes.strategy.claim and yes.strategy.claim == no.strategy.claim
    assert yes.strategy.campaign_binding == yes.strategy.script_binding
    assert yes.strategy.campaign_binding != no.strategy.campaign_binding
    assert "素材许可" in no.decision.sources[-2].fact
    assert "镜头只拍型号" in yes.decision.sources[-1].fact and "镜头只拍型号" not in no.decision.sources[-1].fact
    assert "不拍摄" in no.decision.sources[-1].fact
    assert yes.decision.outcome == "copy" and "小户型厨房" in yes.decision.sources[0].fact
    uncertain = profile(store, **focus, need_choice=assets() | dict(opening=dict(axis="宽", value="80", unit="cm")))
    assert uncertain.decision.outcome == "verify" and uncertain.strategy.claim and not uncertain.strategy.script_binding
    assert "镜头只拍型号" not in uncertain.text()
    lost = profile(store, message_focus=dict(topics=["串味"], terms=["串味"]), need_choice=assets())
    assert not lost.strategy.claim and not lost.strategy.script_binding
    assert not lost.decision.sources[-1].analysis_id and "撤下" in lost.decision.sources[-1].reconsider


@pytest.mark.skipif(not shutil.which("node"), reason="requires the manager-answer adapter")
@pytest.mark.parametrize("fixture", ["store", "measured"])
def test_sdk_joint_choice_replays_the_original_three_answers(request, fixture):
    # Mutating the pair sample renames A. They must not share a function-scoped catalog.
    snapshot = request.getfixturevalue(fixture)

    async def collect():
        rows = []
        named = PROFILE | dict(sku="XY-505A", lookup="model", focus_need="Q1")
        pair = PROFILE | dict(sku="AB-505EX", lookup="model", competitor="XY-502WW",
                              channel="专业电商", conditions=[WIDTH])
        examples = [(pair, "冰箱，AB-505EX，对标XY-502WW，专业电商，机身宽不超过600mm，" + GOAL)] if fixture == "measured" else [
            (named, "冰箱，XY-505A，Q1，" + GOAL),
            (named | dict(channel="专业电商", need_choice=dict(weeks=4, market="厨房", need="task:b")),
             "冰箱，XY-505A，Q1，专业电商，基础市场「厨房」，需求键task:b，" + GOAL),
            (LINE, "冰箱，专业电商，基础市场「厨房」，品牌「样牌」全线，需求键task:b，" + GOAL),
            (named | dict(need_choice=assets()),
             "冰箱，XY-505A，Q1，" + GOAL + "另写短视频脚本，目标是完成比较，短视频可用，有同款样机和素材许可。"),
        ]
        for args, prompt in examples:
            async with client(cli.application(snapshot, "fixture")) as session:
                name = "get_market_size" if "line_need" in args else "get_sku_profile"
                tool = next(t for t in (await session.list_tools()).tools if t.name == name)
                validate(args, tool.inputSchema)
                packet = await session.call_tool(name, args)
                assert not packet.isError, packet.content
                data = packet.structuredContent
                validate(data, tool.outputSchema)
                rows.append((name, args, prompt, data))
                for q in data["follow_ups"]:
                    follow = dict(analysis_id=data["analysis_id"], question=q["question"])
                    params = args | dict(version=data["version"], follow_up=follow)
                    assert (await session.call_tool(name, params)).structuredContent["reply"] == q
                    wrong = dict(weeks=2) if name == "get_market_size" else dict(message_focus=dict(topics=["串味"]))
                    assert (await session.call_tool(name, params | wrong)).isError
        return rows

    script = """
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {dispatch} from "./dispatch.mjs";
import {captureReceipt,followEvidence,resolveFollow} from "./follow-binding.mjs";
import {managerCard} from "../feishu-expert/card.mjs";
const signal = new AbortController().signal;
for (const [tool,args,prompt,data] of JSON.parse(readFileSync(0,"utf8"))) {
  const run = (input,pick)=>dispatch(prompt,signal,{classify:assert.fail,pick,read:(name,query)=>{
    assert.equal(name,tool);
    assert.deepEqual(query,args);
    return captureReceipt(name,query,structuredClone(input));
  }});
  const out = await run(data,()=> "PICK 0 1 2");
  const follow = followEvidence(out);
  assert.deepEqual(follow.order,[2,1,3]);
  const card = JSON.stringify(managerCard(out));
  assert.ok(card.includes(data.summary) && Buffer.byteLength(card)<28000);
  for(const [index,n] of follow.order.entries()) {
    const {question,answer}=data.follow_ups[n-1];
    assert.deepEqual(await resolveFollow(follow,{number:index+1,question},signal,assert.fail),{question,answer});
  }
  for (const tamper of [
    x=>x.decision.sources[0].analysis_id="0".repeat(64), x=>x.decision.sources.pop(),
    x=>x.decision.request.channel="另渠道", x=>x.report.findings[0].detail="无需核实即可立项",
    x=>x.follow_ups[2].answer="随时可改", x=>x.provenance.evidence[1].field_path="/version",
    x=>x.decision.supply ? x.decision.supply.members.pop() : x.strategy.product.sku="other",
    x=>x.portfolio_plan ? x.portfolio_plan.roles.pop() : x.strategy.checks.push({status:"pass"})
  ]) {
    const copy=structuredClone(data);
    tamper(copy);
    let picked=false;
    await assert.rejects(run(copy,()=>{picked=true}));
    assert.equal(picked,false);
  }
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(collect())), text=True)
