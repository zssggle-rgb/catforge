import pytest

from catforge_gtm.campaign import CampaignBrief, CampaignChannel, build_campaign
from catforge_gtm.content_script import ContentScript, ScriptBrief, build_content_script
from catforge_gtm.message_strategy import build_message_strategy
from test_message_strategy import profiles


def test_script_formats_and_evidence(profiles):
    strategy = build_message_strategy(*profiles)
    channels = tuple(CampaignChannel(channel=item, availability="available")
                     for item in ("short_video", "livestream", "product_page", "store"))
    campaign = build_campaign(strategy, CampaignBrief(goal="comparison", channels=channels))
    scripts = {}
    for channel in channels:
        script = build_content_script(strategy, campaign, ScriptBrief(channel=channel.channel))
        assert script.state == "draft" and script.selection.audience == "A2" and script.selection.scene == "U1"
        assert len(script.sections) == 4 and "定期备餐" in script.sections[0].wording
        assert "同题另一客群" not in script.model_dump_json()
        assert script.sections[1].references == ("raw-S1",)
        assert "按说明分区" in script.sections[2].editorial
        assert "分区存放" in script.sections[2].wording
        assert script.sources["raw-S1"].raw_row_id == "S1"
        assert script == ContentScript.model_validate_json(script.model_dump_json())
        scripts[channel.channel] = script.sections
    assert len({tuple(beat.wording for beat in sections) for sections in scripts.values()}) == 4
    assert "定格并圈出" in scripts["short_video"][1].editorial
    assert "场控复述" in scripts["livestream"][1].editorial
    assert "左侧写选择标准" in scripts["product_page"][1].editorial
    assert "左栏记录顾客条件" in scripts["store"][1].editorial
    assert len({sections[2].references for sections in scripts.values()}) == 1
    assert not build_content_script(strategy, campaign, ScriptBrief()).sections


def test_alternatives_and_missing_context_are_reviewable(profiles):
    strategy = build_message_strategy(*profiles)
    campaign = build_campaign(strategy, CampaignBrief(goal="recall"))
    candidate = build_content_script(strategy, campaign, ScriptBrief(channel="short_video"))
    assert candidate.state == "partial" and candidate.sections
    assert any("脚本供预览" in text for text in candidate.gaps)
    no_route = strategy.model_copy(update={"messages": (), "status": "partial"})
    not_ready = build_content_script(no_route, build_campaign(no_route, campaign.brief), ScriptBrief())
    assert not_ready.state == "partial" and not not_ready.sections and not not_ready.audiences
    missing = no_route.model_copy(update={"status": "unavailable"})
    assert build_content_script(missing, build_campaign(missing, campaign.brief), ScriptBrief()).state == "unavailable"


def test_one_sku_can_select_two_different_same_topic_variants(profiles):
    definition, demand = profiles
    need, = demand.needs
    criterion, = need.criteria
    criterion = criterion.model_copy(update={"local_audiences": {**criterion.local_audiences, "A3": "家庭聚餐"}})
    scene = need.scenes[0].model_copy(update={"code": "U2", "node": "scene-U2", "name": "周末聚餐"})
    demand = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (criterion,),
                                                                         "scenes": (*need.scenes, scene)}),)})
    strategy = build_message_strategy(definition, demand)
    campaign = build_campaign(strategy, CampaignBrief(goal="recall", channels=(CampaignChannel(channel="short_video"),)))
    assert not build_content_script(strategy, campaign, ScriptBrief()).sections
    first = build_content_script(strategy, campaign, ScriptBrief(audience="A2", scene="U1"))
    second = build_content_script(strategy, campaign, ScriptBrief(audience="A3", scene="U2"))
    assert first.sections[0].wording != second.sections[0].wording
    assert "家庭聚餐" in second.sections[0].editorial and "周末聚餐" in second.sections[0].wording
    assert first.sections[2].references == second.sections[2].references == ("raw-S1",)


def test_rejects_cross_route_or_version(profiles):
    strategy = build_message_strategy(*profiles)
    campaign = build_campaign(strategy, CampaignBrief(goal="recall"))
    for brief in (ScriptBrief(scene="U9"), ScriptBrief(audience="A1"), ScriptBrief(channel="store")):
        with pytest.raises(ValueError, match="需要来自"):
            build_content_script(strategy, campaign, brief)
    with pytest.raises(ValueError, match="版本不一致"):
        build_content_script(strategy, campaign.model_copy(update={"version": "stale"}), ScriptBrief())
    bad = campaign.message.model_copy(update={"angle": "未经核对的利益"})
    with pytest.raises(ValueError, match="无法追溯"):
        build_content_script(strategy, campaign.model_copy(update={"message": bad}), ScriptBrief())
    with pytest.raises(ValueError, match="无法追溯"):
        build_content_script(strategy, campaign.model_copy(update={"sources": {}}), ScriptBrief())
