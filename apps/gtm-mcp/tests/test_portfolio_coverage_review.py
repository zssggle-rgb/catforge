"""PI-03 scenarios from the same synthetic catalog as PR-04 and BA-04."""

import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.portfolio_coverage_review import (
    Coverage, PortfolioTrial, _actions, hypothetical_replacement, rank_actions, review_coverage,
)
from catforge_gtm.portfolio_plan import build_portfolio_plan, read_plan_sources
from catforge_gtm.product_layout import _overlaps
from test_layout_findings import bundle, linked, sized, snap, valued  # noqa: F401
from test_position_comparison import rename
from test_retail import period
from test_transport import client


@pytest.fixture
def store(linked):
    weeks = tuple(f"26W{i:02d}" for i in range(1, 9))
    for sku, model in (("A", "XY-505A"), ("B", "XY-600B")):
        rename(linked, sku, model)
    for sku, units, price in (("A", 30, 100), ("B", 20, 90), ("X", 40, 125)):
        linked.catalog.retail[sku] = tuple(period(sku, w, q, q * price, "专业电商")
                                            for w, q in zip(weeks, [40] * 4 + [units] * 4, strict=True))
    return replace(linked, market_bands=linked.market_bands.model_copy(update={"channels": ("专业电商",)}),
                   weekly_edition=linked.weekly_edition.model_copy(update={"weeks": weeks}))


def request(store, **changes):
    args = dict(category_code="REFRIGERATOR", version=store.version, view="portfolio_plan", channel="专业电商",
                weeks=4, brand="样牌")
    return args | changes


def get(store, **changes):
    return get_market_size({"REFRIGERATOR": store}, SizingRequest(**request(store, **changes)))


def sources(store):
    study = read_market_study(store, SizingFilter(weeks=4))
    return study, read_plan_sources(store, study, market=None, channel="专业电商", brand="样牌")


def test_brand_selection_uses_independent_basis_and_real_question_proofs(store):
    result = get(store)
    plan, review = result.portfolio_plan, result.coverage_review
    assert review.contribution_analysis_id == get(store, view="portfolio", portfolio_focus="overview").analysis_id
    assert review.comparable_bands and review.eligible_skus == ("A",)
    assert {c.kind for c in review.coverage} >= {"band", "combination", "scene"}
    first = next(a for a in review.actions if a.removed[0].sku == "A")
    assert first.status == "protect" and first.exposed_revenue == 12000
    assert first.comparable_decrease == 4000 and first.lost
    assert plan.layout_week == "26W08" and plan.price_period == "26W02"
    assert all(m.identity.brand == "样牌" for m in plan.roles)
    assert review.own_count == 2 and plan.business.windows.current == review.windows.current
    assert set(review.windows.current).isdisjoint(review.windows.previous)
    store.catalog.products["A"] = store.catalog.products["A"].model_copy(update={"brand": "乙牌"})
    only = get(store, market="厨房")
    assert [r.identity.sku for r in only.portfolio_plan.roles] == ["B"]
    assert only.coverage_review.own_count == 2
    assert any(g.direction == "coordinate" and g.other_own[0].sku == "A" for g in only.coverage_review.opportunities)
    with pytest.raises(ValueError):
        get(store, portfolio_trial={"remove_skus": ["A", "B"]})


@pytest.mark.parametrize("basis", [None, "25W52"])
def test_no_comparable_partition_keeps_own_contribution_without_claiming_zero_loss(store, basis):
    bands = store.market_bands.model_copy(update={"period": basis}) if basis else None
    data = get(replace(store, market_bands=bands))
    review = data.coverage_review
    assert not review.comparable_bands and not review.opportunities and not review.coverage
    assert all(a.status == "unavailable" and a.lost is None for a in review.actions)
    assert "暂不能确认撤款" in data.summary and review.contribution_analysis_id in data.report.findings[1].detail
    assert all(r.role == "verify" for r in data.portfolio_plan.roles)


