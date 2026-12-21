"""CS-03 editorial choices. The one product statement stays a verbatim, attributed quote."""

import re
from typing import Literal

from .campaign import EQUIPMENT, REQUIRED, CampaignMessage, Channel, ChannelPlan, Goal
from .catalog import Material, Record, Text, require
from .message_strategy import INSTALL

Mode = Literal["preview", "documents", "physical"]
SCRIPT_RESOURCES = frozenset({"素材许可", "资料核对表", "同款安装图", "咨询入口"}).union(
    EQUIPMENT.values(), *REQUIRED.values())
QUALIFIER = re.compile(r"约|最低|最高|至少|至多|低至|高达|不超过|仅限|需在|仅在|测试条件|实验室|开启后|±")
UNSAFE = re.compile(r"保证|一定能|百分之百|绝对|绝不|完全杜绝|永不|永久|无需留缝|所有厨房|完美适配|"
                    r"行业第一|全网第一|最强|最佳|100\s*[%％]|[。！？\n].+")
EFFECT = re.compile(r"达标|实测|除菌率|净味率|除病毒率|\d+\s*(?:分钟|小时|天|秒|[%％])")
# A direct point can quote several columns. An endorsement in that point
# does not answer the shopping question. Area is not evidence of body width.
SUBJECTS = (
    (r"机身宽|宽度", r"宽|宽距"),
    (r"机身厚|厚度|机身深|深度", r"厚|深|薄机身"),
    (r"冷冻.*(?:容量|容积)", r"冷冻"),
    (r"串味", r"隔离|独立|双系统|双循环|串味"),
    (r"净化|净味|除菌", r"净化|净味|除菌|双净"),
    (r"能耗|耗电|用电|节能", r"能效|能耗|耗电|节能|用电|省电"),
    (r"容量|容积", r"容量|容积|\d\s*(?:L|升)"),
)


class ScriptClaim(Record):
    section: Literal[3] = 3
    sentence: Literal[1] = 1
    kind: Literal["manufacturer"] = "manufacturer"
    scene: Text
    evidence_id: Text
    field: Literal["label", "value", "tag"]
    excerpt: Text
    qualifiers: tuple[Text, ...]
    prerequisites: tuple[Text, ...]


def _intact(raw, excerpt):
    # A substring is not enough if it cuts a number or leaves a condition outside the quote.
    if not isinstance(raw, str) or excerpt not in raw:
        return False
    before, _, after = raw.partition(excerpt)
    left = re.split(r"[。！？；\n]", before)[-1]
    right = re.split(r"[。！？；\n]", after)[0]
    # Neighbouring measurements can have their own qualifiers (e.g. a
    # separate floor area). A test or installation condition applies across commas.
    return not (QUALIFIER.search(re.split(r"[,，]", left)[-1]) or QUALIFIER.search(re.split(r"[,，]", right)[0])
                or re.search(r"仅限|仅在|需在|测试条件|实验室|开启后|条件下|前提下", left + right)
                or re.search(r"[\d.≤≥<>]$", left) or re.match(r"^(?:[\d%％]|[cmk]m\b|毫米|厘米|升|以内|以上)", right, re.I)
                or re.search(r"(?:不|未|无|非|不支持|缺少|无法)$", left))


