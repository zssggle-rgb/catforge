"""CS-01 research over the structured PR-05 and CI-04 receipts."""

import re
from collections import defaultdict
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .catalog import Digest, Material, Product, ProductScope, Record, Text, canonical_hash, known, require
from .definition import Benefit, ProductDefinition, SellingPoint
from .demand import Anchor, Audience, ConsumerDemand, ContextItem
from .demonstration import demonstration
from .semantic import Edition

Action = Literal["lead", "support", "deemphasize", "hold"]
NEED_ORDER = {"核心选购因素": 0, "重点比较因素": 1, "辅助考虑因素": 2}
ACTION_LABELS = {"lead": "首位候选", "support": "辅助", "deemphasize": "弱化", "hold": "暂缓"}
MEASUREMENT = ("同渠道、同受众、同一有效样本定义下，比较原稿和候选稿的理解率"
               "（正确复述人数除以有效答题人数）。无观察或分母为零时不评效果，不推断销量。")
# Classify what is being negated. Restrictions on proof or comparison say
# nothing about the presence of a feature on the product.
_OBJECT = r"[^。！？；，、,;\n不未没无但而且]{1,48}?"
_QUALIFICATION = re.compile(
    r"待(?:核|确认|验证|实测)|未(?:经)?(?:确认|核实|核验|验证|实测|测量|知|披露|登记)|不确定|冲突"
    r"|(?:资料|依据|证据|信息|数据|样本|支持)(?:不足|缺失|不全|待补)"
    r"|(?:缺少|缺乏|尚无|没有|未经|未提供|未见|无法提供|不能提供|未能提供|不提供|无)"
    rf"(?:{_OBJECT}的)?(?:充分|足够|可靠|相关|可用|有效|实测|直接|相应|完整|可核实|的)*"
    r"(?:资料|材料|记录|证据|依据|支持|数据|信息|报告|样本|结果|证明|测试|说明|原文|安装图)"
    r"|(?:不能|不可|不宜|不建议|不足以|不支持|不具备|无法|没法|未能|未经|未|禁止|不得)"
    r"(?:直接|据此|完全|独立|单独|简单|横向|相互|用于|作为|进行|充分|可靠|进一步|随意|对外)*"
    rf"(?:(?:与|和|同|跟|拿|将|把|对){_OBJECT}(?=比较|对比|类比|比对|等同|相提并论|相比))?"
    r"(?:证实|确定|证明|确认|核实|核验|验证|判断|保证|评价|评估|认定|推断|推导|断言|推定|比较|对比|类比|"
    r"比对|等同|相提并论|相比|换算|排名|归因|宣传|发布|承诺|宣称|下结论|实测)"
)
INSTALL = re.compile("尺寸|宽度|深度|高度|机身宽|预留|嵌入|平嵌|零嵌|开门|占地|放得下")
FIT = re.compile("尺寸|宽度|深度|高度|机身宽|预留|开门|放得下")
SMALL = re.compile("小厨房|窄厨房|厨房(?:空间)?(?:很小|小|狭小|有限|不大|窄)|小户型.{0,18}厨房")
STOCK = re.compile("囤货|囤菜|集中采购|一次备足")
TOPICS = {"嵌入": ("嵌入", "平嵌", "零嵌", "橱柜齐平"), "能耗": ("能耗", "耗电", "能效", "节能", "省电"),
          "噪声": ("噪声", "静音", "噪音", "运行声音"), "外观": ("外观", "颜值", "面板"),
          "保鲜": ("保鲜", "锁鲜"), "冷冻": ("冷冻", "速冻", "深冷"), "容量": ("容量", "容积"),
          "串味": ("串味", "串气", "串味儿", "串臭", "异味互串")}


