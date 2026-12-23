"""One read-only SKU profile tool, with a separate reusable PR-05 result."""

from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .benchmark import InstallationCondition, read_benchmark_profile
from .benchmark_report import BenchmarkData, describe_benchmark
from .brief import Options, Presentation, Writer, answer
from .campaign import CampaignBrief, CampaignChannel, build_campaign
from .campaign_report import CampaignData, describe_campaign
from .catalog import ProductScope, Record, Selector, Text, known, require
from .categories import CategoryInput, RoutingError
from .content_script import ScriptBrief, build_content_script
from .content_script_report import ContentScriptData, describe_content_script
from .definition import ProductDefinition, read_product_definitions
from .demand import read_consumer_demands
from .demand_report import DemandData, describe_demand
from .message_strategy import (ACTION_LABELS, MEASUREMENT, MessageFocus, MessageStrategy, build_message_strategy,
                               describe_message, review_message, selected_claim)
from .purchase_decision import read_purchase_decision
from .need_choice import ChoiceReport, NeedChoice
from .purchase_decision_report import PurchaseDecisionData, describe_purchase_decision
from .recommendations import Suggestions
from .release import Snapshot

SECTIONS = {"core": "核心价值", "support": "配套价值", "endorsement": "品牌背书"}


class ProfileRequest(CategoryInput, Options):
    sku: Text = Field(max_length=256, description="已授权的我品或竞品编码。按完整型号查询时设置 lookup=model")
    lookup: Literal["sku", "model"] = "sku"
    profile_type: Literal[
        "product_definition", "consumer_demand", "purchase_decision", "message_strategy", "campaign_plan",
        "product_benchmark", "content_script",
    ] = Field(
        default="product_definition",
        description="产品定义、消费者需求、购买决策、卖点调整、宣传方案、内容脚本或冰箱同档能力对照")
    version: Text | None = Field(default=None, description="指定上次返回的版本，避免混用不同批次")
    focus_need: Text | None = Field(default=None, max_length=64, description="传播方案可传本款 CI-04 选购问题编号")
    message_focus: MessageFocus | None = Field(default=None, description="卖点调整的同题场景、关注点及客群限定")
    need_choice: NeedChoice | None = Field(None, description="同一需求下核对现款、表达、改款和新品")
    competitor: Text | None = Field(None, max_length=256, description="联合核对可选的明确对标款")
    campaign_brief: CampaignBrief | None = Field(default=None, description="宣传方案的目标与渠道资源")
    script_brief: ScriptBrief | None = Field(default=None, description="内容脚本选定的渠道及本款同题客群、场景编号")
    channel: Text | None = Field(default=None, max_length=128, description="同档对照使用的 MR-03 已发布渠道")
    conditions: tuple[InstallationCondition, ...] = Field(
        default=(), max_length=3, description="同档对照选填的机身宽深及 90° 抽屉条件")

    @model_validator(mode="after")
    def validate_focus(self):
        require(not self.competitor or self.need_choice and self.competitor != self.sku, "请核对本款及对标款")
        if self.need_choice:
            require(self.profile_type == "message_strategy" and self.message_focus
                    and (self.focus_need or self.message_focus.topics or self.message_focus.audience
                         or self.conditions or self.need_choice.opening or self.need_choice.need),
                    "请指定本款选购问题、消费需求或安装条件")
            require(not self.need_choice.market or self.channel, "全线对照须指定成交渠道")
        require(self.focus_need is None or self.profile_type in ("message_strategy", "campaign_plan", "content_script"),
                "仅传播方案支持选购问题筛选")
        require(self.message_focus is None or self.profile_type in ("message_strategy", "campaign_plan", "content_script"),
                "仅卖点调整、宣传方案和内容脚本支持同题场景限定")
        require(self.campaign_brief is None or self.profile_type in ("campaign_plan", "content_script"),
                "仅宣传方案与内容脚本支持目标与渠道资源")
        require(not self.campaign_brief or not self.campaign_brief.requires_review or self.message_focus is not None,
                "请传入本次宣传方案的卖点条件，核对撤回和投放确认")
        require(self.script_brief is None or self.profile_type == "content_script", "仅内容脚本支持具体客群及场景筛选")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        for field in ("focus_need", "message_focus", "campaign_brief", "script_brief", "need_choice", "competitor"):
            if data.get(field) is None:
                data.pop(field, None)
        # Benchmark-only fields must not change previously issued profile signatures.
        if self.profile_type != "product_benchmark" and not self.need_choice:
            data.pop("channel", None)
            data.pop("conditions", None)
        return data

    @model_validator(mode="after")
    def benchmark_selection(self):
        if self.profile_type == "product_benchmark" or self.need_choice:
            require(self.channel is not None or self.need_choice, "同档对照需指定 MR-03 已发布渠道")
            require(len({c.metric for c in self.conditions}) == len(self.conditions), "同一安装条件重复")
        else:
            require(self.channel is None and not self.conditions, "渠道和安装条件仅用于同档对照")
        return self


