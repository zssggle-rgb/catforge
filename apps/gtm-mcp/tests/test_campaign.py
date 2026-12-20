import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm.campaign import (CampaignBrief, CampaignChannel, CampaignPlan, CampaignSample,
                                   build_campaign, measure_campaign, review_asset)
from catforge_gtm.campaign_report import describe_campaign
from catforge_gtm.cli import PROFILE
from catforge_gtm.message_strategy import MessageFocus, build_message_strategy, selected_claim
from catforge_gtm.profile import CampaignReport, ProfileRequest
from catforge_gtm.transport import create_app
from test_message_strategy import _install_case, _live_scope, profiles
from test_transport import client


def test_campaign_preserves_evidence_and_distinguishes_channel_resources(profiles):
    strategy = build_message_strategy(*profiles)
    brief = CampaignBrief(goal="recall", channels=(
        CampaignChannel(channel="product_page", availability="available", resources=("现有详情页",)),
        CampaignChannel(channel="short_video", availability="planned", resources=("试拍排期",)),
    ))
    campaign = build_campaign(strategy, brief)
    assert campaign.state == "partial" and campaign.message.angle == strategy.messages[0].proposed_angle
    assert campaign.message.route == strategy.messages[0].routes[0]
    assert campaign.sources.keys() == {"raw-S1"}
    assert [item.availability for item in campaign.channels] == ["available", "planned"]
    assert "引入阶段" in campaign.pace[1] and "解释阶段" in campaign.pace[2]
    assert "正确复述人数" in campaign.measurement
    assert campaign == CampaignPlan.model_validate_json(campaign.model_dump_json())
    ready = brief.model_copy(update={"channels": brief.channels[:1]})
    assert build_campaign(strategy, ready).state == "draft"


def test_campaign_returns_options_for_unknown_brief(profiles):
    strategy = build_message_strategy(*profiles)
    unknown = build_campaign(strategy, CampaignBrief())
    assert unknown.state == "partial" and len(unknown.goal_options) == 3
    assert not unknown.channels and not unknown.pace and unknown.measurement is None
    options = build_campaign(strategy, CampaignBrief(goal="comparison"))
    assert options.state == "partial" and options.channels[0].channel == "product_page"
    assert all(item.origin == "option" and item.availability == "unknown" for item in options.channels)
    no_lead = build_campaign(strategy.model_copy(update={"messages": (), "status": "partial"}), options.brief)
    assert no_lead.state == "partial" and no_lead.message is None and not no_lead.pace and not no_lead.sources
    missing = build_campaign(strategy.model_copy(update={"messages": (), "status": "unavailable"}), options.brief)
    assert missing.state == "unavailable"


def test_campaign_rejects_unsupported_evidence_and_duplicate_channels(profiles):
    strategy = build_message_strategy(*profiles)
    with pytest.raises(ValueError, match="原文出处缺失"):
        build_campaign(strategy.model_copy(update={"sources": {}}), CampaignBrief())
    channel = CampaignChannel(channel="product_page")
    with pytest.raises(ValueError, match="宣传渠道重复"):
        CampaignBrief(channels=(channel, channel))


def _selected(profiles):
    return build_message_strategy(*_live_scope(_install_case(profiles)), focus_need="Q1",
                                  message_focus=MessageFocus(topics=("小厨房",), terms=("小厨房",)))


def _store(**changes):
    options = dict(channel="store", availability="available", resources=("同款展机", "素材许可", "同款安装图"))
    return CampaignBrief(goal="qualified_inquiry", channels=(CampaignChannel(**{**options, **changes}),),
                         confirmed=("review", "budget", "calendar", "measurement"))


