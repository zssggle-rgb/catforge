"""Same-message script decisions and the real MCP SDK to card boundary."""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm.campaign import CampaignBrief, CampaignChannel, CampaignPlan, build_campaign
from catforge_gtm.catalog import Fact
from catforge_gtm.cli import PROFILE
from catforge_gtm.content_script import ContentScript, ScriptBrief, build_content_script
from catforge_gtm.content_script_report import describe_content_script
from catforge_gtm.message_strategy import MessageFocus, MessageStrategy, build_message_strategy
from catforge_gtm.profile import ContentScriptReport, ProfileRequest, get_sku_profile
from catforge_gtm.transport import create_app
from test_message_strategy import _install_case, _live_scope, profiles
from test_transport import client

FOCUS = MessageFocus(topics=("小厨房",), terms=("小厨房",))
MODEL = "BCD-505EXAMPLE"
WIDTH = "机身宽度低至79厘米"


def _case(profiles, *, excerpt=WIDTH, source=None, people=None, smell=False, support="厂家描述"):
    definition, demand = _install_case(profiles)
    need, = demand.needs
    _, base = need.criteria
    old = definition.points["S4"]
    quote = old.quotes[0].model_copy(update={"excerpt": excerpt})
    rows = tuple(m.model_copy(update={"value": source or excerpt}) if m.evidence_id == quote.evidence_id else m
                 for m in definition.originals)
    point = old.model_copy(update={"name": excerpt, "statement": excerpt, "quotes": (quote,)})
    target = base.responses[0].point.model_copy(update={"name": excerpt})
    response = base.responses[0].model_copy(update={
        "point": target, "statement": excerpt, "quotes": (quote,), "support": support,
        "prerequisites": ("按说明设置",) if smell else ("核对机身和安装预留",)})
    subject = "串味控制" if smell else "嵌入尺寸"
    criterion = base.model_copy(update={"name": subject, "standard": subject, "responses": (response,),
                                        "local_audiences": people or {"A2": "经常备餐的家庭"}})
    scene = need.scenes[0].model_copy(update={"name": "熟食和水果一起放" if smell else "小户型厨房"})
    need = need.model_copy(update={"criteria": (criterion,), "scenes": (scene,),
                                   "question": "怎么避免串味？" if smell else "小厨房放得下吗？"})
    fact = Fact(evidence_id="zero", kind="parameter", source="fixture", value=0.0)
    product = definition.product.model_copy(update={"model": MODEL, "brand": "样牌", "facts": (fact,)})
    definition = definition.model_copy(update={"points": dict(definition.points, S4=point),
                                              "originals": rows, "product": product})
    return _live_scope((definition, demand.model_copy(update={"needs": (need,), "product": product})))


def _plan(case, *, goal="comparison", channel="short_video", availability="available",
          resources=("同款样机", "素材许可"), withdrawn=(), focus=FOCUS):
    strategy = build_message_strategy(*case, focus_need="Q1", message_focus=focus)
    media = CampaignChannel(channel=channel, availability=availability, resources=resources, withdrawn=withdrawn)
    return strategy, build_campaign(strategy, CampaignBrief(goal=goal, channels=(media,)))


def test_script_review_bindings_and_three_part_preview(profiles):
    case = _case(profiles)
    strategy, campaign = _plan(case, goal=None)
    s = build_content_script(strategy, campaign, ScriptBrief(channel="short_video"))
    assert s.method_version == "1.1" and not s.sections and len(s.preview_sections) == 3
    assert s.state == "partial" and s.review.mode == "preview" and s.review.campaign_brief.goal is None
    assert "机身尺寸不能直接当作开孔尺寸" in s.preview_sections[2].wording
    assert "镜头只拍型号" not in str(s.preview_sections) and not s.preview_sections[1].resources
    assert len(set(s.closing_options.values())) == 3 and "向导购" not in str(s.closing_options)
    assert s.review.lead == strategy.reviews[0] and s.review.campaign_binding == campaign.delivery.binding
    assert s.review.fact_count == len(s.review.claims) == 1
    claim, = s.review.claims
    assert (claim.scene, claim.excerpt, claim.qualifiers, claim.field) == ("U1", WIDTH, ("低至",), "value")
    assert s.sources[claim.evidence_id].value == claim.excerpt
    assert s.preview_sections[2].references == (claim.evidence_id,)
    assert ContentScript.model_validate_json(s.model_dump_json()).model_dump() == s.model_dump()
    wire = build_content_script(MessageStrategy.model_validate_json(strategy.model_dump_json()),
                                CampaignPlan.model_validate_json(campaign.model_dump_json()), s.brief)
    assert wire.model_dump() == s.model_dump()
    for goal in s.closing_options:
        plan = _plan(case, goal=goal)
        chosen = build_content_script(*plan, s.brief)
        assert not chosen.preview_sections and not chosen.closing_options and len(chosen.sections) == 4
        assert chosen.sections[-1].wording == s.closing_options[goal]
        assert chosen.review.campaign_binding != s.review.campaign_binding