class MessageFocus(Record):
    """Conjunctive constraints on a single CI-04 response, never a union across needs."""
    topics: tuple[Literal["小厨房", "嵌入", "囤货", "串味", "冷冻", "容量", "保鲜", "净味", "能耗",
                          "分区", "噪声", "外观", "制冰", "耐用"], ...] = Field(default=(), max_length=5)
    audience: Text | None = Field(default=None, max_length=32)
    terms: tuple[Text, ...] = Field(default=(), max_length=5, description="按 topics 顺序保留原问命中的短语")

    @model_validator(mode="after")
    def validate_terms(self):
        require(len(set(self.topics)) == len(self.topics), "同一选购条件重复")
        if self.terms:
            require(len(self.terms) == len(self.topics), "原问与选购条件不对应")
            for term, topic in zip(self.terms, self.topics):
                pattern = {"小厨房": SMALL, "囤货": STOCK}.get(topic)
                require(len(term) <= 32 and (pattern.fullmatch(term) if pattern else
                        term in TOPICS.get(topic, (topic,))), "原问与选购条件不对应")
        return self


class MessageRoute(Record):
    anchors: tuple[Anchor, ...] | None = None
    use: Literal["analysis", "internal", "draft"] | None = None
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


class ClaimReview(Record):
    """One proposed statement and its exact product/need/criterion/point path."""
    product_node: Text
    point_node: Text
    need_node: Text | None
    criterion_node: Text | None
    audience_ids: tuple[Text, ...]
    scene_nodes: tuple[Text, ...]
    source_ids: tuple[Text, ...]
    suggestion: Text | None
    limits: tuple[Text, ...]
    binding: Digest


class MessageStrategy(Record):
    question_id: Literal["CS-01"] = "CS-01"
    method_version: Literal["1.0", "1.1"] = "1.0"
    message_focus: MessageFocus | None = None
    selection: Literal["selected", "choose", "missing"] | None = None
    reviews: tuple[ClaimReview, ...] = ()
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
            data.pop("selection", None)
            data.pop("reviews", None)
        return data


_NEGATIVE_BEFORE = re.compile(
    r"(?:不(?!同|仅|断|锈钢)|没|无(?!缝|霜|障碍)|非(?!常)|(?<!特)别|排除|禁止|拒绝|缺少|缺乏)[^。！？，、；,;但而]{0,8}$")
_NEGATIVE_AFTER = re.compile(r"^(?:安装|功能|场景|家庭)?(?:不(?:支持|建议|适用|适合|可行|需要|考虑|具备)|不可|不能|无法|除外|未确认|待核)")
# Mask only affirmative compounds. "未搭载无霜功能" must keep its outer predicate.
_AFFIRMATIVE = re.compile(
    r"无(?:霜|缝|障碍|菌|异味|噪音|噪声|串味|串气)|(?:不能|没有|不会|不再|不)(?:串味|串气)"
    r"|不(?:同|仅|锈钢|断|凸出|留缝)|互不干扰|非常|厨房(?:空间)?不大|(?<!没)有无"
)
_DENIED_CLAIM = re.compile(
    rf"(?:无|缺少|缺乏|欠缺)(?:{_OBJECT})?(?:功能|能力|模式|配置|模块|配件|组件|装置|系统|技术|设计|方案)"
    r"|不(?:支持|适合|适用|适于|建议|具备|提供|允许|兼容|符合|满足|成立|可|能|足以|需要|含|带|配备|搭载|达标|生效)"
    r"|未(?:提供|能|支持|配备|配置|搭载|安装|采用|包含|含|带|达到|实现|通过|满足|具备|达标)|无法|没法|没有|禁止"
)
_UNCLEAR_NEGATION = re.compile(r"不|未|没|无|非|否定|缺少|缺乏|欠缺|缺失|存疑|难以|不详")
_FIT_DESIGN = re.compile(r"嵌入|平嵌|零嵌|前置散热|贴墙|占地")
_ISOLATION = re.compile(r"独立制冷|独立循环|物理隔绝|双系统")
_FIT_LIMIT = re.compile(
    r"(?:实际|实测)?(?:安装条件|嵌入效果|嵌入缝隙(?:与橱柜条件)?|开门空间)待核"
    r"|(?:厂家)?未给出与(?:常规|普通|其他)嵌入方案的实测对比")
_ISOLATION_LIMIT = re.compile(r"缺少(?:实测)?温度波动数据|第三方(?:验证|检测)待核|缺第三方对比测量")