def test_proposal_distinguishes_proposed_material_and_confirmed_channel(profiles):
    strategy = _selected(profiles)
    original = build_campaign(strategy, CampaignBrief())
    assert original.delivery.claim == selected_claim(strategy)
    assert original.brief.goal is None and original.goal_options and not original.pace and not original.measurement
    assert original.delivery.message_focus == strategy.message_focus and original.focus_need == "Q1"
    assert "安装图" in original.delivery.summary and "预算" in original.delivery.release
    assert [item.channel for item in original.channels] == ["short_video", "product_page"]
    assert all(item.origin == "option" and item.task.status == "option" for item in original.channels)
    assert original.message.angle == selected_claim(strategy).suggestion
    assert original.delivery.claim.limits[0] in original.delivery.core
    assert "delivery" not in build_campaign(build_message_strategy(*profiles), CampaignBrief()).model_dump()
    recall = CampaignBrief(goal="recall", channels=(
        CampaignChannel(channel="short_video", availability="planned", resources=("同款样机", "素材许可")),
        CampaignChannel(channel="product_page", availability="available", resources=("页面位", "素材许可"))))
    result = build_campaign(strategy, recall)
    page, video = result.channels
    assert "正确复述" in result.measurement and not result.pace and result.state == "partial"
    assert page.task.status == "prepare" and "缺同款安装图" in page.task.restriction
    assert video.task.status == "blocked" and not video.task.demonstration
    assert review_asset(strategy, recall, "product_page", expected=result.delivery.binding) == page
    with pytest.raises(ValueError, match="不能沿用"):
        review_asset(strategy, recall, "short_video", expected=result.delivery.binding)
    comparison = build_campaign(strategy, CampaignBrief(goal="comparison"))
    assert "到达比较页" in comparison.measurement and not comparison.pace
    assert "停止阈值" in comparison.delivery.stop and "分母为零" in comparison.measurement


def test_store_campaign_revokes_equipment_permissions_or_evidence_without_switching_channel(profiles):
    strategy = _selected(profiles)
    plan = build_campaign(strategy, _store())
    assert plan.state == "draft" and plan.pace and "咨询" in plan.measurement
    restored = CampaignPlan.model_validate_json(plan.model_dump_json())
    binding = restored.delivery.binding
    assert review_asset(strategy, _store(), "store", expected=binding).task.demonstration
    for brief in (_store(withdrawn=("展机",)), _store(withdrawn=("素材许可",)), _store(availability="unavailable"),
                  _store(resources=()), _store(availability="unknown"), _store().model_copy(update={"goal": None})):
        current = build_campaign(strategy, brief)
        assert not current.pace and current.state == "partial"
        assert all(item.channel == "store" and not item.task.demonstration for item in current.channels)
        assert all(set(item.resources).isdisjoint(item.task.withdrawn) for item in current.channels)
        with pytest.raises(ValueError, match="撤下"):
            review_asset(strategy, brief, "store", expected=binding)
    denied = build_campaign(strategy, _store(availability="unavailable"))
    assert denied.delivery.excluded == ("store",) and not denied.channels
    documents = _store(resources=("资料核对表", "素材许可"), withdrawn=("同款展机",))
    alternative = build_campaign(strategy, documents)
    assert not alternative.channels[0].task.demonstration and "资料" in alternative.channels[0].asset
    with pytest.raises(ValueError, match="撤下"):
        review_asset(strategy, documents, "store", expected=binding)
    for changed in (strategy.model_copy(update={"sources": {}}), strategy.model_copy(update={"version": "v2"})):
        with pytest.raises(ValueError, match="原主张"):
            build_campaign(changed, _store())
    for focus in (MessageFocus(topics=("串味",)), MessageFocus(audience="无关人群")):
        no_claim = build_message_strategy(*profiles, message_focus=focus)
        result = build_campaign(no_claim, _store())
        assert not result.message and not result.pace and not result.sources and not result.delivery.claim
        assert result.channels[0].task.status == "blocked"
        with pytest.raises(ValueError, match="撤下"):
            review_asset(no_claim, _store(), "store", expected=binding)
    with pytest.raises(ValueError, match="卖点条件"):
        build_campaign(build_message_strategy(*profiles), _store())
    with pytest.raises(ValueError, match="分开填写"):
        build_campaign(strategy, _store(resources=("同款展机", "素材许可", "展机已撤回")))
    with pytest.raises(ValueError, match="卖点条件"):
        ProfileRequest(sku="A", profile_type="content_script", campaign_brief=_store())


