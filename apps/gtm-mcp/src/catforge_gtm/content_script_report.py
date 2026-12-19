"""Business wording for reviewable CS-03 scripts."""

from typing import Literal

from .brief import Writer, answer
from .campaign import CHANNELS
from .catalog import ProductScope, Record, Text
from .content_script import ContentScript


class ContentScriptData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    status: Literal["draft", "partial", "unavailable"]
    content_script: ContentScript


def describe_content_script(script, query):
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