def _review_support(route, point):
    """Separate a verification-only limitation from the required design feature.

    A buying check may use a documented design even when its installation or
    field performance is unknown. Never strip a generic lack of proof.
    """
    support = route.upstream_support or ""
    if INSTALL.search(route.concern):
        feature, limit = _FIT_DESIGN, _FIT_LIMIT
    elif "串味" in route.concern + route.standard + route.question:
        feature, limit = _ISOLATION, _ISOLATION_LIMIT
    else:
        return support
    clauses = re.split(r"[，。；,;]", support)
    if not (clauses[0].startswith("需保持") and feature.search(clauses[0])
            and feature.search(point.statement or point.name)
            and any(feature.search(q.excerpt) for q in point.quotes)):
        return support
    return "；".join(clause for clause in clauses if not limit.fullmatch(clause.strip()))


def _claim_texts(route, point):
    return (route.concern, route.standard, _review_support(route, point), point.name,
            point.statement or "", *(q.excerpt for q in point.quotes), *(b.benefit for b in route.benefits))


def _basis(route: MessageRoute, point: SellingPoint, *, direct_only=False) -> Literal["available", "pending", "contradicted"]:
    """Classify each clause before filtering, ranking or reusing a statement."""
    # A buying criterion may ask “是否方便”. A response that only poses
    # the question cannot establish the capability.
    pending = bool(re.search(r"是否|有无", route.upstream_support or ""))
    texts = _claim_texts(route, point)
    if direct_only:
        texts = (route.concern, route.standard, route.upstream_support or "",
                 *(a.excerpt for a in route.anchors if a.reasons))
    for text in texts:
        # Remove only the qualification. A separate denial in the same sentence still wins.
        text = _AFFIRMATIVE.sub("正向描述", re.sub(r"\s+", "", text))
        text, count = _QUALIFICATION.subn(" ", text)
        if _DENIED_CLAIM.search(text):
            return "contradicted"
        # For an unclassified negative expression keep the legacy order but withhold
        # a new statement. A missing evidence qualifier cannot authorize a handoff.
        pending = pending or count > 0 or bool(_UNCLEAR_NEGATION.search(text))
    return "pending" if pending else "available"


def _denies(text, pattern):
    """Check every occurrence. A positive label cannot override a negative standard."""
    for match in pattern.finditer(text):
        prefix = _AFFIRMATIVE.sub("正向描述", text[:match.start()])
        # A desired absence of odour transfer is a positive buying concern.
        if match.group() in ("串味", "串气"):
            prefix = re.sub(r"(?:不会|不再|不能|不想|不要|不)$", "", prefix)
        if _NEGATIVE_BEFORE.search(prefix) or _NEGATIVE_AFTER.search(text[match.end():]):
            return True
    return False


def _affirms(text, pattern):
    return bool(pattern.search(text)) and not _denies(text, pattern)


def _target_route(route: MessageRoute, focus: MessageFocus, point: SellingPoint) -> MessageRoute | None:
    local, audiences, scenes = route.local_audiences, route.audiences, route.scenes
    criterion = route.concern + "、" + route.standard
    evidence = (criterion, route.question, route.upstream_support or "", *route.prerequisites,
                point.name, point.statement or "", *(q.excerpt for q in point.quotes),
                *(b.benefit for b in route.benefits))
    if focus.audience:
        target = re.compile(re.escape(focus.audience))
        if any(_denies(text, target) for text in evidence):
            return None
        if local:
            local = {k: v for k, v in local.items() if _affirms(v, target)}
            audiences = tuple(a for a in audiences if a.local in local)
        else:
            audiences = tuple(a for a in audiences if _affirms(a.name, target))
        if not (local or audiences):
            return None
    for topic in focus.topics:
        pattern = {"小厨房": SMALL, "囤货": STOCK}.get(topic) or re.compile("|".join(TOPICS.get(topic, (topic,))))
        if any(_denies(text, pattern) for text in evidence) or any(_denies(s.name, pattern) for s in scenes):
            return None
        if topic == "小厨房":
            if not INSTALL.search(criterion):
                return None
        elif topic == "囤货":
            if not re.search("储|存放|收纳|冷冻|冷藏|容量|容积|分区|保鲜|囤", criterion):
                return None
        elif (topic == "串味" and "串味" in route.question
              and re.search("独立制冷|独立循环|隔离|防串", criterion)):
            continue
        elif not pattern.search(criterion):
            return None
        else:
            continue
        matched = tuple(s for s in scenes if _affirms(s.name, pattern))
        if matched:
            scenes = matched
        elif (not _affirms(route.question, pattern) or len(route.scenes) > 1
              or any(pattern.search(s.name) for s in scenes)):
            return None
    return route.model_copy(update={"local_audiences": local, "audiences": audiences, "scenes": scenes})


