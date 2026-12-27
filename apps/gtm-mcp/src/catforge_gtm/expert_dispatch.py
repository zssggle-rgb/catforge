"""Shared SKU resolution for the existing four product entry points."""
import re

from pydantic import Field, model_validator

from .categories import CategoryInput, RoutingError, query_access, select
from .competition_brief import competition_delivery, preview
from .identity import Selection, candidates, resolve, role_bound_models
from .impact_report import ImpactRequest, explain_impact
from .manager_brief import delivery
from .manager_decision import Focus, make_decision, unique
from .catalog import Record, Text
from .products import PairRequest, PerformanceRequest, compare, performance
from .profile import ProfileRequest, get_sku_profile
from .research import present


class DecisionOptions(Record):
    focus: Focus | None = Field(None, description="专家简报1.3。复盘review、恢复recovery、实际降额revenue、销量units、经验learning、价差prices、店铺offers、竞争冲击impact")
    plan: bool = Field(False, strict=True, description="仅受控智能体传true，返回可选组织方案")
    with_evidence: bool = Field(False, strict=True, description="按同版原参数读取完整发现和证据")


class ResearchOptions(Record):
    prompt: Text | None = Field(None, max_length=1800, description="经理研究简报，原样传用户本轮问题，保留条件和单位")
    plan: bool = Field(False, strict=True, description="受控智能体传true，按原问组织研究")
    with_evidence: bool = Field(False, strict=True, description="沿用原问题和版本取得可回查的完整研究")


class CategoryImpact(ImpactRequest, CategoryInput, DecisionOptions, ResearchOptions):
    compact: bool = Field(False, strict=True, description="智能体传 true。多款返回候选，不擅自选款。")
    trade_channel: Text | None = Field(None, max_length=128, description="专家简报指定成交渠道")

    @model_validator(mode="before")
    @classmethod
    def one_explicit_pair(cls, value):
        # Some callers use the same two fields as compare_products. Narrow only.
        if (isinstance(value, dict) and (value.get("focus") or (value.get("prompt") and value.get("plan")))
                and value.get("competitor")
                and value.get("own") and value.get("own_skus") is None):
            return {**value, "own": None, "own_skus": [value["own"]]}
        return value


class CategoryPerformance(PerformanceRequest, CategoryInput, DecisionOptions):
    other_own: tuple[Text, ...] = Field((), max_length=5, description="多款复盘时其余我品的完整型号，勿重复 own")
    reference_model: Text | None = Field(None, max_length=256, description="价格对照时指定的授权竞品型号")

    @model_validator(mode="before")
    @classmethod
    def brief_default(cls, value):
        if isinstance(value, dict) and value.get("compact") is True and value.get("view", "overview") == "overview":
            return {**value, "view": "business_performance"}
        return value


class CategoryPair(PairRequest, CategoryInput, ResearchOptions):
    compact: bool = Field(False, strict=True, description="双品经营比较时传 true，返回可直接展示的简报。")


class CategoryProfile(ProfileRequest, ResearchOptions):
    compact: bool = Field(False, strict=True, description="产品定义或消费者需求画像传 true，返回简报。")