def test_channel_actions_and_withdrawal(profiles):
    case = _case(profiles)
    scripts = []
    for channel, assets, check in (
        ("short_video", ("同款样机",), "镜头只拍型号"),
        ("livestream", ("直播间", "主播", "同款样机"), "场控复述"),
        ("product_page", ("页面位",), "左栏写用户需求"),
        ("store", ("同款展机",), "展机铭牌"),
    ):
        pair = _plan(case, channel=channel, resources=(*assets, "素材许可"))
        script = build_content_script(*pair, ScriptBrief(channel=channel))
        assert script.state == "draft" and len(script.sections) == 4
        assert check in script.sections[1].editorial and "素材许可" in script.sections[1].resources
        assert script.review.mode == ("documents" if channel == "product_page" else "physical")
        assert "不拍装入效果" in script.sections[1].editorial
        scripts.append(script)
        for setting in ({"withdrawn": ("素材许可",)}, {"availability": "unknown"}, {"availability": "planned"},
                        {"withdrawn": (assets[0],)}, {"availability": "unavailable"}):
            new = _plan(case, channel=channel, resources=(*assets, "素材许可"), **setting)
            current = build_content_script(*new, script.brief)
            assert current.state == "partial" and current.review.mode == "preview"
            assert current.review.campaign_binding != script.review.campaign_binding
            assert not any(x.resources for x in current.sections)
            assert "镜头只拍型号" not in str(current.sections) and "展机铭牌" not in str(current.sections)
            if setting.get("availability") == "unavailable":
                assert not current.sections and not current.selection.channel
            else:
                assert len(current.sections) == 4
    assert len({s.sections[0].wording for s in scripts}) == 4
    assert len({s.sections[2].wording for s in scripts}) == 1
    docs = _plan(case, resources=("同款样机", "素材许可", "资料核对表"), withdrawn=("同款样机",))
    s = build_content_script(*docs, ScriptBrief())
    assert s.review.mode == "documents" and "同款样机" not in s.sections[1].resources
    assert "同款样机" in s.review.campaign_brief.channels[0].resources and "已撤下" in s.review.limits
    with pytest.raises(ValueError, match="已经变化"):
        build_content_script(docs[0], docs[1].model_copy(update={"channels": scripts[0].channels}), ScriptBrief())
    for limit in ("限用", "仅供内部培训", "不准实拍", "图文授权仅供预审", "禁止外传", "素材只允许内部审核",
                  "仅用于内部评审", "仅供本店使用", "拍开门效果", "本店专用", "素材只允许经销商使用", "限在本店使用"):
        restricted = _plan(case, resources=("同款样机", "素材许可", limit))
        with pytest.raises(ValueError, match="使用范围"):
            build_content_script(*restricted, ScriptBrief())
    with pytest.raises(ValueError, match="使用范围"):
        build_content_script(*_plan(case, withdrawn=("此渠道的拍摄权",)), ScriptBrief())
    unknown = _plan(case, resources=("试拍排期",))
    preview = build_content_script(*unknown, ScriptBrief())
    assert preview.review.mode == "preview" and preview.channels[0].resources == ("试拍排期",)
    invited = _plan(case, goal="qualified_inquiry", resources=("同款样机", "素材许可", "同款安装图", "咨询入口"))
    assert "向导购" in build_content_script(*invited, ScriptBrief()).sections[-1].wording