def _scope(route, point):
    # A field definition decodes a configuration. Only a passage on the
    # same question, point and benefit can support a proposed message.
    if route.anchors is None:
        return route  # Earlier profile format, without category evidence.
    quoted = {(q.evidence_id, q.excerpt) for q in point.quotes}
    require(all((a.evidence_id, a.excerpt) in quoted for a in route.anchors), "同题引文与卖点不符")
    supported = {h for a in route.anchors for h in a.reasons}
    benefits = tuple(g for g in route.benefits if g.code in supported)
    route = route.model_copy(update={"benefits": benefits})
    use = "analysis"
    if (benefits and route.scenes and point.evidence_scope != "check_parameters"
            and not any(s.caution for s in point.specifications)):
        state = _basis(route, point)
        if state == "available":
            use = "draft" if route.has_context else "internal"
        elif (state == "pending" and not any(_QUALIFICATION.search(t) for t in _claim_texts(route, point))
              and _basis(route, point, direct_only=True) == "available"):
            # A different feature or a composite benefit can contain an ambiguous
            # negative. Check only the direct quote, never unlock a public draft.
            use = "internal"
    return route.model_copy(update={"use": use})


def _routes(definition, needs, points, focus):
    groups = {group.node: group for group in definition.groups}
    routes = defaultdict(list)
    contradicted = set()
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
                                     upstream_support=response.support, anchors=response.anchors)
                if _basis(route, point) == "contradicted":
                    contradicted.add(point.node)
                    continue
                if focus is not None:
                    route = _target_route(route, focus, point)
                if route is not None:
                    route = _scope(route, point)
                    if route not in routes[point.node]:
                        routes[point.node].append(route)
    return routes, contradicted


def _route_order(route, focus):
    installation = focus and any(t in focus.topics for t in ("小厨房", "嵌入"))
    fit = installation and FIT.search(route.concern)
    return (not route.has_context, not fit, NEED_ORDER.get(route.need_role, len(NEED_ORDER)),
            not any(group.section == "core" for group in route.benefits))


def _footprint(route, point):
    # One installation criterion may link both a body dimension and a distinct
    # area measurement. A shared customer benefit does not make them the same fact.
    return ("占地" in route.concern and not FIT.search(route.concern)
            or "占地" in point.name and not FIT.search(point.name)
            and any(re.search(r"占地.{0,12}(?:平米|平方米|m²|㎡)", q.excerpt) for q in point.quotes))


