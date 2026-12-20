"""CS-01 research over the structured PR-05 and CI-04 receipts."""

from collections import defaultdict
from typing import Literal

from pydantic import Field, model_serializer

from .catalog import Material, Product, ProductScope, Record, Text, known, require
from .definition import Benefit, ProductDefinition, SellingPoint
from .demand import Audience, ConsumerDemand, ContextItem
from .semantic import Edition

Action = Literal["lead", "support", "deemphasize", "hold"]
NEED_ORDER = {"核心选购因素": 0, "重点比较因素": 1, "辅助考虑因素": 2}
ACTION_LABELS = {"lead": "首位候选", "support": "辅助", "deemphasize": "弱化", "hold": "暂缓"}


class MessageFocus(Record):
    """Conjunctive constraints on a single CI-04 response, never a union across needs."""
    topics: tuple[Literal["小厨房", "嵌入", "囤货", "串味", "冷冻", "容量", "保鲜", "净味", "能耗",
                          "分区", "噪声", "外观", "制冰", "耐用"], ...] = Field(default=(), max_length=5)
    audience: Text | None = Field(default=None, max_length=32)


class MessageRoute(Record):
    need_number: Text
    need_node: Text
    need_role: Text
    question: Text
    criterion_node: Text
    concern: Text
    standard: Text
    audiences: tuple[Audience, ...]
    local_audiences: dict[Text, Text]
    scenes: tuple[ContextItem, ...]
    tasks: tuple[ContextItem, ...]
    benefits: tuple[Benefit, ...]
    prerequisites: tuple[Text, ...]
    upstream_support: str | None

    @property
    def has_context(self) -> bool:
        return bool((self.local_audiences or self.audiences) and self.scenes and self.benefits)


class Message(Record):
    point: SellingPoint
    order: int
    action: Action
    proposed_angle: str | None
    confidence: Literal["conditional", "limited", "pending"]
    reason: Text
    routes: tuple[MessageRoute, ...]


class MessageStrategy(Record):
    question_id: Literal["CS-01"] = "CS-01"
    method_version: Literal["1.0", "1.1"] = "1.0"
    message_focus: MessageFocus | None = None
    version: Text
    scope: ProductScope
    product: Product
    editions: dict[str, Edition]
    upstream_methods: dict[str, str]
    focus_need: str | None
    review_status: Literal["pending"] = "pending"
    status: Literal["draft", "partial", "unavailable"]
    messages: tuple[Message, ...]
    sources: dict[str, Material]
    unmapped_originals: tuple[Text, ...]
    gaps: tuple[Text, ...]

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.message_focus is None:
            data.pop("message_focus", None)  # Keep legacy receipts and analysis IDs stable.
        return data


def _matches(route: MessageRoute, focus: MessageFocus) -> bool:
    audience = tuple(route.local_audiences.values()) or tuple(a.name for a in route.audiences)
    if focus.audience and not any(focus.audience in name for name in audience):
        return False
    scene = "、".join(s.name for s in route.scenes)
    criterion = route.concern + "、" + route.standard
    # A broad audience can care about many things. A benefit must address this criterion.
    synonyms = {"嵌入": ("嵌入", "平嵌", "零嵌"), "能耗": ("能耗", "耗电", "能效"),
                "噪声": ("噪声", "静音", "噪音", "运行声音"), "外观": ("外观", "颜值", "面板"),
                "保鲜": ("保鲜", "锁鲜"), "冷冻": ("冷冻", "速冻", "深冷")}
    for topic in focus.topics:
        if topic == "小厨房":
            if not any(term in scene or term in route.question for term in
                       ("小厨房", "窄厨房", "小户型", "厨房空间有限", "厨房狭小", "厨房空间小")):
                return False
        elif topic == "囤货":
            if not any(term in scene or term in route.question for term in ("囤货", "囤菜", "集中采购")):
                return False
        elif not any(term in criterion for term in synonyms.get(topic, (topic,))):
            return False
    return True


def _routes(definition, needs, points, focus):
    groups = {group.node: group for group in definition.groups}
    routes = defaultdict(list)
    for need in needs:
        for criterion in need.criteria:
            audiences = tuple(a for a in need.audiences
                              if not criterion.local_audiences or a.local in criterion.local_audiences)
            for response in criterion.responses:
                if response.point is None:
                    continue
                point = points.get(response.point.node)
                require(point and point.code == response.point.code and
                        set(response.quotes) == set(point.quotes), "两份画像的直接卖点或原文不一致")
                benefits = tuple(groups[g.node] for g in criterion.groups if g.node in groups
                                 and point.code in groups[g.node].point_codes
                                 and groups[g.node].section != "endorsement")
                route = MessageRoute(need_number=need.number, need_node=need.node, need_role=need.role,
                                     question=need.question, criterion_node=criterion.node, concern=criterion.name,
                                     standard=criterion.standard, audiences=audiences,
                                     local_audiences=criterion.local_audiences, scenes=need.scenes, tasks=need.tasks,
                                     benefits=benefits, prerequisites=response.prerequisites,
                                     upstream_support=response.support)
                if (focus is None or _matches(route, focus)) and route not in routes[point.node]:
                    routes[point.node].append(route)
    return routes


