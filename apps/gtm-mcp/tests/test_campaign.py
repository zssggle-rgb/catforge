import pytest

from catforge_gtm.campaign import CampaignBrief, CampaignChannel, CampaignPlan, build_campaign
from catforge_gtm.message_strategy import build_message_strategy
from test_message_strategy import profiles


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