class ProfileData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    status: Literal["ok", "partial", "unavailable"]
    definition: ProductDefinition


class _CompleteReport(Presentation):
    def text(self):
        # This is a complete profile. Do not truncate to six findings as in a weekly brief.
        parts = [self.report.title, self.summary, self.report.context]
        if self.reply:
            parts.insert(0, self.reply.answer)
        parts.extend(f"• {item.label}\n{item.detail}" for item in self.report.findings)
        if self.gaps:
            parts.append("资料核对\n" + "\n".join(self.gaps))
        if self.follow_ups:
            parts.append("你可能还想问\n" + "\n".join(f"{i}. {q.question}" for i, q in enumerate(self.follow_ups, 1)))
        return "\n\n".join(parts)


class ProfileReport(ProfileData, _CompleteReport):
    pass


class DemandReport(DemandData, _CompleteReport):
    pass


class BenchmarkReport(BenchmarkData, _CompleteReport):
    pass


class PurchaseDecisionReport(PurchaseDecisionData, _CompleteReport):
    pass


class CampaignReport(CampaignData, _CompleteReport):
    pass


class ContentScriptReport(ContentScriptData, _CompleteReport):
    pass


class MessageData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    status: Literal["draft", "partial", "unavailable"]
    strategy: MessageStrategy


class MessageReport(MessageData, _CompleteReport):
    pass


def _review_questions(strategy, writer, summary, ref):
    first = writer.findings[0].evidence_refs[0]
    other = next((i for i, m in enumerate(strategy.messages) if i and m.action == "support"), None)
    if other is None and len(strategy.messages) > 1:
        other = 1
    if strategy.selection == "selected" and other is not None:
        alternative = strategy.messages[other]
        second = answer("为什么不先讲另一项？", f"「{alternative.point.name}」{alternative.reason}",
                        first, writer.findings[other].evidence_refs[0])
    elif strategy.selection == "selected":
        second = answer("发布前要核对什么？", strategy.reviews[0].limits[-1], first)
    else:
        second = answer("还缺什么才能决定？", strategy.gaps[0][:1200],
                        writer.cite(strategy.gaps[0], "/strategy/gaps/0", "选购条件核对"))
    measure = writer.cite(MEASUREMENT, f"/strategy/gaps/{strategy.gaps.index(MEASUREMENT)}", "验证方法")
    return (answer("这款的首位卖点怎么选？", summary[:1200], ref, first),
            second, answer("怎么验证卖点调整？", MEASUREMENT, measure))


def _describe_strategy(strategy, query):
    w = Writer()
    summary = "当前缺少同时有客群、场景和产品利益依据的首位卖点。"
    focused = strategy.message_focus is not None
    if focused:
        selected_claim(strategy)
    if strategy.status == "draft":
        lead = strategy.messages[0]
        route = lead.routes[0]
        summary = (f"建议先讲{route.concern}。{strategy.reviews[0].suggestion} {lead.reason}" if focused else
                   f"首位候选围绕「{lead.proposed_angle}」展开，供品牌经理审核。")
    elif strategy.selection == "choose":
        summary = "暂不合并不同场景的卖点。" + strategy.gaps[0]
    elif focused and not any(m.routes for m in strategy.messages):
        summary = "在所选条件下暂不推荐首位卖点。" + strategy.gaps[0]
    elif focused:
        summary = "暂不推荐首位卖点，先补齐同题客群、场景、产品利益和适用条件。"
    for i, msg in enumerate(strategy.messages):
        label = f"{ACTION_LABELS[msg.action]} · {msg.point.name}"
        detail = review_message(msg) if focused else describe_message(msg)
        w.add(label, detail, f"/strategy/messages/{i}", "同题直接产品依据及传播建议",
              "conditional" if msg.confidence == "conditional" else "coverage")
    for ref in strategy.unmapped_originals:
        material = strategy.sources[ref]
        key = ref.replace("~", "~0").replace("/", "~1")
        w.add("待核厂家原文", str(material.value or material.label), f"/strategy/sources/{key}",
              "厂家资料", "coverage")
    w.gaps.extend(strategy.gaps)
    questions = ()
    focus = "核对同题依据、在投材料和实际渠道。"
    if w.findings:
        ref = w.cite(summary, "/summary", "首位建议")
        questions = _review_questions(strategy, w, summary, ref) if focused else (
            answer("这款的首位卖点怎么选？", summary[:1200], ref),
            answer("发布前要核对哪些资料？", "核对厂家原文、适用条件、配置差异及在投材料。", ref),
            answer("怎么验证卖点调整？", "可在同渠道、同类受众条件下比较卖点理解率与合格咨询率。", ref),
        )
    data = MessageData(version=strategy.version, scope=strategy.scope, summary=summary,
                       status=strategy.status, strategy=strategy)
    title = f"{strategy.product.model} · 卖点调整方案"
    context = "供品牌经理审核。原卖点来自厂家资料，实际传播效果需独立验证。"
    meta = w.finish(data, title, context, focus, questions,
                    query.model_copy(update={"sku": strategy.product.sku, "category_code": strategy.scope.category_code}))
    return MessageReport(**data.model_dump(), **meta)