def _route_order(route):
    return (not route.has_context, NEED_ORDER.get(route.need_role, len(NEED_ORDER)),
            not any(group.section == "core" for group in route.benefits))


def _rank(definition, routes):
    ranked = []
    product_points = {code for group in definition.groups if group.section != "endorsement"
                      for code in group.point_codes}
    endorsements = {code for group in definition.groups if group.section == "endorsement"
                    for code in group.point_codes} - product_points
    for point in definition.points.values():
        paths = tuple(sorted(routes.get(point.node, ()), key=_route_order))
        if not point.quotes or point.evidence_scope == "check_parameters":
            tier = 3
        elif not paths or point.code in endorsements:
            tier = 2
        else:
            tier = 0 if paths[0].has_context else 1
        path_priority = _route_order(paths[0]) if paths else (True, len(NEED_ORDER), True)
        priority = (tier, *path_priority, point.evidence_scope != "linked_parameters")
        ranked.append((priority, point, paths))
    return sorted(ranked, key=lambda item: item[0])


def _message(point, paths, tier, order):
    action: Action
    angle = None
    if tier == 3:
        action, confidence = "hold", "pending"
        reason = "暂缓使用。发布前核对原文及配置、单位或适用范围。"
    elif tier == 2:
        action, confidence = "deemphasize", "limited"
        reason = ("保留为品牌背书，产品利益使用直接证据。" if paths else
                  "降为补充资料。选定范围内缺少本款同题直接回应。")
    else:
        action = "lead" if tier == 0 and order == 1 else "support"
        route = paths[0]
        confidence = "conditional" if route.has_context and point.evidence_scope == "linked_parameters" else "limited"
        angle = route.benefits[0].benefit if route.benefits else route.concern
        reason = ("按同题客群、场景、选购角色和产品依据排序。" if route.has_context else
                  "保留为辅助信息，先补齐同题客群、场景或可对照的产品利益。")
        if point.evidence_scope == "manufacturer_only":
            reason += "依据为厂家资料，发布前须核对条件和效果。"
    return Message(point=point, order=order, action=action, proposed_angle=angle, confidence=confidence,
                   reason=reason, routes=paths)


def build_message_strategy(definition: ProductDefinition, demand: ConsumerDemand, *,
                           focus_need: str | None = None, message_focus: MessageFocus | None = None) -> MessageStrategy:
    """Use current authorized receipts. Focus uses a CI-04 need number for this SKU."""
    require(definition.scope == demand.scope and definition.version == demand.version
            and definition.product == demand.product and
            all(demand.editions.get(key) == edition for key, edition in definition.editions.items()),
            "两份画像的版本、范围或机型不一致")
    needs = tuple(need for need in demand.needs if focus_need is None or need.number == focus_need)
    require(focus_need is None or len(needs) == 1, "未找到所选本款选购问题")
    points = {point.node: point for point in definition.points.values()}
    require(len(points) == len(definition.points), "本款卖点节点重复")
    routes = _routes(definition, needs, points, message_focus)
    messages = tuple(_message(point, paths, priority[0], order)
                     for order, (priority, point, paths) in enumerate(_rank(definition, routes), 1))
    source_items = (*definition.positioning, *definition.originals, *demand.originals)
    sources = {material.evidence_id: material for material in source_items}
    quoted = {quote.evidence_id for point in points.values() for quote in point.quotes}
    audience_refs = {ref for paths in routes.values() for path in paths for a in path.audiences for ref in a.source_ids}
    require((quoted | audience_refs) <= sources.keys(), "卖点或客群的原文索引缺失")
    unmapped = tuple(m.evidence_id for m in definition.originals if m.evidence_id not in quoted)
    gaps = [*definition.gaps, *demand.gaps,
            "现有依据为快照中的厂家资料，历史投放原稿、曝光结果和顾客反馈需另行核对。"]
    status = "unavailable" if not messages and not definition.originals else "partial"
    if messages and messages[0].action == "lead":
        status = "draft"
    else:
        gaps.append("当前无法确定有同题客群、场景和产品利益依据的首位卖点。")
    if unmapped:
        gaps.append("部分厂家原文未映射到解析卖点，保留原文待复核。")
    if message_focus is not None and not routes:
        gaps.insert(0, "本款未找到同时符合所选条件的直接回应，先核对目标客群、使用场景和选购标准。")
    return MessageStrategy(version=definition.version, scope=definition.scope, product=definition.product,
                           method_version="1.1" if message_focus is not None else "1.0", message_focus=message_focus,
                           editions=demand.editions, upstream_methods={"PR-05": definition.method_version,
                                                                       "CI-04": demand.method_version},
                           focus_need=focus_need, status=status, messages=messages, sources=sources,
                           unmapped_originals=unmapped, gaps=tuple(dict.fromkeys(gaps)))


