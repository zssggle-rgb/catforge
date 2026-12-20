"""Business wording for reviewable CS-03 scripts."""

import json
from typing import Literal

from pydantic import Field

from .brief import Writer, answer
from .campaign import CHANNELS, GOALS
from .catalog import ProductScope, Record, Text
from .content_script import ContentScript


class ContentScriptData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    status: Literal["draft", "partial", "unavailable"]
    content_script: ContentScript
    number_literals: dict[Text, Text] = Field(default_factory=dict)


def describe_content_script(script, query):
    if script.method_version == "1.1":
        return _review_report(script, query)
    w = Writer()
    summary = "请先核对本款有直接依据的人群、场景和渠道，再定脚本。"
    if script.sections:
        label = CHANNELS[script.selection.channel][0]
        summary = f"围绕「{script.message.angle}」的{label}内容已生成，供审核。"
    for field, label in (("audiences", "同题客群"), ("scenes", "同题场景")):
        options = getattr(script, field)
        if options:
            detail = "、".join(f"{option.label}（{option.code}）" for option in options)
            w.add(label, detail, f"/content_script/{field}", "同题可选项", "conditional")
    if script.channels:
        detail = "、".join(CHANNELS[item.channel][0] for item in script.channels)
        w.add("宣传方案渠道", detail, "/content_script/channels", "CS-02 渠道用法", "conditional")
    for i, section in enumerate(script.sections):
        w.add(section.label, section.wording + "\n制作说明　" + section.editorial,
              f"/content_script/sections/{i}", "CS-03 脚本草案", "conditional")
    w.gaps.extend(script.gaps)
    focus = "按同题受众、场景及渠道核对脚本、素材和原文条件。"
    questions = ()
    if w.findings:
        ref = w.cite(summary, "/summary", "脚本状态")
        questions = (
            answer("可以用在哪个渠道？", summary[:1200], ref),
            answer("拍摄或制作前要核对什么？", focus, ref),
            answer("产品主张如何回查？", "在证据段回查厂家原文及使用前提，发布前核实可采用的素材。", ref),
        )
    data = ContentScriptData(version=script.version, scope=script.scope, summary=summary,
                             status=script.state, content_script=script)
    context = "脚本是同款同题的审核草稿，制作说明中的场景和镜头供选择。"
    meta = w.finish(data, f"{script.product.model} · 内容脚本", context, focus, questions,
                    query.model_copy(update={"sku": script.product.sku, "category_code": script.scope.category_code}))
    return {**data.model_dump(), **meta}


def _numbers(script):
    # Bind the original numeric source spelling across Python and JSON.parse.
    facts = [*script.product.facts, *script.sources.values()]
    if script.message:
        facts.extend(item.material for item in script.message.point.specifications)
    return {row.evidence_id: json.dumps(row.value) for row in facts if type(row.value) in (int, float)}


def _review_report(script, query):
    w = Writer()
    review = script.review
    chosen = script.selection
    selected = next((item for item in script.channels if item.channel == chosen.channel), None)
    requested = chosen.channel or script.brief.channel
    channel = CHANNELS[requested][0] if requested else "渠道待核"
    goal = review.campaign_brief.goal
    objective = GOALS[goal][0] if goal else "目标待选"
    stage = {"physical": "同款核对审核稿", "documents": "资料审核稿", "preview": "仅供预览"}[review.mode]
    lines = script.sections or script.preview_sections
    if not lines:
        stage = "暂不出稿"
    summary = f"{channel} · {stage} · {objective}。"
    if not lines:
        summary += script.gaps[0]
    elif review.mode == "preview":
        summary += "先看文字，不拍摄或发布。"
    elif review.mode == "documents":
        summary += "仅按获准资料核对，不用实机。"
    else:
        summary += "只核对铭牌与步骤，不演示效果。"
    route = script.message.route if script.message else None
    if route:
        def selected_text(items, code):
            return "、".join(f"{item.label}（{item.code}）" for item in items if not code or item.code == code) or "待补"
        audience = selected_text(script.audiences, chosen.audience)
        scene = selected_text(script.scenes, chosen.scene)
        task = f"{route.need_number} {route.concern}。客群为{audience}。场景为{scene}。"
        task_ref = w.add("选购任务", task, "/content_script/message/route", "同题选择标准", "conditional")
    else:
        task = script.gaps[0]
        task_ref = w.add("先补什么", task, "/content_script/gaps/0", "同题证据缺口", "coverage")
    if not selected and script.channels:
        choices = "、".join(CHANNELS[c.channel][0] for c in script.channels)
        w.add("本次计划列出的渠道", choices, "/content_script/channels", "CS-02 渠道", "coverage")
    source = "sections" if script.sections else "preview_sections"
    proof, proof_ref = "没有可沿用的产品句，请补齐同款、同题原文和使用条件。", task_ref
    for i, line in enumerate(lines):
        detail = line.wording + "\n制作说明　" + line.editorial
        if line.references:
            claim, = review.claims
            proof = f"厂家原文「{claim.excerpt}」取自{claim.evidence_id} 的 {claim.field} 栏。"
            proof += " ".join(review.lead.limits)
            detail += f"\n出处　{claim.evidence_id} · {claim.field}"
        ref = w.add(line.label, detail, f"/content_script/{source}/{i}", "CS-03 审核文案", "conditional")
        if line.references:
            proof_ref = ref
    if script.closing_options:
        alternatives = "\n".join(f"{GOALS[key][0]}　{line}" for key, line in script.closing_options.items())
        w.add("收尾三选一", alternatives, "/content_script/closing_options", "未选目标", "conditional")
    if lines:
        limits = " ".join(review.lead.limits)
        w.add("适用条件和限制", limits, "/content_script/review/lead/limits", "CS-01 同题限定", "conditional")
    restrictions = review.limits
    if selected:
        resources = "、".join(selected.resources)
        current = f"已声明的资源有{resources}。" if resources else "暂无确认可用的素材。"
        restrictions = f"{channel}。{current}{restrictions}"
    asset_ref = w.add("制作边界", restrictions, "/content_script/review", "CS-02 物料与许可", "conditional")
    w.gaps.extend(script.gaps)

    def short(value, fallback):
        return value if len(value) <= 1200 else fallback

    questions = (
        answer("这份内容面向谁，解决什么问题？", short(task, "请按本卡选购任务逐项核对客群和场景。"), task_ref),
        answer("哪句有产品依据？", short(proof, "请按本卡证据段的完整原文和限制核对，不能省略前提。"), proof_ref),
        answer("现在能拍什么，哪些要停？", short(restrictions, "请核对本卡列出的制作条件，未核准前不拍摄。"), asset_ref),
    )
    data = ContentScriptData(version=script.version, scope=script.scope, summary=summary,
                             status=script.state, content_script=script, number_literals=_numbers(script))
    request = query.model_copy(update={"sku": script.product.sku, "category_code": script.scope.category_code})
    meta = w.finish(data, f"{script.product.model} · 内容脚本", "口播或文案与制作说明分列，画面只作示意。",
                    "复核同款引文和使用前提，变更客群、目标或素材时重做脚本。", questions, request)
    return {**data.model_dump(), **meta}
