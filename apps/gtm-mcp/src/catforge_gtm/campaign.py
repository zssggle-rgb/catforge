"""CS-02. Prepare a campaign proposal from an accepted same-SKU CS-01 plan."""

import re
from typing import Literal

from pydantic import Field, field_validator, model_serializer, model_validator

from .catalog import Digest, Material, Product, ProductScope, Record, Text, canonical_hash, known, require
from .definition import SellingPoint
from .message_strategy import INSTALL, ClaimReview, MessageFocus, MessageRoute, MessageStrategy, selected_claim

Goal = Literal["recall", "comparison", "qualified_inquiry"]
Channel = Literal["short_video", "livestream", "product_page", "store"]
Availability = Literal["available", "planned", "unknown", "unavailable"]
Approval = Literal["budget", "calendar", "review", "measurement"]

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

APPROVALS = {"review": "产品审核", "budget": "预算", "calendar": "档期", "measurement": "观察窗、基线及停止阈值"}
OWNERS = {"short_video": "内容团队", "product_page": "电商运营", "livestream": "直播运营", "store": "门店导购"}
REQUIRED = {"short_video": (), "product_page": ("页面位",), "livestream": ("直播间", "主播"), "store": ()}
EQUIPMENT = {"store": "同款展机", "short_video": "同款样机", "livestream": "同款样机"}
STOP = ("出现误导、原文失效、素材撤权或资源撤回时，立即停用受影响物料并重查。"
        "未预先确认观察窗、有效样本量及达标和停止阈值，不作增投决定。")


class CampaignChannel(Record):
    channel: Channel
    availability: Availability = "unknown"
    resources: tuple[Text, ...] = Field(default=(), max_length=8)
    withdrawn: tuple[Text, ...] = Field(default=(), max_length=8)

    @field_validator("withdrawn")
    @classmethod
    def withdrawn_resources(cls, values):
        aliases = {"展机": "同款展机", "样机": "同款样机", "安装图": "同款安装图", "核对表": "资料核对表",
                   "授权": "素材许可", "素材授权": "素材许可", "拍摄授权": "素材许可"}
        return tuple(aliases.get(value, value) for value in values)

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        row = handler(self)
        if not self.withdrawn:
            row.pop("withdrawn", None)
        return row


class CampaignBrief(Record):
    goal: Goal | None = None
    channels: tuple[CampaignChannel, ...] = Field(default=(), max_length=4)
    confirmed: tuple[Approval, ...] = Field(default=(), max_length=4)

    @model_validator(mode="after")
    def unique_channels(self):
        require(len({item.channel for item in self.channels}) == len(self.channels), "宣传渠道重复")
        require(len(set(self.confirmed)) == len(self.confirmed), "重复确认投放条件")
        return self

    @property
    def requires_review(self):
        return bool(self.confirmed or any(c.withdrawn or c.availability == "unavailable" for c in self.channels))

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        row = handler(self)
        if not self.confirmed:
            row.pop("confirmed", None)
        return row


class CampaignMessage(Record):
    angle: Text
    point: SellingPoint
    route: MessageRoute
    confidence: Literal["conditional", "limited"]


class AssetTask(Record):
    status: Literal["option", "blocked", "prepare", "trial"]
    owner: Text
    required: tuple[Text, ...]
    missing: tuple[Text, ...]
    withdrawn: tuple[Text, ...]
    claim_binding: Digest | None
    demonstration: bool
    restriction: Text
    acceptance: Text
    handoff: Text
    instruction: Text


class ChannelPlan(Record):
    channel: Channel
    phase: Literal["引入", "解释", "承接"]
    role: Text
    asset: Text
    availability: Availability
    resources: tuple[Text, ...]
    origin: Literal["brief", "option"]
    task: AssetTask | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        row = handler(self)
        if self.task is None:
            row.pop("task", None)
        return row


class CampaignDelivery(Record):
    message_focus: MessageFocus
    selection: Literal["selected", "choose", "missing"]
    claim: ClaimReview | None
    excluded: tuple[Channel, ...]
    summary: Text
    objective: Text
    core: Text
    preparation: Text
    release: Text
    stop: Text
    binding: Digest | None = None


class CampaignPlan(Record):
    question_id: Literal["CS-02"] = "CS-02"
    method_version: Literal["1.0", "1.1"] = "1.0"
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
    delivery: CampaignDelivery | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        row = handler(self)
        if self.delivery is None:
            row.pop("delivery", None)
        return row