def message_copy(message: Message) -> str:
    """A reviewable alternative to the original claim, under this route's conditions."""
    route = message.routes[0]
    if "嵌入" in route.concern and "橱柜" in route.question + route.standard + route.benefits[0].benefit:
        return "想让冰箱和橱柜齐平？先量预留位，再对照机身尺寸、散热间隙和开门空间。"
    if "串味" in route.concern and "制冷" in route.standard + route.benefits[0].benefit:
        return "担心不同食材串味？选购时先看冷藏和冷冻怎样隔开。"
    if "冷冻区容量" in route.concern:
        return "一次备足食材，先看冷冻区能放多少，再核对分区和常用包装尺寸。"
    return f"关心{route.concern}？先对照厂家的说明，看看是否符合你的使用条件。"


def review_message(message: Message) -> str:
    point = message.point
    lines = [f"原卖点为「{point.statement or point.name}」。"]
    if message.action in ("hold", "deemphasize"):
        lines.append(message.reason)
        lines.extend(s.caution for s in point.specifications if s.caution)
    else:
        route = message.routes[0]
        audience = tuple(route.local_audiences.values()) or tuple(a.name for a in route.audiences)
        scene = "、".join(s.name for s in route.scenes)
        lines.append(f"面向{'、'.join(audience) or '待核客群'}，使用场景为{scene or '待核'}。")
        if route.has_context:
            lines.append(f"建议改为「{message_copy(message)}」")
            lines.append(f"希望说明的利益是「{message.proposed_angle}」，需核对{route.standard.rstrip('。')}。")
        else:
            lines.append(message.reason)
        lines.extend(route.prerequisites)
        lines.append("仅作选购参考，适用条件和实际效果须另核，不能作无条件承诺。")
    if point.quotes:
        lines.append(f"厂家原文「{point.quotes[0].excerpt}」。")
    return "\n".join(lines)


def describe_message(message: Message) -> str:
    point = message.point
    lines = [f"原卖点：{point.statement or point.name}", message.reason]
    if message.proposed_angle:
        lines.append(f"建议表达重点：{message.proposed_angle}")
    if message.routes:
        route = message.routes[0]
        audience = tuple(route.local_audiences.values()) or tuple(a.name for a in route.audiences)
        scenes = tuple(s.name for s in route.scenes)
        lines.append(f"目标客群：{'、'.join(audience) or '待核'}。场景：{'、'.join(scenes) or '待核'}。")
        lines.append(f"选购关注：{route.concern}。选择标准：{route.standard}")
        lines.append("比较前提：" + ("；".join(route.prerequisites) or "发布前核对适用条件"))
    lines.extend(f"厂家原文：{q.excerpt}（{q.evidence_id}）" for q in point.quotes)
    for spec in point.specifications:
        if spec.caution:
            lines.append(spec.caution)
        elif spec.definition.label and known(spec.material.value) is not None:
            unit = f"，单位 {spec.definition.unit}" if spec.definition.unit else ""
            lines.append(f"登记配置：{spec.definition.label} {spec.material.value}{unit}"
                         f"（{spec.material.evidence_id}）")
    return "\n".join(lines)


def render_message_strategy(result: MessageStrategy) -> str:
    lines = [f"# {result.product.model} · 卖点调整方案", "供品牌经理审核。原卖点取自厂家资料。"]
    for message in result.messages:
        lines.extend((f"## {message.order}. {ACTION_LABELS[message.action]} · {message.point.name}",
                      review_message(message) if result.message_focus is not None else describe_message(message)))
    for ref in result.unmapped_originals:
        material = result.sources[ref]
        lines.append(f"待核厂家原文：{material.value or material.label}（{ref}）")
    lines.extend(("## 核对与验证", *result.gaps,
                  "品牌经理可对照现有素材与备选表达，在同渠道和同类受众下记录卖点理解率与合格咨询率。"))
    return "\n\n".join(lines) + "\n"
