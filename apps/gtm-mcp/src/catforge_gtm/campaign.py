"""CS-02. Prepare a campaign proposal from an accepted same-SKU CS-01 plan."""

from typing import Literal

from pydantic import Field, model_validator

from .catalog import Material, Product, ProductScope, Record, Text, require
from .definition import SellingPoint
from .message_strategy import MessageRoute, MessageStrategy

Goal = Literal["recall", "comparison", "qualified_inquiry"]
Channel = Literal["short_video", "livestream", "product_page", "store"]
Availability = Literal["available", "planned", "unknown"]

GOALS = {
    "recall": ("记住核心卖点", "用自己的话复述核心利益", "正确复述人数 / 有效触达后答题人数"),
    "comparison": ("看懂适用条件并比较", "查看适配条件、演示或配置并完成比较", "完成条件比较人数 / 同批到达比较页人数"),
    "qualified_inquiry": ("产生合格咨询", "携带明确使用条件咨询适配", "符合事先约定条件的咨询人数 / 同批接触咨询入口人数"),
}

CHANNELS = {
    "short_video": ("短视频", "引入生活场景，演示一个重点", "短视频分镜和口播", "引入"),
    "product_page": ("商品详情页", "承接选购比较，放置可核实配置和限制", "详情页图文", "解释"),
    "livestream": ("直播", "演示操作和条件，回答现场问题", "直播讲解稿和演示清单", "解释"),
    "store": ("门店", "按实际空间或使用条件核对类同方案", "导购讲解页和现场核对表", "承接"),
}

ALTERNATIVES: dict[Goal, tuple[Channel, ...]] = {
    "recall": ("short_video", "product_page"),
    "comparison": ("product_page", "livestream"),
    "qualified_inquiry": ("product_page", "store"),
}


class CampaignChannel(Record):
    channel: Channel
    availability: Availability = "unknown"
    resources: tuple[Text, ...] = Field(default=(), max_length=8)


class CampaignBrief(Record):
    goal: Goal | None = None
    channels: tuple[CampaignChannel, ...] = Field(default=(), max_length=4)

    @model_validator(mode="after")
    def unique_channels(self):
        require(len({item.channel for item in self.channels}) == len(self.channels), "宣传渠道重复")
        return self


class CampaignMessage(Record):
    angle: Text
    point: SellingPoint
    route: MessageRoute
    confidence: Literal["conditional", "limited"]


class ChannelPlan(Record):
    channel: Channel
    phase: Literal["引入", "解释", "承接"]
    role: Text
    asset: Text
    availability: Availability
    resources: tuple[Text, ...]
    origin: Literal["brief", "option"]


class CampaignPlan(Record):
    question_id: Literal["CS-02"] = "CS-02"
    method_version: Literal["1.0"] = "1.0"
    source_method_version: Text
    version: Text
    scope: ProductScope
    product: Product
    focus_need: Text | None
    brief: CampaignBrief
    state: Literal["draft", "partial", "unavailable"]
    message: CampaignMessage | None
    sources: dict[str, Material]
    channels: tuple[ChannelPlan, ...]
    goal_options: tuple[Goal, ...]
    pace: tuple[Text, ...]
    measurement: Text | None
    gaps: tuple[Text, ...]


def _channel(item, origin):
    _, role, asset, phase = CHANNELS[item.channel]
    return ChannelPlan(channel=item.channel, phase=phase, role=role, asset=asset,
                       availability=item.availability, resources=item.resources, origin=origin)


def build_campaign(strategy: MessageStrategy, brief: CampaignBrief) -> CampaignPlan:
    """The brief records business inputs. Proposed channels and materials remain review choices."""
    gaps = []
    lead = next((msg for msg in strategy.messages if msg.action == "lead"), None)
    message = None
    sources = {}
    if lead:
        require(lead.routes and lead.routes[0].has_context and lead.proposed_angle and lead.point.quotes
                and lead.confidence != "pending", "首位建议缺少可核实的同题依据")
        route = lead.routes[0]
        message = CampaignMessage(angle=lead.proposed_angle, point=lead.point, route=route, confidence=lead.confidence)
        ids = {q.evidence_id for q in lead.point.quotes} | {ref for a in route.audiences for ref in a.source_ids}
        require(ids <= strategy.sources.keys(), "传播所需的原文出处缺失")
        sources = {key: item for key, item in strategy.sources.items() if key in ids}
        if lead.confidence == "limited":
            gaps.append("首位利益沿用厂家资料。演示与效果措辞需在使用条件内复核。")
    else:
        gaps.append("CS-01 缺少有同题场景、客群和利益依据的首位建议，先补证再定核心信息。")

    goal_options = () if brief.goal else tuple(GOALS)
    measurement = GOALS[brief.goal][2] if brief.goal else None
    if not brief.goal:
        gaps.append("传播目标待选，先确认是记住卖点、完成比较还是产生合格咨询。")
    if brief.channels:
        channels = tuple(_channel(item, "brief") for item in brief.channels)
    else:
        options = ALTERNATIVES.get(brief.goal, ())
        channels = tuple(_channel(CampaignChannel(channel=channel), "option") for channel in options)
        gaps.append("实际渠道待确认，渠道和物料仅供选择。")
    if any(item.availability != "available" for item in channels):
        gaps.append("物料、场地或人员未确认的渠道须先核对资源。")
    gaps.append("实际投放日期、预算、基线和目标阈值待品牌经理确认。")
    pace = ()
    if message and brief.goal and channels:
        order = ("引入", "解释", "承接")
        pace = ("上线前核对厂家原文、适用条件、渠道物料与同口径观测基线。",
                *(f"{phase}阶段使用{'、'.join(CHANNELS[item.channel][0] for item in channels if item.phase == phase)}。"
                  for phase in order if any(item.phase == phase for item in channels)),
                "观察窗口结束后核对达成率与样本覆盖，再决定继续或修改。")
    ready = message is not None and brief.goal and brief.channels and all(
        item.availability == "available" for item in brief.channels)
    state = "draft" if ready else "unavailable" if strategy.status == "unavailable" else "partial"
    return CampaignPlan(source_method_version=strategy.method_version, version=strategy.version, scope=strategy.scope,
                        product=strategy.product, focus_need=strategy.focus_need, brief=brief, state=state,
                        message=message, sources=sources, channels=channels, goal_options=goal_options,
                        pace=pace, measurement=measurement, gaps=tuple(gaps))