def _channel(item, origin):
    _, role, asset, phase = CHANNELS[item.channel]
    return ChannelPlan(channel=item.channel, phase=phase, role=role, asset=asset,
                       availability=item.availability, resources=item.resources, origin=origin)


def build_campaign(strategy: MessageStrategy, brief: CampaignBrief) -> CampaignPlan:
    """The brief records business inputs. Proposed channels and materials remain review choices."""
    if strategy.message_focus is not None:
        return _review_campaign(strategy, brief)
    require(not brief.requires_review, "渠道排除、撤证和投放确认需先核对本次卖点条件")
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


def _material(channel, demo):
    if channel == "product_page":
        return "详情页条件对照图与核对清单"
    if channel == "store":
        return "展机铭牌与导购核对表" if demo else "导购资料核对表"
    if channel == "livestream":
        return "同款展示与答疑清单" if demo else "资料答疑清单"
    return "同款实拍与条件提示卡" if demo else "资料示意与条件提示卡"


def resolve_channel_readiness(item, origin, claim, goal, installation, pending):
    """Only declared, channel-local resources may support a physical demonstration."""
    key = item.channel
    current = set(item.resources) - set(item.withdrawn)
    # Keep legacy descriptions inert. Ambiguous denials need an explicit withdrawal.
    require(not any(re.search("撤|不允许|未授权|未确认|不可用|没有|取消|停用|待核|暂缺|失效|过期|作废|收回", r)
                    for r in item.resources), "可用资源与撤回项须分开填写")
    equipment = EQUIPMENT.get(key)
    physical = bool(equipment and equipment in current)
    required = ["素材许可", *REQUIRED[key]]
    if equipment:
        required.append(equipment if physical else "资料核对表")
    missing = tuple(r for r in required if r not in current)
    if origin == "option":
        status = "option"
    elif not claim or not goal or item.availability != "available" or missing:
        status = "blocked"
    else:
        status = "prepare" if pending else "trial"
    demo = physical and status in ("prepare", "trial")
    restriction = ("仅展示本款铭牌和核对步骤，不演示未经核实的效果。" if demo else
                   "只用资料核对，撤下实机画面和演示。")
    if installation:
        restriction += ("按同款安装图核对，不能保证适配。" if "同款安装图" in current else
                        "缺同款安装图，只列量尺清单，不给适配结论。")
    if not claim:
        restriction = "缺少同题主张，暂停制作或复用原物料。"
    asset = _material(key, demo)
    action = GOALS[goal][1] if goal else "待确认顾客行动"
    role = {"short_video": "引出选购难题", "product_page": "分栏解释依据和限制",
            "livestream": "逐项答疑并复述前提", "store": "请顾客带使用条件核对"}[key]
    acceptance = f"核准同款原文、前提和许可，收尾为{action}。未确认入口不安排跳转。"
    handoff = "交品牌经理核准后再交渠道负责人，保留原文和限制。"
    labels = {"option": "仅备选", "blocked": "待补证", "prepare": "可准备，暂不投放", "trial": "具备试投条件"}
    availability = {"available": "已声明可用", "planned": "筹备中", "unknown": "待核"}
    instruction = (f"{labels[status]}。{OWNERS[key]}负责{asset}，{role}。渠道{availability[item.availability]}。"
                   f"需核对{'、'.join(required)}。")
    if item.withdrawn:
        instruction += f"已排除{'、'.join(item.withdrawn)}。"
    if missing:
        instruction += f"尚缺{'、'.join(missing)}。"
    instruction += restriction + acceptance + handoff
    task = AssetTask(status=status, owner=OWNERS[key], required=tuple(required), missing=missing,
                     withdrawn=item.withdrawn, claim_binding=claim.binding if claim else None, demonstration=demo,
                     restriction=restriction, acceptance=acceptance, handoff=handoff, instruction=instruction)
    usable = tuple(resource for resource in item.resources if resource in current)
    return _channel(item, origin).model_copy(update={"role": role, "asset": asset, "task": task, "resources": usable})


def _channel_plans(brief, claim, installation, pending):
    if brief.channels:
        available = [c for c in brief.channels if c.availability != "unavailable"]
        origin = "brief"
    else:
        options = ALTERNATIVES.get(brief.goal, ("short_video", "product_page") if claim and installation else ())
        available = [CampaignChannel(channel=key) for key in options]
        origin = "option"
    plans = [resolve_channel_readiness(item, origin, claim, brief.goal, installation, pending) for item in available]
    priority = {"trial": 0, "prepare": 1, "blocked": 2, "option": 3}
    return tuple(sorted(plans, key=lambda c: (priority[c.task.status], ("引入", "解释", "承接").index(c.phase))))