def _research_question(q):
    if not isinstance(q, ResearchOptions):
        return None
    if isinstance(q, CategoryImpact) and (q.focus or q.view == "dynamics"):
        if q.prompt and not q.focus:
            raise RoutingError("动态研究需提供 impact 或 prices。")
        return None
    if not (q.prompt or q.plan or q.with_evidence):
        return None
    if not q.prompt or not q.compact or q.ai:
        raise RoutingError("研究简报需要 compact=true 和完整原问 prompt，不启用自由改写。")
    if isinstance(q, CategoryPair) and q.view in ("overview", "competitive_comparison"):
        return "CR-06"
    if isinstance(q, CategoryImpact) and (not q.trade_channel or (
            q.trade_channel in ("专业电商", "平台电商") and q.trade_channel in q.prompt)):
        return "CR-05"
    if isinstance(q, CategoryProfile) and q.profile_type in ("product_definition", "consumer_demand"):
        # A single-SKU profile cannot supply a list of competing products. Tell
        # the agent what to reread, without picking a model or changing the scope.
        current = q.prompt.rsplit("本次问题为「", 1)[-1]
        if q.plan and re.search(r"(?:哪些|哪几款|哪个|哪款|什么)(?:直接|主要|其他|同类)?(?:竞品|竞争对手|对手)"
                                r"|(?:跟谁|和谁|哪些产品|哪些型号)(?:争顾客|竞争|争夺)", current):
            raise RoutingError("原问在找竞争对象。请读 catforge-competitor-relations，用 "
                               "analyze_new_competitor_impact 的 both 视图保留原问、渠道和选购条件。")
        if q.plan and q.profile_type == "product_definition" and re.search(
                r"(?:回应|解决|满足).{0,14}(?:需求|难题)|(?:哪些|什么)(?:家庭|客群|人群)", current):
            raise RoutingError("原问在查目标人群或需求。请读 catforge-consumer-demand，原问用 consumer_demand 重查。")
        return "PR-05" if q.profile_type == "product_definition" else "CI-04"
    raise RoutingError("当前视图不支持该研究简报。")


def _study(snapshots, q, question):
    # Keep the original study immutable. Versioned follow-ups refer to the new
    # presentation, not to the original study's default recommendations.
    args = q.model_dump(exclude={"compact", "prompt", "plan", "with_evidence", "follow_up",
                                 "trade_channel", "focus"})
    snap = select(snapshots, q)
    if question in ("PR-05", "CI-04"):
        from .profile_study import build
        data = get_sku_profile(snapshots, ProfileRequest.model_validate(args))
    else:
        args.pop("category_code", None)
        if question == "CR-06":
            from .pair_study import build
            args["view"] = "competitive_comparison"
            data = compare(snap, PairRequest.model_validate(args))
        else:
            from .relation_study import build
            if q.view in ("both", "auto"):
                args["view"] = "both" if snap.choices else "rankings"
            if q.own_skus:
                args["own_skus"] = [value if value in snap.catalog.grant.own else unique(snap, "own", value)
                                    for value in q.own_skus]
            if snap.category_pack:
                from .business_watch import relationship_brief
                return relationship_brief(snap, q.model_copy(update={"own_skus": args.get("own_skus")}))
            data = explain_impact(snap, ImpactRequest.model_validate(args))
    if snap.category_pack:
        from .category_reports import study
        return study(snap, data, q, question, build)
    return present(data, q, question, build)


def _relation_subject(snapshots, q):
    # The graph grant, never the brand name, identifies the role. Only repair
    # a unique exact model supplied by the user in a planned static study.
    if not q.plan or q.lookup != "model":
        return q
    if q.own_skus:
        group = role_bound_models(snapshots, q, [q.competitor, *q.own_skus])
        if group:
            peer, own = group
            return q.model_copy(update={"competitor": peer, "own_skus": own})
        return q
    value = q.own or q.competitor
    items = candidates(snapshots, "sku", value, q.lookup, q.category_code)
    if len(items) == 1 and items[0].model.casefold() in q.prompt.casefold():
        item = items[0]
        grant = snapshots[item.category_code].catalog.grant
        if (item.sku in grant.own) == (item.sku in grant.competitors):
            return q
        if item.sku in grant.own:
            return q.model_copy(update={"own": value, "competitor": None})
        if item.sku in grant.competitors:
            return q.model_copy(update={"competitor": value, "own": None})
    return q


