"""Shared SKU resolution for the existing four product entry points."""
from pydantic import Field, model_validator

from .categories import CategoryInput, RoutingError, select
from .competition_brief import competition_delivery, preview
from .identity import Selection, resolve, role_bound_models
from .impact_report import ImpactRequest, explain_impact
from .manager_brief import delivery
from .manager_decision import Focus, make_decision, unique
from .catalog import Record, Text
from .products import PairRequest, PerformanceRequest, compare, performance
from .profile import ProfileRequest, get_sku_profile


class DecisionOptions(Record):
    focus: Focus | None = Field(None, description="专家简报1.3。复盘review、恢复recovery、实际降额revenue、销量units、经验learning、价差prices、店铺offers、竞争冲击impact")
    plan: bool = Field(False, strict=True, description="仅受控智能体传true，返回可选组织方案")
    with_evidence: bool = Field(False, strict=True, description="按同版原参数读取完整发现和证据")


class CategoryImpact(ImpactRequest, CategoryInput, DecisionOptions):
    compact: bool = Field(False, strict=True, description="智能体传 true。多款返回候选，不擅自选款。")
    trade_channel: Text | None = Field(None, max_length=128, description="专家简报指定成交渠道")

    @model_validator(mode="before")
    @classmethod
    def one_explicit_pair(cls, value):
        # Some callers use the same two fields as compare_products. Narrow only.
        if (isinstance(value, dict) and value.get("focus") and value.get("competitor")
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


class CategoryPair(PairRequest, CategoryInput):
    compact: bool = Field(False, strict=True, description="双品经营比较时传 true，返回可直接展示的简报。")


class CategoryProfile(ProfileRequest):
    compact: bool = Field(False, strict=True, description="产品定义或消费者需求画像传 true，返回简报。")


def dispatch(snapshots, request):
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
        if isinstance(request, CategoryImpact):
            if request.focus and request.own_skus:
                snap = snapshots[query.options[0].category_code]
                keys = [unique(snap, "own", v) for v in request.own_skus]
                request = request.model_copy(update={"own_skus": keys})
            return preview(snapshots, query, request)
        return query
    compact = query.compact
    if isinstance(query, CategoryProfile):
        original = ProfileRequest.model_validate(query.model_dump(exclude={"compact"}))
        data = get_sku_profile(snapshots, original)
    else:
        snap = select(snapshots, query)
        excluded = {"category_code", "compact"}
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