def _rank(definition, routes, focus, contradicted):
    ranked = []
    product_points = {code for group in definition.groups if group.section != "endorsement"
                      for code in group.point_codes}
    endorsements = {code for group in definition.groups if group.section == "endorsement"
                    for code in group.point_codes} - product_points
    for point in definition.points.values():
        paths = tuple(sorted(routes.get(point.node, ()), key=lambda r: _route_order(r, focus)))
        if any(r.use is not None for r in paths):
            # Never issue copy for a whole point assembled from mixed evidence.
            # Keep independent, supported questions available for internal checks.
            limited = point.node in contradicted or any(_basis(p, point) == "pending" for p in paths)
            paths = tuple(sorted((r.model_copy(update={"use": "internal"}) if limited and r.use == "draft" else r
                                  for r in paths), key=lambda r: r.use == "analysis"))
        # Preserve the 1.0 ranking for pending evidence. Only the opt-in review
        # requires a resolved claim to produce new copy or a reusable binding.
        if (not point.quotes or point.evidence_scope == "check_parameters" or (not paths and point.node in contradicted)
                or (paths and (paths[0].use == "analysis" or (paths[0].use == "internal" and paths[0].has_context)))
                or (focus is not None and (any(s.caution for s in point.specifications)
                                           or any(_basis(r, point) == "pending" for r in paths)))):
            tier = 3
        elif not paths or point.code in endorsements:
            tier = 2
        else:
            tier = 0 if paths[0].has_context else 1
        path_priority = _route_order(paths[0], focus) if paths else (True, True, len(NEED_ORDER), True)
        area = bool(focus and paths and INSTALL.search(paths[0].concern) and _footprint(paths[0], point))
        priority = (tier, *path_priority, area, point.evidence_scope != "linked_parameters")
        ranked.append((priority, point, paths))
    return sorted(ranked, key=lambda item: item[0])


def _message(point, paths, tier, order, *, choose=False, contradicted=False):
    action: Action
    angle = None
    if tier == 0 and choose:
        action, confidence = "hold", "pending"
        reason = "有多个符合条件的选购问题，先确认本款问题编号，再定主张。"
    elif tier == 3:
        action, confidence = "hold", "pending"
        reason = ("暂缓使用。选择标准或本款产品依据存在反证，不能据此承诺。" if contradicted else
                  "暂缓使用。发布前核对原文及配置、单位或适用范围。")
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
    if paths and paths[0].use == "internal":
        reason = "仅供内部样机核验，不作为首屏文案。"
    return Message(point=point, order=order, action=action, proposed_angle=angle, confidence=confidence,
                   reason=reason, routes=paths)


def _prioritize(messages, focus):
    """Keep one lead and reserve auxiliary copy for a distinct, comparable fact."""
    lead = messages[0] if messages and messages[0].action == "lead" else None
    first = lead.routes[0] if lead else None
    seen = set()
    for message in messages:
        if message.action not in ("lead", "support"):
            yield message
            continue
        path = message.routes[0]
        area = _footprint(path, message.point)
        fact = (path.criterion_node, message.proposed_angle, area)
        if not path.has_context:
            yield message
            continue
        if not first or path.need_node != first.need_node or fact in seen:
            reason = ("移后。同一选择标准和利益已有直接说明，不重复主标题。" if fact in seen else
                      f"移后。{path.need_number} 回应的是「{path.concern}」，需另按该选购场景确认。")
            yield message.model_copy(update={"action": "deemphasize", "reason": reason,
                                              "proposed_angle": None, "confidence": "limited"})
            continue
        seen.add(fact)
        if message.action == "lead":
            reason = (f"{path.need_number} 先排除放不下的风险，再说明占地和外观。"
                      if ("小厨房" in focus.topics or "嵌入" in focus.topics) and FIT.search(path.concern)
                      else f"{path.need_number} 的{path.need_role}，有同题的客群、场景与产品利益依据。")
        elif area:
            reason = "辅助核对占地面积及测量口径。面积不能替代柜位宽深和开门空间。"
        else:
            reason = f"辅助核对「{path.concern}」，先让顾客确认「{first.concern}」，再展开这一点。"
        yield message.model_copy(update={"reason": reason})


def _check_sources(points, sources):
    for point in points:
        for quote in point.quotes:
            source = sources[quote.evidence_id]
            require(source.kind in ("selling_point", "positioning") and any(
                isinstance(value, str) and quote.excerpt in value for value in (source.label, source.value, source.tag)
            ), "卖点引文与厂家原文不一致")


def _priorities(definition, proofs):
    """Both group membership and quoted source must match this exact point."""
    members = {g.code: g.point_codes for g in definition.groups if g.section == "core"}
    result = {}
    for rank, proof in enumerate(proofs):
        for point in definition.points.values():
            if point.code in members.get(proof.code, ()) and any(
                    q.evidence_id == proof.evidence_id and q.excerpt == proof.quote for q in point.quotes):
                result.setdefault(point.node, rank)
    return result


