"""CS-03. Create reviewable scripts using a selected same-topic campaign route."""

from typing import Literal

from .campaign import CampaignMessage, CampaignPlan, Channel, ChannelPlan, Goal
from .catalog import Material, Product, ProductScope, Record, Text, require
from .message_strategy import MessageStrategy

FORMATS = {
    "short_video": ("开场分镜", "产品演示", "证据字幕", "结尾口播"),
    "livestream": ("开场提问", "现场演示", "资料核对", "互动收尾"),
    "product_page": ("首屏文案", "卖点图文", "证据与条件", "选购提示"),
    "store": ("导购开场", "陈列示意", "资料页说明", "选购核对"),
}

CLOSING: dict[Goal, str] = {
    "recall": "记住这一项选购关注点，下次对照机型时可以先核对它。",
    "comparison": "请对照同款配置和您的使用条件，再比较备选型号。",
    "qualified_inquiry": "可以带上计划使用的条件和完整型号，咨询是否适配。",
}


class ScriptBrief(Record):
    channel: Channel | None = None
    audience: Text | None = None
    scene: Text | None = None


class ScriptOption(Record):
    code: Text
    label: Text


class ScriptSection(Record):
    label: Text
    wording: Text
    editorial: Text
    references: tuple[Text, ...] = ()


class ContentScript(Record):
    question_id: Literal["CS-03"] = "CS-03"
    method_version: Literal["1.0"] = "1.0"
    source_methods: dict[str, Text]
    version: Text
    scope: ProductScope
    product: Product
    focus_need: Text | None
    brief: ScriptBrief
    selection: ScriptBrief
    state: Literal["draft", "partial", "unavailable"]
    audiences: tuple[ScriptOption, ...]
    scenes: tuple[ScriptOption, ...]
    channels: tuple[ChannelPlan, ...]
    message: CampaignMessage | None
    sources: dict[str, Material]
    sections: tuple[ScriptSection, ...]
    gaps: tuple[Text, ...]


def _select(options, code, error):
    if code is None:
        return options[0] if len(options) == 1 else None
    matches = [item for item in options if item.code == code]
    require(len(matches) == 1, error)
    return matches[0]


def _sections(message, channel, audience, scene, goal):
    opening, demo, proof, close = FORMATS[channel.channel]
    point, route = message.point, message.route
    refs = tuple(dict.fromkeys(q.evidence_id for q in point.quotes))
    quotes = "、".join(f"「{q.excerpt}」" for q in point.quotes)
    conditions = "、".join(route.prerequisites) or "发布前查证本款说明书中的适用条件"
    return (
        ScriptSection(label=opening, wording=f"面向{audience.label}的选购提醒。在{scene.label}时，可以先核对{route.concern}。",
                      editorial=f"用同题场景引入，面向{audience.label}。选取真实同款或标明为场景示意。"),
        ScriptSection(label=demo, wording=f"如果您关心{message.angle}，可以先看看本款的{point.name}。",
                      editorial=f"按{channel.asset}准备同款演示。保留比较前提：{conditions}。", references=refs),
        ScriptSection(label=proof, wording=f"本款厂家资料提到{quotes}。请一并核对适用条件。",
                      editorial=f"展示可授权使用的原文，完整保留限定和配置核对项。比较前提：{conditions}。",
                      references=refs),
        ScriptSection(label=close, wording=CLOSING[goal], editorial="采用已确认可用的渠道入口。发布前核对素材、资源和文案。"),
    )


def build_content_script(strategy: MessageStrategy, campaign: CampaignPlan, brief: ScriptBrief) -> ContentScript:
    require(strategy.scope == campaign.scope and strategy.version == campaign.version
            and strategy.product == campaign.product and strategy.focus_need == campaign.focus_need
            and strategy.method_version == campaign.source_method_version, "卖点与宣传方案的范围、机型或版本不一致")
    message = campaign.message
    audiences, scenes = (), ()
    if message:
        lead = next((msg for msg in strategy.messages if msg.action == "lead"), None)
        require(lead and lead.routes and lead.routes[0] == message.route and lead.point == message.point
                and lead.proposed_angle == message.angle and lead.confidence == message.confidence
                and {q.evidence_id for q in message.point.quotes} <= campaign.sources.keys()
                and all(strategy.sources.get(key) == source for key, source in campaign.sources.items()),
                "核心信息无法追溯到同题首位卖点")
        people = message.route.local_audiences or {a.local: a.name for a in message.route.audiences}
        audiences = tuple(ScriptOption(code=code, label=label) for code, label in people.items())
        scenes = tuple(ScriptOption(code=item.code, label=item.name) for item in message.route.scenes)

    gaps = [*campaign.gaps, "素材示意与产品原文需分别审核，报价、效果和权益需另行核证。"]
    channels = {item.channel: item for item in campaign.channels}
    channel_list = tuple(ScriptOption(code=key, label=key) for key in channels)
    selected_channel = _select(channel_list, brief.channel, "渠道需要来自本次宣传方案")
    selected_audience = _select(audiences, brief.audience, "客群需要来自本款同题选择标准")
    selected_scene = _select(scenes, brief.scene, "场景需要来自本款同题选购问题")
    selection = ScriptBrief(channel=selected_channel.code if selected_channel else None,
                            audience=selected_audience.code if selected_audience else None,
                            scene=selected_scene.code if selected_scene else None)
    sections = ()
    state = "unavailable" if campaign.state == "unavailable" else "partial"
    if message and campaign.brief.goal and selected_channel and selected_audience and selected_scene:
        channel = channels[selected_channel.code]
        sections = _sections(message, channel, selected_audience, selected_scene, campaign.brief.goal)
        if channel.origin == "brief" and channel.availability == "available":
            state = "draft"
        else:
            gaps.append("选定渠道或物料待确认，脚本供预览。")
    else:
        gaps.append("请确认传播目标并从同题候选中选择客群、场景和渠道，再生成脚本。")
    return ContentScript(source_methods={"CS-01": strategy.method_version, "CS-02": campaign.method_version},
                         version=campaign.version, scope=campaign.scope, product=campaign.product,
                         focus_need=campaign.focus_need, brief=brief, selection=selection, state=state,
                         audiences=audiences, scenes=scenes,
                         channels=campaign.channels, message=message, sources=campaign.sources, sections=sections,
                         gaps=tuple(dict.fromkeys(gaps)))
