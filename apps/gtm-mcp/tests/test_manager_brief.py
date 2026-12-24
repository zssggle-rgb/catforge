"""Six autonomous workflows: scope, semantics, sparse observations and SDK continuations."""
import asyncio
from dataclasses import replace

from jsonschema import FormatChecker, validate
import pytest

from catforge_gtm import cli
from catforge_gtm.catalog import Selector, Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.competition_review import _reference
from catforge_gtm.expert_dispatch import CategoryImpact, CategoryPair, dispatch
from catforge_gtm.identity import Selection, resolve
from catforge_gtm.business_performance import read_business_performance
from catforge_gtm.retail import WeeklyEdition
from catforge_gtm.sample import sample
from test_choices import bundle as with_choices
from test_release import release
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def models(s):
    s.catalog.products["Y"] = s.catalog.products["X"].model_copy(update={"sku": "Y", "node": "sku-Y"})
    s.catalog.grant = s.catalog.grant.model_copy(update={"competitors": frozenset({"X", "Y"})})
    for sku, model in (("A", "BCD-405A"), ("B", "BCD-4050B"), ("X", "BCD-405X"), ("Y", "BCD-405Y")):
        if sku in s.catalog.products:
            s.catalog.products[sku] = s.catalog.products[sku].model_copy(update=dict(model=model, brand="样牌"))
    return {"REFRIGERATOR": s}


def test_qualified_names_roles_and_no_cross_category_guess():
    s = sample()
    m = models(s)
    q = CategoryPair(own="样牌 405L", competitor="样牌 BCD-405X", category_code="冰箱", compact=True)
    result = resolve(m, q)
    assert (result.own, result.competitor, result.lookup) == ("A", "X", "sku")
    impact = CategoryImpact(competitor="样牌405升", view="dynamics", compact=True)
    choices = resolve(m, impact)
    assert isinstance(choices, Selection)
    assert {o.sku for o in choices.options} == {"X", "Y"}
    assert "405A" not in choices.text()
    with pytest.raises(RoutingError):
        resolve(m, impact.model_copy(update={"version": "wrong"}))
    with pytest.raises(RoutingError):
        resolve(m, impact.model_copy(update={"competitor": "BCD-405A"}))
    with pytest.raises(RoutingError):
        resolve({"TV": s}, impact)
    s.catalog.grant = s.catalog.grant.model_copy(update={"competitors": frozenset({"X"})})
    assert resolve(m, impact).competitor == "X"


def series_snapshot(s):
    weeks = tuple(f"26W{i:02d}" for i in range(1, 9))
    s = replace(s, weekly_edition=s.weekly_edition.model_copy(update={"weeks": weeks}))
    for sku, values in (("A", [20]*4 + [6, 5, 4, 3]), ("B", [9]*8), ("X", [0]*4 + [3, 4, 5, 6])):
        s.catalog.retail[sku] = tuple(
            Weekly(sku=sku, week=week, channel="电商", quantity=qty, amount=qty * (100-i if sku == "X" else 100),
                   source="test", evidence_id=f"{sku}:{week}")
            for i, (week, qty) in enumerate(zip(weeks, values, strict=True)))
    return s


def test_fixed_sample_and_week_direction(sized):
    s = series_snapshot(sized)
    weeks = s.weekly_edition.weeks
    a, b = (read_business_performance(s, Selector(role=k, value=v)).channel_trends["电商"]
            for k, v in [("own", "A"), ("competitor", "X")])
    rows = {("市场", "电商", w): [s.catalog.retail[k][i] for k in ("A", "B", "X")]
            for i, w in enumerate(weeks)}
    index = ({"A": "市场", "X": "市场"}, {}, rows)
    bench = _reference(index, "电商", "A", "X", a, b, weeks)
    assert bench.count == 3 and bench.own_units.gap < 0 < bench.peer_units.gap
    assert b.recent.units_growth_pct is None
    rows["市场", "电商", weeks[-1]].pop()
    assert _reference(index, "电商", "A", "X", a, b, weeks) is None
    assert _reference(index, "电商", "A", "X", a, b, weeks[1:]) is None