def test_independent_channel_gates_and_campaign_metrics(profiles):
    strategy = _selected(profiles)
    channel = CampaignChannel(channel="livestream", availability="available", resources=("直播间",))
    brief = _store().model_copy(update={"channels": (channel, *_store().channels)})
    plan = build_campaign(strategy, brief)
    assert plan.channels[0].task.status == "trial" and plan.channels[1].task.status == "blocked"
    assert "主播" in plan.channels[1].task.missing and all("直播" not in part for part in plan.pace)
    sample = CampaignSample(source_id="test", goal="comparison", channel="product_page", cohort="A", window="7d",
                            definition="核对完成", eligible=("a", "b", "a"), completed=("a", "a"))
    assert measure_campaign(sample).rate == 0.5 and measure_campaign(sample).change_pp is None
    control = sample.model_copy(update={"completed": (), "source_id": "base"})
    result = measure_campaign(sample, control)
    assert result.change_pp == 50 and "基线为零" in result.gap
    for update in ({"channel": "store"}, {"window": "30d"}, {"eligible": ()}, {"completed": ("z",)}):
        assert measure_campaign(sample, control.model_copy(update=update)).change_pp is None
    assert measure_campaign(sample.model_copy(update={"eligible": ()})).rate is None
    with pytest.raises(ValueError, match="重复"):
        CampaignBrief(confirmed=("review", "review"))