def _lookup(snapshots, query):
    found = []
    for category, snap in snapshots.items():
        if query.category_code and category != query.category_code:
            continue
        if not snap.catalog.grant.own or not snap.catalog.grant.evidence:
            continue
        for role in ("own", "competitor"):
            sel = Selector(role=role, value=query.sku, lookup=query.lookup)
            found.extend((snap, sel) for _ in snap.catalog.matching(sel))
    if not found:
        raise RoutingError("授权的产品资料中未找到此机型，请核对品类、完整型号或 SKU 编码。")
    if len(found) > 1:
        raise RoutingError("机型不唯一，请指定品类和准确的 SKU 编码。")
    snap, sel = found[0]
    if query.version is not None and snap.version != query.version:
        raise RoutingError("产品资料版本已切换，请重新查询。")
    return snap, sel


def _summary(d):
    core = [g.benefit for g in d.groups if g.section == "core"]
    if core:
        return f"本款主打 {len(core)} 项价值，分别是" + "、".join(core) + "。"
    if d.status == "unavailable":
        return "当前授权范围内没有可展示的产品定义资料。"
    return "当前仅展示可核对的定位和卖点，缺少完整的核心价值分组。"


def _specs(point):
    for spec in point.specifications:
        info, value = spec.definition, known(spec.material.value)
        if not info.label or info.label.startswith("待核字段") or value is None:
            continue
        if info.status == "已确认":
            flag = "（待核）" if spec.caution else ""
            if info.label.startswith("是否") and value in ("是", "否", info.label[2:]):
                yield ("非" if value == "否" else "") + info.label[2:] + flag
            else:
                unit = info.unit if info.unit and not str(value).endswith(info.unit) else ""
                yield f"{info.label}为{value}{unit}{flag}"


def _section(w, pool, d, group, i):
    details = []
    for code in group.point_codes:
        p = d.points[code]
        statement = p.statement or p.name
        specs = list(_specs(p))
        title = "" if p.name in statement else f"「{p.name}」"
        config = "。登记配置列明" + "、".join(specs) if specs else ""
        details.append(title + statement.rstrip("。") + config + "。")
        path = "/definition/points/" + code.replace("~", "~0").replace("/", "~1")
        ref = w.cite(statement, path + ("/statement" if p.statement else "/name"), "产品卖点")
        if specs:
            field = w.cite("、".join(specs), path + "/specifications", "关联配置")
            pool.offer("spec", 3, f"「{p.name}」有哪些登记配置可以核对？",
                       "、".join(specs) + "。配置只说明所列属性，实际效果还需同条件验证。",
                       ref, field, anchors=(group.benefit,))
        if group.section == "core" and not specs:
            # Preserve the actual performance statements together with their conditions.
            # A general positioning slogan or a single short outcome can omit both.
            sources = {m.evidence_id for m in d.originals}
            cited = [(j, q) for j, q in enumerate(p.quotes) if q.evidence_id in sources and q.excerpt != p.name]
            cited = cited or list(enumerate(p.quotes))
            excerpts = "、".join(f"“{q.excerpt}”" for _, q in cited)
            proofs = [w.cite(q.excerpt, path + f"/quotes/{j}", "厂家原句") for j, q in cited]
            pool.offer("quote", 2, f"「{p.name}」有哪些原文依据？",
                       f"厂家原文提到{excerpts}。效果和适用条件还需对照测试资料。", ref, *proofs,
                       anchors=(group.benefit,))
    label = f"{SECTIONS[group.section]} · {group.benefit}"
    text = "\n".join(details)
    ref = w.add(label, text, f"/definition/groups/{i}", "价值主张及直接关联卖点", "conditional")
    if group.section == "support":
        pool.offer("extra", 5, f"配套价值「{group.benefit}」具体怎么实现？", text, ref)