def _screen(messages, order, contradicted):
    """Add a verifiable demonstration without upgrading a held claim."""
    shown = False
    for message in messages:
        point = message.point
        if (point.node not in order or point.node in contradicted or
                any(_basis(path, point) == "contradicted" for path in message.routes)):
            yield message
            continue
        if not message.routes or message.routes[0].use in ("analysis", "internal"):
            yield message
            continue
        if not shown:
            shown = True
            mode = ("首屏演示" if message.action == "lead" else
                    "仅供内部样机核验，先查本款配置与适用条件，未核实不得对外使用")
            route = message.routes[0] if message.routes else None
            parameter = next((s.definition.label for s in point.specifications if not s.caution and s.definition.label), None)
            method = demonstration(
                point.name, route.standard if route else point.statement or point.name,
                scene=route.scenes[0].name if route and route.scenes else None,
                task=route.tasks[0].name if route and route.tasks else None,
                requirement=route.prerequisites[0] if route and route.prerequisites else None,
                parameter=parameter)
            reason = f"{message.reason}{mode}。{method}"
        else:
            reason = f"{message.reason}「{point.name}」移到后屏，避免与第一项争抢主标题。"
        yield message.model_copy(update={"reason": reason})


def build_message_strategy(definition: ProductDefinition, demand: ConsumerDemand, *,
                           focus_need: str | None = None, message_focus: MessageFocus | None = None,
                           proofs=()) -> MessageStrategy:
    """Use current authorized receipts. Focus uses a CI-04 need number for this SKU."""
    require(definition.scope == demand.scope and definition.version == demand.version
            and definition.product == demand.product and
            all(demand.editions.get(key) == edition for key, edition in definition.editions.items()),
            "两份画像的版本、范围或机型不一致")
    needs = tuple(need for need in demand.needs if focus_need is None or need.number == focus_need)
    require(focus_need is None or len(needs) == 1, "未找到所选本款选购问题")
    points = {point.node: point for point in definition.points.values()}
    require(len(points) == len(definition.points), "本款卖点节点重复")
    routes, contradicted = _routes(definition, needs, points, message_focus)
    ranked = _rank(definition, routes, message_focus, contradicted)
    order = _priorities(definition, proofs) if message_focus == MessageFocus() and not focus_need else {}
    if order:
        # Keep evidence eligibility and the consumer's buying priority ahead
        # of the manufacturer's emphasis. Stable ties preserve the old order.
        ranked.sort(key=lambda row: (*row[0][:4], order.get(row[1].node, len(proofs))))
    viable = {r.need_number: r for priority, _, paths in ranked if priority[0] == 0 for r in paths if r.has_context}
    choose = bool(message_focus and (message_focus.topics or message_focus.audience) and len(viable) > 1)
    messages = tuple(_message(point, paths, priority[0], order, choose=choose,
                              contradicted=not paths and point.node in contradicted)
                     for order, (priority, point, paths) in enumerate(ranked, 1))
    source_items = (*definition.positioning, *definition.originals, *demand.originals)
    sources = {material.evidence_id: material for material in source_items}
    quoted = {quote.evidence_id for point in points.values() for quote in point.quotes}
    audience_refs = {ref for paths in routes.values() for path in paths for a in path.audiences for ref in a.source_ids}
    require((quoted | audience_refs) <= sources.keys(), "卖点或客群的原文索引缺失")
    if message_focus is not None:
        require(all(sources[m.evidence_id] == m for m in source_items), "同一原文编号内容冲突")
        _check_sources(points.values(), sources)
        require(all(sources[key].kind == "audience_text" for key in audience_refs), "客群原文类型不符")
        messages = tuple(_prioritize(messages, message_focus))
        if order:
            messages = tuple(_screen(messages, order, contradicted))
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
    if choose:
        options = "、".join(f"{number}（{route.question}）" for number, route in viable.items())
        gaps.insert(0, f"请先选一个本款选购问题编号。可选{options}。")
    elif message_focus is not None and not routes:
        gaps.insert(0, "本款未找到同时符合所选条件的直接回应，先核对目标客群、使用场景和选购标准。")
    elif message_focus is not None and status != "draft":
        gaps.insert(0, "先核对直接回应的客群、场景、产品利益、原文和单位。有疑点的性能主张暂缓使用。")
    if message_focus is not None:
        gaps.append(MEASUREMENT)
    result = MessageStrategy(
        version=definition.version, scope=definition.scope, product=definition.product,
        method_version="1.1" if message_focus is not None else "1.0", message_focus=message_focus,
        editions=demand.editions, upstream_methods={"PR-05": definition.method_version, "CI-04": demand.method_version},
        focus_need=focus_need, status=status, messages=messages, sources=sources,
        unmapped_originals=unmapped, gaps=tuple(dict.fromkeys(gaps)))
    if message_focus is None:
        return result
    decision = "choose" if choose else "selected" if status == "draft" else "missing"
    result = result.model_copy(update={"selection": decision})
    return result.model_copy(update={"reviews": tuple(compose_claim_review(result, m) for m in messages)})