def test_missing_measurement_fields_are_not_shared_attribution():
    fields = dict(goal="comparison", channel="product_page", cohort="A", window="7d", definition="v1",
                  eligible=["p", "q", " p "], completed=["p", "p "])
    current = CampaignSample(**fields, source_id="s1")
    base = CampaignSample(**dict(fields, source_id="s2", completed=["p", "q"]))
    result = measure_campaign(current, base)
    assert (result.denominator, result.numerator, result.rate, result.change_pp) == (2, 1, 0.5, -50)
    assert measure_campaign(current, base.model_copy(update={"source_id": " s1 "})).rate is None
    assert measure_campaign(current, base.model_copy(update={"completed": ()})).change_pp == 50
    for key in ("cohort", "window", "definition", "source_id", "eligible", "completed"):
        for placeholder in (None, "", " ", "-", " - ", "未知", " N/A "):
            value = ["p", placeholder] if key in ("eligible", "completed") else placeholder
            left = CampaignSample(**dict(current.model_dump(), **{key: value}))
            right = CampaignSample(**dict(base.model_dump(), **{key: value}))
            for args in ((left,), (left, base), (current, right), (left, right)):
                result = measure_campaign(*args)
                assert result.gap and result.rate is None and result.change_pp is None, (key, value)
                assert result.numerator is result.denominator is None
    for key in ("eligible", "completed"):
        assert measure_campaign(current.model_copy(update={key: None})).rate is None


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for the study adapter")
@pytest.mark.parametrize("scenario", ["selected", "missing", "withdrawn", "expired", "unconfirmed", "documents"])
def test_sdk_campaign_in_dispatch_and_original_follow_ups(profiles, scenario):
    selected = scenario != "missing"
    case = _install_case(profiles) if selected else profiles
    model = "BCD-500EXAMPLE"
    product = case[0].product.model_copy(update={"model": model, "brand": "样牌"})
    case = _live_scope(tuple(profile.model_copy(update={"product": product}) for profile in case))
    focus = MessageFocus(topics=("小厨房",), terms=("小厨房",))
    phrase = "门店可用，有同款展机、素材许可和同款安装图"
    brief = _store().model_copy(update={"confirmed": ()})
    if scenario == "withdrawn":
        phrase = "门店可用，有同款展机和素材许可，但展机已撤走"
        brief = _store(resources=("素材许可",), withdrawn=("同款展机",)).model_copy(update={"confirmed": ()})
    if scenario == "expired":
        phrase = "短视频可用，有同款样机和素材许可，但素材许可已失效"
        brief = CampaignBrief(goal="qualified_inquiry", channels=(
            CampaignChannel(channel="short_video", availability="available", resources=("同款样机",),
                            withdrawn=("素材许可",)),))
    if scenario == "unconfirmed":
        phrase = "尚未确认可用的门店，有同款展机和素材许可"
        brief = _store(availability="unknown", resources=("同款展机", "素材许可")).model_copy(update={"confirmed": ()})
    if scenario == "documents":
        phrase = "门店可用，有同款展机和素材许可，但展机已被调走，仍有资料核对表"
        brief = _store(resources=("素材许可", "资料核对表"), withdrawn=("同款展机",)).model_copy(
            update={"confirmed": ()})
    query = ProfileRequest(sku=model, lookup="model", profile_type="campaign_plan", campaign_brief=brief,
                           message_focus=focus, focus_need="Q1")

    def execute(request):
        strategy = build_message_strategy(*case, focus_need=request.focus_need, message_focus=request.message_focus)
        plan = build_campaign(strategy, request.campaign_brief)
        return CampaignReport(**describe_campaign(plan, request))

    async def receive():
        app = create_app("fixture", workflows={PROFILE.name: (PROFILE, ProfileRequest, execute)},
                         check_current=lambda: None)
        async with client(app) as session:
            args = query.model_dump(mode="json", exclude_none=True)
            validate(args, PROFILE.inputSchema)
            reply = await session.call_tool(PROFILE.name, args)
            assert not reply.isError
            data = reply.structuredContent
            validate(data, PROFILE.outputSchema)
            assert data["campaign"]["delivery"]["selection"] == ("selected" if selected else "missing")
            assert "period" not in data["campaign"]["scope"] and "algorithm" not in data["scope"]
            assert CampaignReport.model_validate(data).model_dump(mode="json") == data
            return data

    data = asyncio.run(receive())
    root = Path(__file__).resolve().parents[3]
    subprocess.run(["node", "--input-type=module", "-e", """
        import study from './tools/openclaw/manager-answer/studies/CS-02.mjs';
        import assert from 'node:assert/strict';
        import { readFileSync } from 'node:fs';
        const { dispatch } = await import('./tools/openclaw/manager-answer/dispatch.mjs');
        const { managerCard } = await import('./tools/openclaw/feishu-expert/card.mjs');
        const { captureReceipt, followEvidence, resolveFollow } = await import('./tools/openclaw/manager-answer/follow-binding.mjs');
        const {data, phrase, scenario} = JSON.parse(readFileSync(0, 'utf8'));
        const model = data.campaign.product.model, signal = new AbortController().signal;
        const prompt = model + '，问题Q1，面向小厨房，合格咨询，' + phrase + '，宣传方案怎么做？';
        const input = {prompt, models: [model]};
        const ctx = {...input, args: study.args(input)};
        assert.equal(study.verify(data,ctx), true);
        const out = await dispatch(prompt,signal,{
          read: (tool, args) => captureReceipt(tool,args,structuredClone(data)),
          pick: (skill, req) => { assert.equal(req.study, 'CS-02'); return 'PICK 0 1 3' }
        });
        assert.equal(out.question,'CS-02');
        const card = JSON.stringify(managerCard(out));
        if (scenario === 'selected') {
          assert.ok(card.includes('展机铭牌与导购核对表') && card.includes('可准备'));
        } else if (scenario === 'documents') {
          assert.ok(card.includes('导购资料核对表') && card.includes('可准备'));
          assert.doesNotMatch(card, /同款实拍与条件提示卡|展机铭牌与导购核对表|具备试投条件/);
          assert.equal(data.campaign.channels[0].task.demonstration, false);
        } else {
          assert.ok(card.includes('待补证'));
          assert.doesNotMatch(card, /同款实拍与条件提示卡|展机铭牌与导购核对表|具备试投条件|可准备物料/);
          assert.equal(data.campaign.channels[0].task.demonstration, false);
        }
        const saved = followEvidence(out);
        for (const [index, item] of out.followUps.entries()) {
          const row = await resolveFollow(saved,{number:index+1,question:item.question},signal);
          assert.equal(row.answer,data.follow_ups.find(x=>x.question===item.question).answer);
        }
        for (const change of [
          d => d.campaign.channels[0].task.demonstration = !d.campaign.channels[0].task.demonstration,
          d => d.campaign.channels[0].resources = [],
          d => d.campaign.brief.channels[0].withdrawn = d.campaign.brief.channels[0].withdrawn ? [] : ['同款展机'],
          d => d.campaign.focus_need = 'Q3',
          d => d.scope.project_id = d.campaign.scope.project_id = 'wrong',
          d => d.campaign.delivery.binding = '0'.repeat(64),
          d => d.campaign.product.model = 'BCD-500OTHER',
          d => d.provenance.evidence[0].field_path = d.provenance.evidence[1].field_path,
          d => d.follow_ups[1].answer += '改动',
          d => d.campaign.delivery.claim ? d.campaign.delivery.claim.criterion_node = 'wrong' : d.campaign.pace.push('推广')
        ]) {
          const copy = structuredClone(data);
          change(copy);
          assert.throws(()=>study.present(copy,ctx), Error, String(change));
        }
    """], input=json.dumps(dict(data=data, phrase=phrase, scenario=scenario), ensure_ascii=False),
                   text=True, check=True, cwd=root, timeout=20)