def get_sku_profile(
    snapshots: dict[str, Snapshot], query: ProfileRequest,
) -> (ProfileReport | DemandReport | BenchmarkReport | PurchaseDecisionReport | MessageReport | CampaignReport
      | ContentScriptReport | ChoiceReport):
    snap, sel = _lookup(snapshots, query)
    if query.need_choice:
        from .need_current import decide_current
        return decide_current(snap, sel, query)
    if query.profile_type == "product_benchmark":
        benchmark, reference = read_benchmark_profile(
            snap, sel, channel=query.channel, version=query.version, conditions=query.conditions)
        return BenchmarkReport(**describe_benchmark(benchmark, query, reference))

    if query.profile_type == "purchase_decision":
        decision = read_purchase_decision(snap, sel, version=query.version)
        return PurchaseDecisionReport(**describe_purchase_decision(decision, query))
    if query.profile_type == "consumer_demand":
        demand, = read_consumer_demands(snap, [sel], version=query.version).values()
        return DemandReport(**describe_demand(demand, query))
    d, = read_product_definitions(snap, [sel], version=query.version).values()
    if query.profile_type in ("message_strategy", "campaign_plan", "content_script"):
        demand, = read_consumer_demands(snap, [sel], version=d.version).values()
        if query.profile_type == "content_script":
            brief = query.campaign_brief or CampaignBrief()
            task = query.script_brief or ScriptBrief()
            if task.channel and not brief.channels:
                brief = brief.model_copy(update={"channels": (CampaignChannel(channel=task.channel),)})
            query = query.model_copy(update={"campaign_brief": brief, "script_brief": task,
                                             "message_focus": query.message_focus or MessageFocus()})
        proofs = ()
        if query.profile_type == "message_strategy" and query.message_focus == MessageFocus() and snap.category_pack:
            from .business_priority import core_proofs
            card = snap.category_pack.cards.get(d.product.sku, {})
            pool = snap.catalog.grant.competitors if d.product.sku in snap.catalog.grant.own else snap.catalog.grant.own
            peer = next((sku for sku in card.get("tracking", {}) if sku in pool), None)
            proofs = core_proofs(snap.category_pack, d.product.sku, peer)
        strategy = build_message_strategy(d, demand, focus_need=query.focus_need, message_focus=query.message_focus,
                                          proofs=proofs)
        if query.profile_type == "message_strategy":
            return _describe_strategy(strategy, query)
        campaign = build_campaign(strategy, query.campaign_brief or CampaignBrief())
        if query.profile_type == "campaign_plan":
            return CampaignReport(**describe_campaign(campaign, query))
        script = build_content_script(strategy, campaign, query.script_brief or ScriptBrief())
        return ContentScriptReport(**describe_content_script(script, query))
    w = Writer()
    summary = _summary(d)
    pool = Suggestions(query.displayed_summary or summary)
    for i, pos in enumerate(d.positioning):
        w.add(pos.role or "厂家定位", str(pos.value), f"/definition/positioning/{i}", "厂家定位")
    for section in SECTIONS:
        for i, group in enumerate(d.groups):
            if group.section == section:
                _section(w, pool, d, group, i)
    for code in d.ungrouped:
        p = d.points[code]
        key = code.replace("~", "~0").replace("/", "~1")
        w.add("未分组卖点", p.statement or p.name, f"/definition/points/{key}", "解析卖点")
    if not d.points:
        for i, m in enumerate(d.originals):
            w.add("厂家卖点", str(m.value if known(m.value) is not None else m.label),
                  f"/definition/originals/{i}", "厂家原文")
    w.gaps.extend(d.gaps)
    if w.findings:
        if d.gaps:
            ref = w.cite(d.gaps[0], "/definition/gaps/0", "资料核对")
            pool.offer("check", -2, "哪项信息最需要先核实再用于宣传？", d.gaps[0], ref)
        ref = w.cite(summary, "/summary", "产品价值归纳")
        pool.offer("scope", 10, "这份画像能说明实际使用效果吗？",
                   "画像说明厂家的产品定位和方案，实际表现需结合测试条件和用户反馈核实。", ref)
        product = w.cite(d.product.model, "/definition/product/model", "产品身份")
        pool.offer("model", 11, "核对同系列其他款时要注意什么？",
                   f"本次只覆盖完整型号 {d.product.model}，其他后缀需要单独查询。", product)
        pool.offer("choice", 12, "能从这些卖点判断顾客实际购买的原因吗？",
                   "产品资料能解释厂家提供什么，实际选择原因还需消费者自述或选择记录。", ref)
    data = ProfileData(version=d.version, scope=d.scope, definition=d, status=d.status, summary=summary)
    title = f"{d.product.brand or ''} {d.product.model} · 产品定义画像".strip()
    context = "以下为厂家定位和标称效果。登记配置仅用于核对相关属性，实际效果需另行验证。"
    focus = d.gaps[0] if d.gaps else "可按相同价值逐项核对其他产品。"
    # Normalize the selector so a model and its authorized code address one analysis.
    meta = w.finish(data, title, context, focus, pool.choose(),
                    query.model_copy(update={"sku": d.product.sku, "category_code": d.scope.category_code}))
    return ProfileReport(**data.model_dump(), **meta)