def _binding(plan: CampaignPlan):
    # Use the transmitted ProductScope schema. Parameter numbers stay in their
    # source records, while the exact CS-01 binding and source IDs travel with the task.
    data = plan.model_dump(mode="json")
    data["delivery"].pop("binding")
    data["product"].pop("facts")
    if data["message"]:
        point = data["message"]["point"]
        point["specifications"] = [[s["material"]["evidence_id"], s["caution"]] for s in point["specifications"]]
    return canonical_hash(data)


def _review_campaign(strategy, brief):
    require(strategy.question_id == "CS-01" and strategy.method_version == "1.1" and strategy.selection,
            "需使用核对过的同题卖点方案")
    claim = selected_claim(strategy)
    message, sources, gaps = None, {}, []
    installation = False
    if claim:
        lead = strategy.messages[0]
        route = lead.routes[0]
        installation = bool(INSTALL.search(route.concern))
        message = CampaignMessage(angle=claim.suggestion, point=lead.point, route=route, confidence=lead.confidence)
        sources = {key: strategy.sources[key] for key in claim.source_ids}
        people = tuple(route.local_audiences.values()) or tuple(a.name for a in route.audiences)
        scenes = "、".join(s.name for s in route.scenes)
        core = (f"面向{'、'.join(people)}，场景为{scenes}。{route.need_number} 关注{route.concern}。"
                f"统一主张为「{message.angle}」厂家原文「{lead.point.quotes[0].excerpt}」。"
                + " ".join(claim.limits))
        preparation = ("产品同事先整理同款量尺对照图，分列机身、柜位和留缝。安装图缺项留空。" if installation else
                       "产品同事先整理本款原文、使用条件和待验证效果核对表。")
        preparation += "各渠道共用这一份核对资料。"
    else:
        core = "暂无可交接的同题首位卖点。" + strategy.gaps[0]
        if any("反证" in row.reason for row in strategy.messages):
            core += "本款产品依据中存在反证，撤下相关承诺。"
        preparation = "先补齐本款的目标人群、使用场景、选购标准与直接原文，暂停沿用旧素材。"
        gaps.append(core)
    goal = brief.goal
    if goal:
        objective = f"{GOALS[goal][0]}。希望顾客{GOALS[goal][1]}。"
    else:
        objective = "目标待选，可选记住卖点、完成条件比较或合格咨询。"
        if claim and installation:
            objective += "建议先确认是否以完成适配条件核对为目标。"
        gaps.append("未确认传播目标，不排投放顺序。")
    pending = tuple(label for key, label in APPROVALS.items() if key not in brief.confirmed)
    excluded = tuple(c.channel for c in brief.channels if c.availability == "unavailable")
    if excluded:
        gaps.append(f"本次排除{'、'.join(CHANNELS[k][0] for k in excluded)}，撤下相应物料。")
    channels = _channel_plans(brief, claim, installation, pending)
    if not brief.channels:
        gaps.append("渠道未确认，列出的渠道仅供选择。")
    if pending:
        gaps.append(f"仍需确认{'、'.join(pending)}。")
    trial = tuple(c for c in channels if c.task.status == "trial")
    if any(c.task.status == "blocked" for c in channels):
        gaps.append("缺件或未确认的渠道先补证，不能复用先前的制作许可。")
    pace = ()
    if trial:
        pace = ("复核同款主张及使用条件。", *(f"{c.phase}阶段由{c.task.owner}试用{c.asset}。" for c in trial),
                "按事前确认的观察窗核对指标和停止条件。")
    release = "".join(pace) or "当前不安排投放。"
    if gaps:
        release += "".join(gaps)
    measurement = None
    if goal:
        metric = GOALS[goal][2] if goal != "recall" else "正确复述核心利益和必要限定人数 / 有效触达后答题人数"
        label = {"recall": "正确复述率", "comparison": "比较完成率", "qualified_inquiry": "合格咨询率"}[goal]
        measurement = (f"{label}为{metric}。同批、同渠道、同窗按人去重，分子须属于分母。"
                       "缺归属、口径不同或分母为零时不评价。两期可比才报百分点变化，基线为零不算相对增幅。")
    state = "draft" if trial else "unavailable" if strategy.status == "unavailable" else "partial"
    ready = "、".join(CHANNELS[c.channel][0] for c in channels if c.task.status in ("prepare", "trial"))
    blocked = "、".join(CHANNELS[c.channel][0] for c in channels if c.task.status == "blocked")
    summary = (f"{preparation} {objective} {message.angle if message else core} "
               + (f"{ready}可准备物料。" if ready else "")
               + (f"{blocked}先补证。" if blocked else "")
               + ("仅对满足条件的渠道建议试投。" if trial else "暂不安排投放。"))
    stop = ("若顾客把机身宽度理解为开孔宽度，先停用并修正图文。" if installation else "") + STOP
    delivery = CampaignDelivery(message_focus=strategy.message_focus, selection=strategy.selection, claim=claim,
                                excluded=excluded, summary=summary, objective=objective, core=core,
                                preparation=preparation, release=release, stop=stop)
    plan = CampaignPlan(method_version="1.1", source_method_version=strategy.method_version, version=strategy.version,
                        scope=strategy.scope, product=strategy.product, focus_need=strategy.focus_need, brief=brief,
                        state=state, message=message, sources=sources, channels=channels,
                        goal_options=() if goal else tuple(GOALS), pace=pace, measurement=measurement,
                        gaps=tuple(gaps), delivery=delivery)
    return plan.model_copy(update={"delivery": delivery.model_copy(update={"binding": _binding(plan)})})