def test_same_task_rebuilt_after_withdrawal_cannot_reuse_a_previous_campaign(profiles):
    definition, demand = _install_case(profiles)
    need, = demand.needs
    footprint, fit = need.criteria
    focus = MessageFocus(topics=("小厨房",))
    old = build_campaign(build_message_strategy(definition, demand, focus_need="Q1", message_focus=focus), _store())
    prior = old.delivery.binding
    assert old.message.point.code == "S4"
    # Legitimate rebuilding of both input profiles, not a mutation of a signed response.
    points = dict(definition.points, S4=definition.points["S4"].model_copy(update={"quotes": ()}))
    withdrawn = definition.model_copy(update={"points": points, "originals": tuple(
        row for row in definition.originals if row.evidence_id != "raw-S4")})
    response = fit.responses[0].model_copy(update={"quotes": ()})
    row = fit.model_copy(update={"responses": (response,)})
    for criteria in ((footprint, row), (row,)):
        revised = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": criteria}),)})
        current = build_message_strategy(withdrawn, revised, focus_need="Q1", message_focus=focus)
        next_plan = build_campaign(current, _store())
        assert next_plan.delivery.binding != prior and "raw-S4" not in next_plan.sources
        if len(criteria) == 2:
            assert next_plan.message.point.code == "S1"
        else:
            assert not next_plan.message and not next_plan.pace
        with pytest.raises(ValueError, match="撤下"):
            review_asset(current, _store(), "store", expected=prior)
    refuted = fit.model_copy(update={"standard": "不支持嵌入"})
    demand = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (refuted,)}),)})
    denied = build_message_strategy(definition, demand, focus_need="Q1", message_focus=focus)
    hold = build_campaign(denied, _store())
    assert "反证" in hold.delivery.core and not hold.message and not hold.pace
    with pytest.raises(ValueError, match="撤下"):
        review_asset(denied, _store(), "store", expected=prior)