def test_same_topic_selection_and_no_reuse_after_a_change(profiles):
    case = _case(profiles, people={"A2": "老人家庭", "A3": "年轻人家庭"})
    pair = _plan(case)
    request = ScriptBrief(channel="short_video")
    pending = build_content_script(*pair, request)
    assert not pending.sections and not pending.review.fact_count and len(pending.audiences) == 2
    selected = build_content_script(*pair, ScriptBrief(channel="short_video", audience="A2", scene="U1"))
    assert "老人家庭" in selected.sections[0].editorial
    other = build_content_script(*pair, ScriptBrief(audience="A3"))
    assert selected.sections != other.sections
    for invalid in (ScriptBrief(audience="A1"), ScriptBrief(scene="U9"), ScriptBrief(channel="store")):
        with pytest.raises(ValueError, match="需要来自"):
            build_content_script(*pair, invalid)
    smell = _plan(_case(profiles, smell=True, excerpt="双系统独立制冷"), focus=MessageFocus(topics=("串味",)))
    revised = build_content_script(*smell, request)
    assert "熟食" in revised.sections[1].wording and "闻味对比" in revised.sections[1].editorial
    assert "预留位" not in str(revised.sections) and WIDTH not in str(revised.sections)
    assert revised.review.lead.binding != selected.review.lead.binding
    with pytest.raises(ValueError, match="已经变化"):
        build_content_script(smell[0], pair[1], request)
    for invalid in (_case(profiles, excerpt="79厘米", source=WIDTH), _case(profiles, excerpt="完美适配所有厨房"),
                    _case(profiles, support="缺少直接依据"), _case(profiles, support="不支持嵌入")):
        blocked = build_content_script(*_plan(invalid), request)
        assert not blocked.sections and not blocked.preview_sections and not blocked.review.fact_count
    with pytest.raises(ValueError, match="原文"):
        _plan(_case(profiles, source="没有所选引文"))