def bind_script_claims(message: CampaignMessage, sources: dict[str, Material], scene: str) -> ScriptClaim | None:
    """Use one complete, scoped excerpt. Never remove qualifiers to fit a caption."""
    route = message.route
    topic = next((value for key, value in SUBJECTS if re.search(key, route.concern)), None)
    if topic and "嵌入" in route.concern and "贴墙" in route.standard:
        topic += "|贴墙放置"
    if not topic and INSTALL.search(route.concern):
        topic = r"宽|深|厚|薄机身|尺寸|预留|开门|门体|占地|安装|嵌|留缝|贴墙"
    candidates = []
    for quote in message.point.quotes:
        source = sources.get(quote.evidence_id)
        value = quote.excerpt
        if (not source or source.evidence_id != quote.evidence_id or source.kind not in ("selling_point", "positioning")
                or len(value) > 120 or UNSAFE.search(value) or EFFECT.search(value)
                or re.search("权威认证|荣获|获奖|行业领先|无需留缝|不留缝|无缝", value)
                or topic and not re.search(topic, value, re.I)):
            continue
        field = next((key for key in ("label", "value", "tag") if _intact(getattr(source, key), value)), None)
        if not field:
            continue
        claim = ScriptClaim(scene=scene, evidence_id=source.evidence_id, field=field, excerpt=value,
                            qualifiers=tuple(QUALIFIER.findall(value)), prerequisites=route.prerequisites)
        # Prefer a named dimension to an ambiguous number on an installation route.
        dimension = bool(INSTALL.search(route.concern) and re.search("宽|深|厚|尺寸|占地", value))
        candidates.append((not dimension, len(value), claim))
    return min(candidates, key=lambda row: row[:-1])[-1] if candidates else None


def check_shot_resources(channel: ChannelPlan) -> Mode:
    task = channel.task
    if (channel.origin != "brief" or channel.availability != "available" or not task or task.missing
            or task.status not in ("prepare", "trial") or "素材许可" not in channel.resources):
        return "preview"
    # A free-text resource or withdrawal can narrow an earlier grant. Only
    # structured, understood names can qualify a script for production.
    require(SCRIPT_RESOURCES.issuperset(channel.resources) and SCRIPT_RESOURCES.issuperset(task.withdrawn),
            "请先核对本渠道的素材使用范围，单列已许可的资料与撤回项")
    return "physical" if task.demonstration else "documents"


def _story(route, scene):
    subject = route.concern + route.standard
    if INSTALL.search(route.concern):
        return ("厨房只剩这个位置，冰箱放进去，门还能打开吗？",
                "先量预留位的宽和深，再核机身尺寸与开门空间。",
                "预留位和机身分两栏，留缝与开门要求另查同款安装图。不给开孔值，不拍装入效果。",
                "机身尺寸不能直接当作开孔尺寸。", "量好预留位，对照同款安装图逐项核对。")
    if "串味" in subject or "串味" in route.question and re.search("独立|隔离|循环", subject):
        return ("昨天的剩菜和今天的水果，放进冰箱怎么分开？",
                "把熟食和水果分栏写下，再查这款的分区和隔离说明。",
                "用食材图标标出存放位置，只核资料，不做闻味对比。",
                "隔离方式和实际效果要分开核实。", "拿常放的两种食材，对照说明核对分区。")
    if re.search("净味|净化|除菌", subject):
        return ("一打开冰箱就担心有味道，选购时先看哪儿？",
                "先看净化说明，再查适用空间和使用条件。",
                "用说明页标清适用范围，不拍闻味或除菌实验。",
                "技术名称不能代替净味效果测试。", "用同样的测试条件核对厂家说明。")
    if re.search("能效|耗电|用电|节能", subject):
        return ("电费单上的数，能直接拿来比两台冰箱吗？",
                "先找能效标识，再看标注的测试条件和计量单位。",
                "把测试条件和单位排在同一行，不推算家庭电费。",
                "家庭用电还要看使用条件。", "用同一测试条件下的标注值比较。")
    if re.search("冷冻.*(?:容量|容积)", subject):
        return ("每周买的肉和速冻食品，冷冻区够放吗？",
                "先找冷冻区的容积，再看常买的包装尺寸。",
                "单列冷冻区的资料，不能用整机容量替代。",
                "标称容积不能换算成固定的存放件数。", "对照冷冻区规格核对常买的包装。")
    if re.search("分区|容量|收纳|整理|储存|冷冻", subject):
        return ("一周的菜买回来，哪几样最占地方？",
                "把常买的食材列下来，按冷藏、冷冻分开对照。",
                "用两栏清单核对存放需求，不用摆拍代替容量测量。",
                "实际能放多少，还要看包装和摆放方式。", "带着采购清单，逐项对照储存要求。")
    return (f"说到{scene}，你最想先弄清什么？", f"先看{route.concern}，把常用条件写下来。",
            f"将用户条件与「{route.standard}」分栏核对，未核项留空。",
            "实际表现还要看使用条件。", "把自己的使用条件和说明书逐项对照。")