def test_compact_views_and_continuations(sized):
    s = series_snapshot(sized)

    async def run():
        async with client(cli.application(s, "fixture")) as session:
            quick = await session.call_tool(cli.PERFORMANCE.name, dict(own="A", compact=True))
            assert quick.structuredContent["question_id"] == "BA-05"
            assert "26W08 3台" in quick.structuredContent["manager_report"]
            for tool, args, code in (
                (cli.PROFILE, dict(sku="A", category_code="refrigerator"), "PR-05"),
                (cli.PROFILE, dict(sku="A", profile_type="consumer_demand"), "CI-04"),
                (cli.PAIR, dict(own="A", competitor="X", view="competitive_comparison"), "CR-06"),
                (cli.PERFORMANCE, dict(own="A", view="business_performance"), "BA-05"),
            ):
                r = await session.call_tool(tool.name, dict(args, compact=True))
                assert not r.isError, r.content
                d = r.structuredContent
                validate(d, tool.outputSchema, format_checker=FormatChecker())
                assert d["question_id"] == code and d["manager_report"] == r.content[0].text
                assert d["method_version"] == "1.2" and d["next_checks"]
                assert all(line.startswith("建议") for line in d["next_checks"])
                if code in ("BA-05", "CR-06"):
                    assert "80台→18台" in d["manager_report"]
                full = (await session.call_tool(tool.name, args)).structuredContent
                assert d["analysis_id"] == full["analysis_id"]
                for q in d["follow_ups"]:
                    f = dict(analysis_id=d["analysis_id"], question=q["question"])
                    res = await session.call_tool(tool.name, dict(args, compact=True, version=d["version"], follow_up=f))
                    assert res.structuredContent["next_checks"] == []
                    assert res.structuredContent["reply"] == q and res.content[0].text == q["answer"]
    asyncio.run(run())


def test_impact_aliases_and_pressure(release):
    edition = WeeklyEdition(version="1"*64, weeks=["26W01"], release_sha256="2"*64,
                            weekly_sha256="3"*64, input_sha256="4"*64)
    s = series_snapshot(replace(with_choices(release, ranked=True), weekly_edition=edition))
    mapping = models(s)
    amb = CategoryImpact(competitor="样牌405", view="dynamics", compact=True)
    options = dispatch(mapping, amb)
    assert isinstance(options, Selection) and "不能自行选款" in options.text()
    assert "共2款候选" in options.text() and "去重关联2款我品" in options.text()
    assert "优先核查 电商" in options.text() and "不能排出哪款最低" in options.text()
    assert options.next_checks and "销量不合并" in options.manager_report
    assert "按型号对和渠道" in options.text()
    for which in ("both", "dynamics"):
        item = dispatch(mapping, CategoryImpact(competitor="样牌 BCD-405X", view=which, compact=True))
        brief = item.brief(item.original)
        assert "样牌 BCD-405X" in brief.text()
        assert "选购图两向已查" in brief.text() and "该竞品将1款我品列为备选" in brief.text()
        assert brief.next_checks and all(line.startswith("建议") for line in brief.next_checks)
        if which == "dynamics":
            assert "不能据此确认转单" in brief.text() and "量差" in brief.next_checks[0]
            assert "三周连续压力信号" in brief.text() and "26W08 我品减竞品" in brief.text()
            assert "竞品样牌 BCD-405X 销量" in brief.text()
            assert "0台→18台（基数不足）" in brief.text()


def test_legacy_rank_only_keeps_auto_and_limits_access():
    s = sample()
    mapping = models(s)
    item = dispatch(mapping, CategoryImpact(competitor="样牌 BCD-405X", compact=True))
    assert item.brief(item.original).question_id == "CR-05"
    s.catalog.grant = s.catalog.grant.model_copy(update={"evidence": False})
    with pytest.raises((RoutingError, ValueError, PermissionError)):
        dispatch(mapping, CategoryImpact(competitor="样牌405", compact=True, view="dynamics"))
    # A role reversal is a new query about our own product, never about X as an own SKU.
    mapping = models(sample())
    reverse = dispatch(mapping, CategoryImpact(competitor="样牌 BCD-405X", compact=True))
    assert "在样牌 BCD-405A的榜单" in reverse.brief(reverse.original).text()
    forward = dispatch(mapping, CategoryImpact(own="样牌 BCD-405A", view="rankings", compact=True))
    assert "在样牌 BCD-405A的榜单" in forward.brief(forward.original).text()