def test_action_uses_whole_roster_and_never_credits_hypothetical_new_supply(store):
    _, source = sources(store)
    a, b = sorted(source.plan.roles, key=lambda m: m.identity.sku)
    third = a.model_copy(update={"identity": a.identity.model_copy(update={"sku": "C", "model": "XY-700C"})})
    plan = source.plan.model_copy(update={"roles": (a, b, third)})

    def cell(label, skus, band="高"):
        return Coverage(kind="combination", market="厨房", band=band, value="v", need=label, label=label, skus=skus)

    index = (cell("开门", ["A", "C"]), cell("齐平", ["A", "B"]), cell("开门", ["B"], band="低"))
    singles = list(_actions(plan, index, None, True))
    assert not singles[0].lost and singles[0].retained[0].skus == ("C",)
    assert not singles[2].lost
    joint, = _actions(plan, index, ("A", "C"), True)
    assert joint.lost == (0,) and joint.retained[0].skus == ("B",)
    assert joint.other_bands[0].skus == ("B",) and not joint.after_assumed_transfer
    assert joint.replacement_requirements == joint.lost and joint.exposed_revenue == 24000
    assert hypothetical_replacement((0, 1), frozenset({0})) == (1,)
    assert rank_actions(plan, index, singles)[0].status == "protect"


def test_co_leaders_missing_baselines_and_one_week_decline(store):
    study, source = sources(store)
    layout = source.layout
    a, b = layout.members["A"], layout.members["B"]
    positions = {**layout.members, "B": b.model_copy(update={"band": a.band, "pairs": a.pairs})}
    overlaps = tuple(_overlaps(positions, {(a.market, a.band): ["A", "B"]}))
    layout = layout.model_copy(update={"members": positions, "overlaps": overlaps})
    business = source.plan.business
    page, = business.channels
    items = [r.model_copy(update={"current": r.current.model_copy(update={"units": Decimal(120)})})
             for r in page.products]
    business = business.model_copy(update={"channels": (page.model_copy(update={"products": tuple(items)}),)})
    tied = build_portfolio_plan(study, layout, business, source.strength, channel="专业电商", brand="样牌")
    assert all(r.role == "core_sales_candidate" and "并列" in r.reasoning for r in tied.roles)
    assert tied.replacement_reviews
    assert not get(store, weeks=1).portfolio_plan.replacement_reviews
    store.catalog.retail["A"] = store.catalog.retail["A"][1:]
    assert not get(store).coverage_review.eligible_skus
    store.catalog.retail["A"] = tuple(period("A", w, 0, 0, "专业电商") if i < 4 else
                                      period("A", w, 30, 3000, "专业电商")
                                      for i, w in enumerate(store.weekly_edition.weeks))
    action = next(a for a in get(store).coverage_review.actions if a.removed[0].sku == "A")
    assert action.comparable_decrease == 0 and not action.overlap_reviews


def test_bad_scope_member_price_or_node_and_unauthorized_trial_are_rejected(store):
    study, source = sources(store)
    with pytest.raises(ValueError):
        build_portfolio_plan(study, source.layout, source.plan.business, source.strength, channel="专业电商")
    for skus in ([], ["A"], ["A", "A"]):
        with pytest.raises(ValueError):
            PortfolioTrial(remove_skus=skus)
    args = request(store, portfolio_trial={"remove_skus": ["A", "B"]})
    for change in [dict(version=None), dict(week="26W08"), dict(view="portfolio"), dict(weeks=1), dict(offset=1)]:
        with pytest.raises(ValueError):
            SizingRequest(**(args | change))
    member = source.layout.members["A"]
    for update in ({"band": "低"}, {"price_evidence": "stale"},
                   {"pairs": (member.pairs[0].model_copy(update={"question_nodes": ("wrong",)}),)}):
        members = {**source.layout.members, "A": member.model_copy(update=update)}
        with pytest.raises(ValueError):
            review_coverage(study, replace(source, layout=source.layout.model_copy(update={"members": members})), "id")
    with pytest.raises(ValueError):
        get(store, portfolio_trial={"remove_skus": ["A", "X"]})


async def receipt(session, args):
    result = await session.call_tool(cli.MARKET_SIZE.name, args)
    assert not result.isError, result.content
    return result.structuredContent


def test_sdk_schema_joint_action_and_follow_ups(store):
    async def run():
        async with client(cli.application(store, "fixture")) as session:
            for args in (request(store), request(store, portfolio_trial={"remove_skus": ["B", "A"]})):
                validate(args, cli.MARKET_SIZE.inputSchema)
                result = await receipt(session, args)
                validate(result, cli.MARKET_SIZE.outputSchema)
                review = result["coverage_review"]
                assert len(review["actions"]) == (1 if args.get("portfolio_trial") else 2)
                if review["remove_skus"]:
                    row, = review["actions"]
                    assert [m["sku"] for m in row["removed"]] == ["B", "A"]
                    assert Decimal(row["exposed_revenue"]) == 19200
                for question in result["follow_ups"]:
                    follow = dict(question=question["question"], analysis_id=result["analysis_id"])
                    assert (await receipt(session, dict(args, follow_up=follow)))["reply"] == question

    asyncio.run(run())