def message_copy(message: Message) -> str:
    """A reviewable alternative to the original claim, under this route's conditions."""
    route = message.routes[0]
    if _footprint(route, message.point):
        return "厨房空间紧？对照机身宽深和占地口径，再看安装后还要留多少空间。"
    if INSTALL.search(route.concern):
        return "家里能放下吗？先量预留位，再对照这款的安装图核对散热间隙和开门空间。"
    if "串味" in route.question + route.concern + route.standard:
        return "担心不同食材串味？先核对储存分区、气味隔离方式和适用条件。"
    if "冷冻区容量" in route.concern:
        return "一次备足食材，先看冷冻区能放多少，再核对分区和常用包装尺寸。"
    return f"关心{route.concern}？先对照厂家的说明，看看是否符合你的使用条件。"


def _limits(message):
    point = message.point
    registered = [f"{s.definition.label}「{s.material.value}」" for s in point.specifications if not s.caution]
    scope = ["登记配置为" + "、".join(registered) + "，不能据此推断使用效果。"] if registered else []
    if message.action in ("hold", "deemphasize"):
        limits = scope + [s.caution for s in point.specifications if s.caution]
        if any(_basis(r, point) == "pending" for r in message.routes):
            limits.append("同题资料尚待核实。请补齐配置、单位或效果验证依据，暂不判断能否兑现。")
        return tuple(limits)
    route = message.routes[0]
    limits = scope + list(route.prerequisites)
    if route.upstream_support and route.upstream_support != "有厂家依据":
        conditions = re.sub(r"S\d+@T\d+的?", "", route.upstream_support)
        limits.append(f"本款适用条件与待核项为「{conditions}」。只建议核对，不承诺实测表现。")
    if INSTALL.search(route.concern + route.standard):
        limits.append("机身宽度不等于开孔尺寸。保留原文的部位、单位和“低至”等限定，不能许诺无需留缝。"
                      "安装图及实机未核对前，不演示齐平、开门和取抽屉效果。")
    if "串味" in route.question + route.concern + route.standard:
        limits.append("先核对隔离依据和测试条件，不承诺绝不串味。")
    if point.evidence_scope == "manufacturer_only":
        limits.append("仅有厂家说法，不能当作实测结果。")
    limits.append("适用条件和实际效果须另核，不能作无条件承诺。")
    return tuple(dict.fromkeys(limits))