def dispatch(snapshots, request):
    question = _research_question(request)
    if isinstance(request, CategoryImpact) and not request.focus and request.view != "dynamics":
        snapshots = query_access(snapshots)
    if question == "CR-05":
        request = _relation_subject(snapshots, request)
    if question == "CR-06":
        group = role_bound_models(snapshots, request, [request.competitor, request.own])
        if group:
            peer, own = group
            request = request.model_copy(update={"competitor": peer, "own": own[0]})
    if isinstance(request, CategoryImpact) and request.focus and request.competitor and request.own_skus:
        group = role_bound_models(snapshots, request, [request.competitor, *request.own_skus])
        if group:
            peer, own = group
            request = request.model_copy(update={"competitor": peer, "own_skus": own})
    if isinstance(request, CategoryPerformance) and request.focus == "prices" and request.reference_model:
        group = role_bound_models(snapshots, request, [request.reference_model, request.own, *request.other_own])
        if group:
            peer, own = group
            request = request.model_copy(update={"reference_model": peer, "own": own[0], "other_own": tuple(own[1:])})
    query = resolve(snapshots, request)
    if isinstance(query, Selection):
        if request.follow_up:
            raise RoutingError("追问必须指定原机型、版本和分析编号。")
        if request.compact and (question or request.plan):
            question = question or ("CR-07" if isinstance(request, CategoryImpact) else "BA-05")
            query = query.model_copy(update={
                "question_id": question, "requested": getattr(request, query.field),
                "manager_report": "找到多款型号。请回复序号选择要看的款式，将继续回答原问题。",
                "next_checks": ("建议核对完整型号，尤其是型号后缀。",),
            })
            if question != "CR-07":
                return query
        if isinstance(request, CategoryImpact):
            if request.focus and request.own_skus:
                snap = snapshots[query.options[0].category_code]
                keys = [unique(snap, "own", v) for v in request.own_skus]
                request = request.model_copy(update={"own_skus": keys})
            return preview(snapshots, query, request)
        return query
    if question:
        return _study(snapshots, query, question)
    compact = query.compact
    if isinstance(query, CategoryProfile):
        original = ProfileRequest.model_validate(query.model_dump(exclude={"compact", "plan", "prompt", "with_evidence"}))
        data = get_sku_profile(snapshots, original)
    else:
        snap = select(snapshots, query)
        excluded = {"category_code", "compact", "plan", "prompt", "with_evidence"}
        if isinstance(query, DecisionOptions):
            excluded |= {"focus", "with_evidence", "plan", "trade_channel", "other_own", "reference_model"}
            reverse = isinstance(query, CategoryImpact)
            if query.focus:
                if reverse and (not query.competitor or query.focus not in ("impact", "prices") or
                                query.view not in ("auto", "dynamics")):
                    raise RoutingError("竞争简报请指定竞品与 impact 或 prices。")
                if not reverse and (query.view not in ("business_performance", "overview") or
                                    query.focus == "impact" or query.sibling):
                    raise RoutingError("经营简报请用 business_performance，竞争冲击使用竞品工具。")
                return make_decision(snap, query, reverse)
            if (query.plan or query.with_evidence or getattr(query, "other_own", None) or
                    getattr(query, "reference_model", None) or getattr(query, "trade_channel", None)):
                raise RoutingError("专家简报需指定 focus。")
        args = query.model_dump(exclude=excluded)
        if isinstance(query, CategoryImpact):
            if compact and query.view == "auto" and snap.choices:
                args["view"] = "both"
            data = explain_impact(snap, ImpactRequest.model_validate(args))
            return competition_delivery(snap, data) if compact else data
        if isinstance(query, CategoryPerformance):
            if query.view == "diagnosis":
                args["compact"] = compact
            data = performance(snap, PerformanceRequest.model_validate(args))
            if query.view == "diagnosis":
                return data
        else:
            if compact and query.view == "overview":
                args["view"] = "competitive_comparison"
            data = compare(snap, PairRequest.model_validate(args))
    return delivery(data) if compact else data


def endpoint(tool, request, snapshots):
    return tool, request, lambda q: dispatch(snapshots, q)
