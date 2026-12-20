"""CS-03. Create reviewable scripts using a selected same-topic campaign route."""

from typing import Literal

from pydantic import Field

from .campaign import CampaignBrief, CampaignMessage, CampaignPlan, Channel, ChannelPlan, Goal, build_campaign
from .catalog import Digest, Material, Product, ProductScope, Record, Text, known, require
from .message_strategy import ClaimReview, MessageFocus, MessageStrategy
from .script_copy import Mode, ScriptClaim, bind_script_claims, check_shot_resources, closing, compose

CLOSING: dict[Goal, str] = {
    "recall": "记住这一项选购关注点，下次对照机型时可以先核对它。",
    "comparison": "请对照同款配置和您的使用条件，再比较备选型号。",
    "qualified_inquiry": "可以带上计划使用的条件和完整型号，咨询是否适配。",
}

FORMAT_SECTIONS = {
    "short_video": (
        ("开场分镜", "{scene}时怕选错？{audience}可以先看{concern}。",
         "面向{audience}选择或示意{scene}画面开场，切到同款整机与完整型号。"),
        ("产品演示", "镜头拉近，先认准{model}，再看厂家资料里的{point}。",
         "型号画面后切换到本款说明或产品图，定格并圈出{check}。实物部位只能在核对同款后特写。{limit}"),
        ("证据字幕", "厂家资料：{quotes}。适用前提请看本屏。",
         "证据卡分两行显示引文与适用前提，让观众能在原画面中读完。{limit}"),
        ("结尾口播", "看完先把这一项记下来。{close}", "字幕只保留一个下一步，并与口播同时呈现。"),
    ),
    "livestream": (
        ("开场提问", "如果您在{scene}时担心{concern}，可以说说实际使用条件。",
         "先向{audience}征集一个场景问题，再展示同款完整型号。"),
        ("现场演示", "我先把{model}的型号和资料给您看。我们按{standard}这一项逐条对照。",
         "先读型号，再将镜头停在说明页的{check}。请场控复述适用前提。没有实测条件时展示资料核对过程。{limit}"),
        ("资料核对", "我按原文读一遍：{quotes}。要判断是否适用，还得核对使用条件。",
         "把原文与使用前提置顶，回答提问时沿用这两项依据。{limit}"),
        ("互动收尾", "把您的使用条件发到互动区。{close}", "用已确认的咨询入口接收问题，区分说明和待核事项。"),
    ),
    "product_page": (
        ("首屏文案", "{scene}选购指南｜{audience}先核对{concern}",
         "在机型信息下方加同题场景标签，首屏展示完整型号。"),
        ("卖点图文", "{angle}｜查看{point}说明，按{standard}核对本款。",
         "做一张对照卡：左侧写选择标准，右侧标注{check}，明确对应{model}。{limit}"),
        ("证据与条件", "厂家资料：{quotes}。查看本款适用条件后再比较。",
         "在产品图文旁展示原文出处，将限定条件紧贴对应卖点。{limit}"),
        ("选购提示", "加入备选前，请先核对型号、配置和使用条件。{close}", "将选购提示放在规格或咨询入口旁，审核后上线。"),
    ),
    "store": (
        ("导购开场", "您通常在什么情况下使用？如果是{scene}，我们先现场核对{concern}。",
         "面向{audience}询问使用条件，核对展机铭牌的完整型号。"),
        ("陈列示意", "请看这台{model}，我们把您的条件与资料上的{point}说明放在一起核对。",
         "用选购核对表左栏记录顾客条件，右栏抄录{check}，然后核对{standard}。{limit}"),
        ("资料页说明", "资料原文写的是{quotes}。我把需要逐项核实的条件给您标出来。",
         "在单页上圈出同款的出处和使用前提，请顾客逐项确认。{limit}"),
        ("选购核对", "离店前可带走这一页核对表。{close}", "在核对表写明待核项和顾客可用的咨询方式。"),
    ),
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
    resources: tuple[Text, ...] = ()


class ScriptReview(Record):
    message_focus: MessageFocus
    campaign_brief: CampaignBrief
    campaign_binding: Digest
    selection: Literal["selected", "choose", "missing"]
    lead: ClaimReview | None
    mode: Mode
    limits: Text
    claims: tuple[ScriptClaim, ...]
    fact_count: int


class ContentScript(Record):
    question_id: Literal["CS-03"] = "CS-03"
    method_version: Literal["1.0", "1.1"] = "1.0"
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
    preview_sections: tuple[ScriptSection, ...] = ()
    closing_options: dict[Goal, Text] = Field(default_factory=dict)
    review: ScriptReview | None = None
    gaps: tuple[Text, ...]


def _select(options, code, error, *, key="code"):
    if code is None:
        return options[0] if len(options) == 1 else None
    matches = [item for item in options if getattr(item, key) == code]
    require(len(matches) == 1, error)
    return matches[0]


def _sections(message, channel, audience, scene, goal, message_model):
    point, route = message.point, message.route
    refs = tuple(dict.fromkeys(q.evidence_id for q in point.quotes))
    quotes = "、".join(f"「{q.excerpt}」" for q in point.quotes)
    labels = [spec.definition.label for spec in point.specifications if not spec.caution and spec.definition.label
              and spec.definition.status == "已确认" and known(spec.material.value) is not None]
    check = "、".join(labels) or f"厂家原文「{point.quotes[0].excerpt}」"
    limit = ("待核的适用条件以厂家说明书为准。" if not route.prerequisites else
             f"适用前提：{'、'.join(route.prerequisites)}。")
    context = dict(audience=audience.label, scene=scene.label, concern=route.concern, standard=route.standard,
                   angle=message.angle, point=point.name, quotes=quotes, check=check, limit=limit,
                   model=message_model, close=CLOSING[goal])
    return tuple(ScriptSection(label=label, wording=wording.format_map(context), editorial=editorial.format_map(context),
                               references=refs if i in (1, 2) else ())
                 for i, (label, wording, editorial) in enumerate(FORMAT_SECTIONS[channel.channel]))


def build_content_script(strategy: MessageStrategy, campaign: CampaignPlan, brief: ScriptBrief) -> ContentScript:
    require(strategy.scope == campaign.scope and strategy.version == campaign.version
            and strategy.product == campaign.product and strategy.focus_need == campaign.focus_need
            and strategy.method_version == campaign.source_method_version, "卖点与宣传方案的范围、机型或版本不一致")
    if strategy.message_focus is not None or campaign.delivery is not None:
        return _reviewed_script(strategy, campaign, brief)
    message = campaign.message
    audiences, scenes = (), ()
    if message:
        lead = next((msg for msg in strategy.messages if msg.action == "lead"), None)
        require(lead and lead.routes and lead.routes[0] == message.route and lead.point == message.point and message.point.quotes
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
        sections = _sections(message, channel, selected_audience, selected_scene, campaign.brief.goal,
                             campaign.product.model)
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



def _context(message):
    if message is None:
        return (), ()
    route = message.route
    people = tuple(route.local_audiences.items()) or tuple((a.local, a.name) for a in route.audiences)
    audiences = tuple(ScriptOption(code=code, label=label) for code, label in people)
    scenes = tuple(ScriptOption(code=s.code, label=s.name) for s in route.scenes)
    for options in (audiences, scenes):
        require(len({o.code for o in options}) == len(options), "同题候选编号冲突，请核对原始选购资料")
    return audiences, scenes


def _script_lines(campaign, channel, audience, scene, claim, mode):
    key = channel.channel
    lines, comparison, end = compose(campaign.message, key, campaign.product.model, audience.label, scene.label,
                                     claim, mode)
    refs = (claim.evidence_id,)
    required = () if mode == "preview" else channel.task.required
    sections = tuple(ScriptSection(label=FORMAT_SECTIONS[key][i][0], wording=line, editorial=notes,
                                   references=refs if i == 2 else (), resources=required)
                     for i, (line, notes) in enumerate(lines))
    resources = channel.resources if mode != "preview" else ()
    if not campaign.brief.goal:
        return (), sections, {goal: closing(goal, comparison, resources) for goal in campaign.goal_options}
    last = ScriptSection(label=FORMAT_SECTIONS[key][3][0], editorial=end, resources=required,
                         wording=closing(campaign.brief.goal, comparison, resources))
    return (*sections, last), (), {}


def _reviewed_script(strategy, campaign, brief):
    delivery = campaign.delivery
    require(delivery and delivery.binding and strategy.message_focus
            and campaign.model_dump(mode="json") == build_campaign(strategy, campaign.brief).model_dump(mode="json"),
            "同题主张、物料或许可已经变化，请重新核对本次宣传方案")
    if brief.audience or brief.scene:
        require(strategy.focus_need, "请同时给出本款选购问题编号，不能跨题沿用客群或场景编号")
    audiences, scenes = _context(campaign.message)
    audience = _select(audiences, brief.audience, "客群需要来自本款同题选择标准")
    scene = _select(scenes, brief.scene, "场景需要来自本款同题选购问题")
    excluded = brief.channel in delivery.excluded
    channel = None if excluded else _select(
        campaign.channels, brief.channel, "指定渠道需要来自本次宣传方案", key="channel")
    selection = ScriptBrief(channel=channel.channel if channel else None,
                            audience=audience.code if audience else None, scene=scene.code if scene else None)
    state = "unavailable" if strategy.status == "unavailable" else "partial"
    mode, claims, sections, preview, options = "preview", (), (), (), {}
    gaps = []
    channel_gap = ("指定渠道已排除，撤下旧稿。请重新确认使用渠道。" if excluded else
                   "请选择一种本次可用的稿型，逐项核实该渠道的使用条件。")
    if not campaign.message:
        gaps.append(delivery.core)
    if not channel:
        gaps.append(channel_gap)
    if campaign.message and not (audience and scene):
        gaps.append("请在本款同一选购问题下选定一组客群和场景。")
    if channel and audience and scene:
        claim = bind_script_claims(campaign.message, campaign.sources, scene.code)
        if claim:
            mode = check_shot_resources(channel)
            claims = (claim,)
            sections, preview, options = _script_lines(campaign, channel, audience, scene, claim, mode)
            if mode != "preview":
                state = "draft"
            if preview:
                gaps.append("目标未定，前三段供讨论。请只选一个收尾再审稿。")
            if mode == "preview":
                gaps.append("仅作文字预览，不拍摄、制作或发布。")
        else:
            gaps.append("未找到能保留完整条件的同题厂家原句，暂停出稿。")
    if channel:
        task = channel.task
        limits = task.restriction if claims else "未能选定同题可用原文，暂停制作。"
        if channel.origin == "option":
            limits += "渠道仅备选。"
        elif channel.availability != "available":
            limits += "渠道筹备中。" if channel.availability == "planned" else "渠道可用性待核。"
        if task.withdrawn:
            limits += f"已撤下{'、'.join(task.withdrawn)}。"
        if task.missing:
            limits += f"尚缺{'、'.join(task.missing)}。"
    else:
        limits = channel_gap
    review = ScriptReview(message_focus=strategy.message_focus, campaign_brief=campaign.brief,
                          campaign_binding=delivery.binding, selection=delivery.selection, lead=delivery.claim,
                          mode=mode, claims=claims, fact_count=len(claims), limits=limits)
    gaps.append("厂家资料仅供核对，实际使用效果和发布许可仍需审核。素材或依据变化后停用旧稿。")
    return ContentScript(method_version="1.1", version=campaign.version, scope=campaign.scope, product=campaign.product,
                         source_methods={"CS-01": strategy.method_version, "CS-02": campaign.method_version},
                         focus_need=campaign.focus_need, brief=brief, selection=selection, state=state,
                         audiences=audiences, scenes=scenes, channels=campaign.channels,
                         message=campaign.message, sources=campaign.sources, sections=sections,
                         preview_sections=preview, closing_options=options, review=review, gaps=tuple(gaps))