def review_message(message: Message) -> str:
    point = message.point
    lines = [f"原卖点为「{point.statement or point.name}」。", message.reason]
    for path in message.routes:
        if path.use == "internal":
            limit = "同题客群待核" if not path.has_context else "同一卖点另有待核条件"
            mode = "" if "仅供内部样机核验" in message.reason else "仅供内部样机核验。"
            lines.append(f"{mode}{limit}，不对外投放。"
                         f"在「{path.scenes[0].name}」中核对「{path.concern}」。")
        elif path.use == "analysis":
            lines.append(f"「{path.concern}」仅供分析，不能据此承诺。")
    if message.action in ("lead", "support") and message.routes[0].use != "internal":
        route = message.routes[0]
        audience = tuple(route.local_audiences.values()) or tuple(a.name for a in route.audiences)
        scene = "、".join(s.name for s in route.scenes)
        lines.append(f"面向{'、'.join(audience) or '待核客群'}，使用场景为{scene or '待核'}。")
        if route.has_context:
            lines.append(f"建议改为「{message_copy(message)}」")
            lines.append(f"希望说明的利益是「{message.proposed_angle}」，需核对{route.standard.rstrip('。')}。")
    cited = {(a.evidence_id, a.excerpt) for path in message.routes if path.use in ("draft", "internal")
             for a in path.anchors if a.reasons}
    for q in point.quotes:
        label = ("同一卖点的其他原文，不能补作本题依据" if cited and (q.evidence_id, q.excerpt) not in cited
                 else "厂家原文")
        lines.append(f"{label}「{q.excerpt}」。")
    lines.extend(_limits(message))
    return "\n".join(lines)


def compose_claim_review(strategy: MessageStrategy, message: Message) -> ClaimReview:
    """Bind the primary path to the reviewed materials, including non-winning alternatives."""
    route = message.routes[0] if message.routes else None
    point = message.point
    audience_ids = tuple(route.local_audiences or [a.local for a in route.audiences]) if route else ()
    refs = [q.evidence_id for q in point.quotes]
    if route:
        refs.extend(ref for a in route.audiences for ref in a.source_ids)
    ids = tuple(dict.fromkeys(refs))
    copy = message_copy(message) if route and route.has_context and message.action in ("lead", "support") else None
    fields = dict(product_node=strategy.product.node, point_node=point.node,
                  need_node=route.need_node if route else None, criterion_node=route.criterion_node if route else None,
                  audience_ids=audience_ids, scene_nodes=tuple(s.node for s in route.scenes) if route else (),
                  source_ids=ids, suggestion=copy, limits=_limits(message))
    # Values in this projection are text, booleans or small integer positions. Raw numeric
    # parameter values stay in their original typed record, never normalized by a JS consumer.
    row = message.model_dump(mode="json")
    row["point"]["specifications"] = [[s.material.evidence_id, s.caution] for s in point.specifications]
    # A live Scope may also carry period/algorithm. Only ProductScope fields
    # survive the declared MCP result schema and can be verified by the client.
    scope = strategy.scope.model_dump(mode="json", include=set(ProductScope.model_fields))
    identity = [strategy.version, scope, strategy.product.model_dump(exclude={"facts"}),
                strategy.focus_need, strategy.message_focus.model_dump(), strategy.selection, fields, row,
                [strategy.sources[key].model_dump() for key in ids], review_message(message)]
    return ClaimReview(**fields, binding=canonical_hash(identity))


def selected_claim(strategy: MessageStrategy, *, expected: str | None = None) -> ClaimReview | None:
    """Recheck a same-version handoff. A withdrawn claim must never silently become another lead."""
    if strategy.selection != "selected":
        require(expected is None, "原主张已撤下，请重新选取")
        return None
    require(strategy.status == "draft" and strategy.message_focus and strategy.messages and strategy.reviews,
            "缺少卖点选择依据")
    message = strategy.messages[0]
    require(message.action == "lead" and message.routes and message.routes[0].has_context and message.point.quotes
            and (strategy.focus_need is None or message.routes[0].need_number == strategy.focus_need)
            and _basis(message.routes[0], message.point) == "available"
            and _target_route(message.routes[0], strategy.message_focus, message.point) == message.routes[0],
            "选定路径与要求不符")
    claim = strategy.reviews[0]
    require(all(key in strategy.sources for key in claim.source_ids), "原主张出处已撤下")
    _check_sources((message.point,), strategy.sources)
    require(claim == compose_claim_review(strategy, message) and (expected is None or expected == claim.binding),
            "原主张路径、版本或依据已变化，请重新选取")
    return claim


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
