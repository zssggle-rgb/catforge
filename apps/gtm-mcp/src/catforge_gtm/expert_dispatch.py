"""Shared SKU resolution for the existing four product entry points."""
from pydantic import Field, model_validator

from .categories import CategoryInput, RoutingError, select
from .competition_brief import competition_delivery, preview
from .identity import Selection, resolve
from .impact_report import ImpactRequest, explain_impact
from .manager_brief import delivery
from .products import PairRequest, PerformanceRequest, compare, performance
from .profile import ProfileRequest, get_sku_profile


class CategoryImpact(ImpactRequest, CategoryInput):
    compact: bool = Field(False, strict=True, description="智能体传 true。多款返回候选，不擅自选款。")


class CategoryPerformance(PerformanceRequest, CategoryInput):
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
    query = resolve(snapshots, request)
    if isinstance(query, Selection):
        if request.follow_up:
            raise RoutingError("追问必须指定原机型、版本和分析编号。")
        if isinstance(request, CategoryImpact):
            return preview(snapshots, query, request)
        return query
    compact = query.compact
    if isinstance(query, CategoryProfile):
        original = ProfileRequest.model_validate(query.model_dump(exclude={"compact"}))
        data = get_sku_profile(snapshots, original)
    else:
        snap = select(snapshots, query)
        args = query.model_dump(exclude={"category_code", "compact"})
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
