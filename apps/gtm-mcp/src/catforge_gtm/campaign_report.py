"""Brand-manager presentation for CS-02."""

from typing import Literal

from .brief import Writer, answer
from .campaign import CHANNELS, GOALS, CampaignPlan
from .catalog import ProductScope, Record, Text


class CampaignData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    status: Literal["draft", "partial", "unavailable"]
    campaign: CampaignPlan


def describe_campaign(plan, query):
    if plan.delivery:
        return _describe_delivery(plan, query)
    w = Writer()
    goal = plan.brief.goal
    summary = "现有资料可用于研究传播方向。请核对核心信息、目标和渠道后确定投放计划。"
    if plan.state == "draft":
        summary = f"建议围绕「{plan.message.angle}」组织传播，目标为{GOALS[goal][0]}。"
    if goal:
        label, action, _ = GOALS[goal]
        w.add("传播目标", f"{label}。希望受众{action}。", "/campaign/brief/goal", "传入的传播目标", "conditional")
    elif plan.goal_options:
        w.add("可选目标", "、".join(GOALS[item][0] for item in plan.goal_options), "/campaign/goal_options",
              "待选择的目标", "coverage")
    if plan.message:
        msg = plan.message
        people = tuple(msg.route.local_audiences.values()) or tuple(a.name for a in msg.route.audiences)
        scenes = tuple(scene.name for scene in msg.route.scenes)
        detail = f"向{'、'.join(people)}讲清「{msg.angle}」，适用场景为{'、'.join(scenes)}。"
        conditions = f"比较前提为{'、'.join(msg.route.prerequisites)}。" if msg.route.prerequisites else "发布前核对适用条件。"
        excerpts = "、".join(q.excerpt for q in msg.point.quotes)
        w.add("客群、场景和核心信息", detail + conditions + f"厂家原文包括「{excerpts}」。",
              "/campaign/message", "CS-01 同题证据", "conditional")
    resource = {"available": "已声明可用", "planned": "计划准备", "unknown": "待核"}
    for i, item in enumerate(plan.channels):
        label = CHANNELS[item.channel][0]
        if item.origin == "option":
            label += "（备选）"
        declared = "、".join(item.resources) or "待列明清单"
        w.add(label, f"{item.role}。物料建议为{item.asset}。资源{resource[item.availability]}，{declared}。",
              f"/campaign/channels/{i}", "渠道方案", "conditional")
    if plan.pace:
        w.add("投放顺序", "\n".join(plan.pace), "/campaign/pace", "相对阶段安排", "conditional")
    if plan.measurement:
        w.add("观察指标", plan.measurement, "/campaign/measurement", "观察口径", "conditional")
    w.gaps.extend(plan.gaps)
    questions = ()
    focus = "确认目标、实际渠道资源及可使用的产品演示素材。"
    if w.findings:
        ref = w.cite(summary, "/summary", "计划依据")
        questions = (
            answer("这次传播先讲什么？", summary[:1200], ref),
            answer("启动前要核对什么？", focus, ref),
            answer("怎么观察传播结果？", plan.measurement or "先确认传播目标，再定义同口径基线和观察指标。", ref),
        )
    data = CampaignData(version=plan.version, scope=plan.scope, summary=summary, status=plan.state, campaign=plan)
    context = "核心信息来自本款卖点方案。渠道资源取自传入条件，投放顺序供品牌经理审核。"
    meta = w.finish(data, f"{plan.product.model} · 宣传方案", context, focus, questions,
                    query.model_copy(update={"sku": plan.product.sku, "category_code": plan.scope.category_code}))
    return {**data.model_dump(), **meta}


def _describe_delivery(plan, query):
    w = Writer()
    d = plan.delivery
    core = w.add("核心信息与边界", d.core, "/campaign/message" if plan.message else "/campaign/delivery/selection",
                 "同题首位卖点与原文" if plan.message else "同题资料缺口",
                 "conditional" if plan.message else "coverage")
    goal = w.add("传播目标" if plan.brief.goal else "目标待选", d.objective,
                 "/campaign/brief/goal" if plan.brief.goal else "/campaign/goal_options",
                 "传播任务", "conditional" if plan.brief.goal else "coverage")
    prepare = w.add("先做什么", d.preparation, "/campaign/delivery/preparation", "共用核查资料", "conditional")
    channels = []
    for i, item in enumerate(plan.channels):
        label = CHANNELS[item.channel][0] + ("（备选）" if item.origin == "option" else "")
        channels.append(w.add(label, item.task.instruction, f"/campaign/channels/{i}", "渠道条件及物料",
                              "conditional" if item.task.status in ("trial", "prepare") else "coverage"))
    release = w.add("投放条件和顺序", d.release, "/campaign/delivery/release", "明确投放条件", "conditional")
    metric = None
    if plan.measurement:
        metric = w.add("观察指标", plan.measurement, "/campaign/measurement", "目标与分母", "conditional")
    stop = w.add("停止条件", d.stop, "/campaign/delivery/stop", "核验边界", "conditional")
    w.gaps.extend(plan.gaps)
    questions = (
        answer("这次向谁讲什么？", d.core[:1200], core),
        answer("哪些物料可以先准备？", (d.preparation + "".join(c.task.instruction for c in plan.channels)
                                  + d.release)[:1200], prepare, *channels, release),
        answer("如何观察，什么情况下先停？", (plan.measurement or d.objective) + d.stop, metric or goal, stop),
    )
    data = CampaignData(version=plan.version, scope=plan.scope, summary=d.summary, status=plan.state, campaign=plan)
    context = "核对本款同题依据。资源按本次声明处理，投放与效果仍需业务确认。"
    focus = "核对目标、渠道和许可，资源变化后重做物料清单。"
    meta = w.finish(data, f"{plan.product.model} · 宣传方案", context, focus, questions,
                    query.model_copy(update={"sku": plan.product.sku, "category_code": plan.scope.category_code}))
    return {**data.model_dump(), **meta}