def review_asset(strategy: MessageStrategy, brief: CampaignBrief, channel: Channel, *, expected: str) -> ChannelPlan:
    """Rebuild with the current authorization, resources and claim before reusing an asset."""
    plan = build_campaign(strategy, brief)
    require(plan.delivery and plan.delivery.binding == expected and plan.message, "原宣传方案已变化或撤下，请重新核对")
    task = next((c for c in plan.channels if c.channel == channel), None)
    require(task and task.task.status in ("trial", "prepare"), "渠道或素材条件未满足，不能沿用物料")
    return task


class CampaignSample(Record):
    """An attributed, anonymous sample for a business-supplied measurement window."""
    source_id: str | None = None
    goal: Goal
    channel: Channel
    cohort: str | None = None
    window: str | None = None
    definition: str | None = None
    eligible: tuple[str | None, ...] | None = None
    completed: tuple[str | None, ...] | None = None


class CampaignRate(Record):
    sources: tuple[Text, ...]
    denominator: int | None = None
    numerator: int | None = None
    rate: float | None = None
    change_pp: float | None = None
    gap: str | None = None


def _sample_text(value: str | None) -> str | None:
    if known(value) is None:
        return None
    value = value.strip()
    return None if value.casefold() in {"—", "－", "未知", "暂无", "n/a", "null", "unknown"} else value


def measure_campaign(sample: CampaignSample, baseline: CampaignSample | None = None) -> CampaignRate:
    """Do not infer exposure, attribution or sales from planning inputs."""
    rows = (sample,) if baseline is None else (sample, baseline)
    sources = tuple(s for row in rows if (s := _sample_text(row.source_id)))
    keys = ("goal", "channel", "cohort", "window", "definition")
    scopes = [tuple(_sample_text(getattr(row, key)) for key in keys) for row in rows]
    if len(sources) != len(rows) or any(None in scope for scope in scopes):
        return CampaignRate(sources=sources, gap="来源、目标、渠道、客群、观察窗或有效样本定义缺失。")
    if len(set(sources)) != len(rows) or len(set(scopes)) != 1:
        return CampaignRate(sources=sources, gap="样本重复或目标、渠道、客群、观察窗及有效样本定义不一致。")
    if sample.eligible is None or sample.completed is None:
        return CampaignRate(sources=sources, gap="有效样本或完成记录缺失，不能按零人计算。")
    eligible, completed = set(map(_sample_text, sample.eligible)), set(map(_sample_text, sample.completed))
    if None in eligible or None in completed:
        return CampaignRate(sources=sources, gap="匿名成员标识缺失，无法核实分母或完成者归属。")
    counts = dict(denominator=len(eligible), numerator=len(completed), sources=sources)
    if not eligible or not completed <= eligible:
        return CampaignRate(**counts, gap="分母为零或完成者不在同批触达人群中。")
    rate = len(completed) / len(eligible)
    if baseline is None:
        return CampaignRate(**counts, rate=rate, gap="尚无可比基线。")
    control = measure_campaign(baseline)
    if control.rate is None:
        return CampaignRate(sources=sources, gap="基线缺少同口径有效分母或归属。")
    return CampaignRate(**counts, rate=rate, change_pp=(rate - control.rate) * 100,
                        gap="基线为零，不计算相对增幅。" if not control.rate else None)