def test_candidate_channels_legacy_receipts_and_quote_scope(profiles):
    # Re-read the old format without granting a 1.1 approval or adding a claim.
    case = _case(profiles)
    strategy = build_message_strategy(*case, focus_need="Q1")
    old = build_campaign(strategy, CampaignBrief(goal="recall"))
    legacy = build_content_script(strategy, old, ScriptBrief(channel="short_video"))
    query = ProfileRequest(sku=MODEL, lookup="model", profile_type="content_script", focus_need="Q1",
                           script_brief=legacy.brief, campaign_brief=old.brief)
    report = ContentScriptReport(**describe_content_script(legacy, query))
    assert report.content_script.method_version == "1.0" and report.content_script.review is None
    assert "制作说明" in report.text()

    strategy = build_message_strategy(*case, focus_need="Q1", message_focus=FOCUS)
    options = build_campaign(strategy, CampaignBrief(goal="recall"))
    preview = build_content_script(strategy, options, legacy.brief)
    assert preview.state == "partial" and preview.review.mode == "preview"
    assert "仅备选" in preview.review.limits
    pending = build_content_script(strategy, options, ScriptBrief())
    request = query.model_copy(update={"message_focus": FOCUS, "script_brief": pending.brief})
    assert "本次计划列出的渠道" in ContentScriptReport(**describe_content_script(pending, request)).text()

    for topic, wording, expected in [
        ("机身宽度", "占地仅约0.46平方米", False), ("机身厚度", "60cm超薄机身设计", True),
        ("嵌入尺寸与占地", "抽屉取物", False), ("能耗", "支持节能模式", True),
        ("净化除菌净味效果", "并通过权威认证", False), ("净化除菌净味效果", "双净技术", True),
        ("冷冻区容量", "支持海量食材囤储", False), ("冷冻区容量", "269L冷冻空间", True),
        ("机身宽度", "机身宽度约79厘米", True), ("机身宽度", "机身宽度79厘米无需留缝", False),
    ]:
        definition, demand = _case(profiles, excerpt=wording)
        need, = demand.needs
        criterion = need.criteria[0].model_copy(update={"name": topic, "standard": topic})
        demand = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (criterion,)}),)})
        pair = _plan((definition, demand), focus=MessageFocus())
        script = build_content_script(*pair, ScriptBrief())
        assert bool(script.sections) is expected, topic
        if expected:
            assert wording in script.sections[2].wording


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for the script adapter")
def test_sdk_script_to_card_and_numbered_answers(profiles, monkeypatch):
    case = _case(profiles)
    monkeypatch.setattr("catforge_gtm.profile._lookup", lambda snaps, query: (None, None))
    monkeypatch.setattr("catforge_gtm.profile.read_product_definitions", lambda *a, **kw: {"A": case[0]})
    monkeypatch.setattr("catforge_gtm.profile.read_consumer_demands", lambda *a, **kw: {"A": case[1]})

    async def receive():
        def execute(request):
            return get_sku_profile({}, request)

        app = create_app("fixture", workflows={PROFILE.name: (PROFILE, ProfileRequest, execute)},
                         check_current=lambda: None)
        examples = []
        async with client(app) as session:
            scenarios = [
                ("给{}写一份面向小厨房家庭的短视频脚本。", "short_video", (), None),
                ("{}，面向小厨房，完成比较，短视频可用，有同款样机和素材许可，写脚本。",
                 "short_video", ("同款样机", "素材许可"), None),
                ("{}，面向小厨房，完成比较，短视频可用，有同款样机和素材许可，但许可已收回，写脚本。",
                 "short_video", ("同款样机",), "素材许可"),
                ("{}，面向小厨房，完成比较，门店可用，有同款展机、素材许可和资料核对表，但展机已撤走，写讲解稿。",
                 "store", ("素材许可", "资料核对表"), "同款展机"),
                ("{}，面向小厨房，完成比较，直播可用，有直播间、主播、同款样机和素材许可，写话术。",
                 "livestream", ("同款样机", "素材许可", "直播间", "主播"), None),
                ("{}，面向小厨房，完成比较，详情页可用，有页面位和素材许可，写文案。",
                 "product_page", ("素材许可", "页面位"), None),
                ("{}，面向小厨房，写门店讲解稿，门店不可用。", "store", (), None),
                ("{}，只讲串味，写短视频脚本。", "short_video", (), None),
            ]
            for i, (prompt, channel, resources, withdrawn) in enumerate(scenarios):
                media = CampaignChannel(channel=channel, availability="unavailable" if i == 6 else
                                        "available" if resources else "unknown", resources=resources,
                                        withdrawn=(withdrawn,) if withdrawn else ())
                goal = "comparison" if resources else None
                focus = FOCUS if i != 7 else MessageFocus(topics=("串味",), terms=("串味",))
                query = ProfileRequest(sku=MODEL, lookup="model", profile_type="content_script", message_focus=focus,
                                       campaign_brief=CampaignBrief(goal=goal, channels=(media,)),
                                       script_brief=ScriptBrief(channel=channel))
                args = query.model_dump(mode="json", exclude_none=True)
                validate(args, PROFILE.inputSchema)
                reply = await session.call_tool(PROFILE.name, args)
                assert not reply.isError, reply.content
                data = reply.structuredContent
                if i in (0, 1, 7):
                    validate(data, PROFILE.outputSchema)
                assert ContentScriptReport.model_validate(data).model_dump(mode="json") == data
                script = data["content_script"]
                assert "period" not in script["scope"] and "algorithm" not in data["scope"]
                assert script["review"]["mode"] == ["preview", "physical", "preview", "documents",
                                                    "physical", "documents", "preview", "preview"][i]
                assert len(script["sections"]) == (4 if resources else 0)
                assert len(script["preview_sections"]) == (3 if i == 0 else 0)
                if i < 6:
                    assert WIDTH in reply.content[0].text and "制作说明" in reply.content[0].text
                if i == 1:
                    previous = data
                    for question in data["follow_ups"]:
                        follow = {"analysis_id": data["analysis_id"], "question": question["question"]}
                        again = await session.call_tool(PROFILE.name, dict(args, version=data["version"], follow_up=follow))
                        assert not again.isError and again.structuredContent["reply"] == question
                if i == 2:
                    previous_question = previous["follow_ups"][0]["question"]
                    old = {"analysis_id": previous["analysis_id"], "question": previous_question}
                    changed = await session.call_tool(PROFILE.name, dict(args, follow_up=old))
                    assert changed.isError and not changed.structuredContent
                examples.append({"data": data, "prompt": prompt.format(MODEL)})
        return examples

    examples = asyncio.run(receive())
    subprocess.run(["node", "--input-type=module", "-e", """
        import assert from 'node:assert/strict';
        import { readFileSync } from 'node:fs';
        import study from './tools/openclaw/manager-answer/studies/CS-03.mjs';
        const { dispatch } = await import('./tools/openclaw/manager-answer/dispatch.mjs');
        const { managerCard } = await import('./tools/openclaw/feishu-expert/card.mjs');
        const { captureReceipt, followEvidence, resolveFollow } = await import('./tools/openclaw/manager-answer/follow-binding.mjs');
        const examples = JSON.parse(readFileSync(0, 'utf8'));
        const signal = new AbortController().signal;
        for (const {data, prompt} of examples) {
          const s = data.content_script;
          const input = {prompt, models:[s.product.model]};
          const ctx = {...input, args:study.args(input)};
          assert.deepEqual(ctx.args.campaign_brief,s.review.campaign_brief,prompt);
          assert.equal(study.verify(data,ctx),true);
          const out = await dispatch(prompt, signal, {
            read: (tool,args) => captureReceipt(tool,args,structuredClone(data)),
            pick: (skill, request) => {assert.equal(request.study,'CS-03'); return 'PICK 0 1 3';}
          });
          const card = JSON.stringify(managerCard(out));
          for (const line of [...s.sections,...s.preview_sections]) {
            assert.ok(card.includes(line.wording) && card.includes(line.editorial));
          }
          assert.ok(card.includes(data.summary));
          if(s.preview_sections.length) assert.ok(Object.values(s.closing_options).every(x=>card.includes(x)));
          const saved = followEvidence(out);
          assert.equal(out.followUps.length,3);
          for(const [index,item] of out.followUps.entries()){
            const row = await resolveFollow(saved,{number:index+1,question:item.question},signal);
            assert.equal(row.answer,data.follow_ups.find(x=>x.question===item.question).answer);
          }
        }
        const {data,prompt} = examples[1];
        for (const change of [
          (s,d)=>s.review.claims[0].excerpt=s.review.claims[0].excerpt.replace('低至',''),
          s=>s.sources['raw-S4'].value='79厘米', s=>s.review.claims[0].field='tag',
          s=>s.selection.scene='U2', s=>s.message.route.need_number='Q9',
          s=>s.review.lead.point_node='other', s=>s.review.campaign_binding='0'.repeat(64),
          s=>s.sections[2].wording=s.sections[2].wording.replace('低至',''),
          s=>s.sections[2].references=['wrong'], s=>s.sections.reverse(),
          s=>s.channels[0].resources=[], s=>s.review.campaign_brief.goal='recall',
          s=>s.review.campaign_brief.channels[0].withdrawn=['素材许可'],
          s=>s.review.lead.limits=[], s=>s.product.model='BCD-505OTHER',
          (s,d)=>d.provenance.evidence[1].field_path=d.provenance.evidence[2].field_path,
          (s,d)=>d.follow_ups[1].answer='已通过', (s,d)=>d.analysis_id=examples[0].data.analysis_id
        ]) {
          const copy=structuredClone(data);
          change(copy.content_script,copy);
          let picked=false;
          await assert.rejects(dispatch(prompt,signal,{
            read:(tool,args)=>captureReceipt(tool,args,copy), pick:()=>{picked=true;return 'PICK 0 1 3'}
          }));
          assert.equal(picked,false);
        }
    """], input=json.dumps(examples, ensure_ascii=False), text=True, check=True,
                   cwd=Path(__file__).resolve().parents[3], timeout=30)