def closing(goal: Goal, comparison: str, resources: tuple[str, ...]) -> str:
    if goal == "comparison":
        return comparison
    if goal == "recall":
        if "安装图" in comparison:
            return "记住，先量位置，再看安装图。"
        if "食材" in comparison:
            return "记住，先分清要放的食材，再核对分区。"
        return "记住这个顺序，先看自己的需求，再查完整型号的说明。"
    if "咨询入口" in resources:
        return "带上使用条件和完整型号，向导购咨询是否适用。"
    return "把使用条件和完整型号写在一起，列出最想问的一件事。"


def compose(message: CampaignMessage, channel: Channel, model: str, audience: str, scene: str,
            claim: ScriptClaim, mode: Mode):
    """Return spoken or written lines separately from the production instructions."""
    hook, action, guide, caution, comparison = _story(message.route, scene)
    if re.search("老人|长辈|老年", audience):
        hook = "家里有长辈常用冰箱吗？" + hook
        guide += "把条件放大，逐条读给长辈听。"
    elif re.search("租房|租客|搬家", audience + scene):
        hook = "租房换了厨房怎么办？" + hook
        guide += "分开记录现在和搬家后的使用条件。"
    elif re.search("备餐|聚餐|囤货|囤菜", scene) and len(scene) <= 10:
        hook = f"{scene}时，" + hook
    elif re.search("独居|单身", audience):
        hook = "一个人住，" + hook
    elif re.search("有娃|有孩子|母婴|宝妈|宝爸", audience):
        hook = "给孩子备餐前，" + hook
        guide += "不作婴幼儿食品储存安全承诺。"
    if "贴墙" in claim.excerpt:
        caution = "这说的是放置方式，机身宽度和安装留缝要另查安装图。"
    topic = message.route.concern
    context = f"面向{audience}，场景为{scene}。"
    identity = f"核对{model}的铭牌，镜头只拍型号。" if mode == "physical" else f"用{model}的文字清单示意，不用实机画面。"
    evidence = f"厂家资料写的是「{claim.excerpt}」。{caution}"
    premise = "、".join(claim.prerequisites) or "其他适用条件待核"
    credit = f"保留原文和条件「{premise}」。不当作实测结果。"
    if channel == "short_video":
        lines = ((hook, context + "第一镜用场景示意图提出问题。"),
                 (action, identity + guide),
                 (evidence, "字幕与原文同时出现。" + credit))
        end = "停在一张行动提示卡上，只留这一个动作。"
    elif channel == "livestream":
        lines = (("直播间的朋友，" + hook, context + "收集一条具体的使用条件。"),
                 ("跟我一起核对，" + action, identity + guide + "场控复述待核项。"),
                 (evidence, "场控置顶出处和适用条件。" + credit))
        end = "主播只说这一步，场控不追加购买指令。"
    elif channel == "product_page":
        lines = ((f"{topic}怎么选｜{hook}", context + f"首屏标出完整型号{model}。"),
                 ("对照清单｜" + action, "左栏写用户需求，右栏标厂家说明。" + guide),
                 (evidence, "在说明卡旁标注出处。" + credit))
        end = "在规格区下方保留这一条提示，不虚设跳转。"
    else:
        label = f"先请顾客核对展机铭牌{model}。" if mode == "physical" else f"只核对资料上的完整型号{model}。"
        lines = (("我先问您一句，" + hook, context + "等顾客确认场景再往下讲。"),
                 ("我们把您的条件记在表上。" + action, label + "左栏记录顾客条件，右栏对照资料。" + guide),
                 (evidence, "在核对表上圈出出处。" + credit))
        end = "把仍待确认的项目写在带走清单上。"
    return lines, comparison, end
