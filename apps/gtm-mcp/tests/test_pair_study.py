"""End to end on synthetic CR-06, then targeted changes to typed observations."""
from dataclasses import replace

import pytest

from catforge_gtm.catalog import Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.expert_dispatch import CategoryPair, dispatch
from catforge_gtm.pair_study import build
from catforge_gtm.products import PairRequest, compare
from test_knowledge import bundle  # noqa: F401
from test_market import snap  # noqa: F401
from test_market_size import sized  # noqa: F401


@pytest.fixture
def weekly(sized):
    weeks = tuple(f"26W{n:02d}" for n in range(1, 27))
    s = replace(sized, weekly_edition=sized.weekly_edition.model_copy(update={"weeks": weeks}))
    for sku, previous, current in (("A", (8, 100), (4, 110)), ("B", (1, 50), (1, 50)),
                                   ("X", (5, 105), (3, 90))):
        rows = []
        for i, week in enumerate(weeks):
            qty, price = previous if i < 22 else current
            rows.append(Weekly(sku=sku, week=week, channel="电商", quantity=qty, amount=price*qty,
                               source="fixture", evidence_id=f"{sku}-{week}"))
        s.catalog.retail[sku] = tuple(rows)
    return s


def report(s):
    return compare(s, PairRequest(own="A", competitor="X", channel="电商", view="competitive_comparison"))


def answer(data, prompt):
    return " ".join(s.label + s.body for s in build(data, prompt).sections)


def sizes(data, left, right):
    def side(row, claim):
        placement = row.questions[0]
        path = placement.question.paths[0].model_copy(update={"response": claim, "quote": claim})
        q = placement.question.model_copy(update={"paths": (path,)})
        return row.model_copy(update={"questions": (placement.model_copy(update={"question": q}),)})

    a, b = data.comparison.left, data.comparison.right
    compare = data.comparison.model_copy(update={"left": side(a, left), "right": side(b, right)})
    return data.model_copy(update={"comparison": compare})


def test_complete_dual_request_and_bound_follow_up(weekly):
    data = {"REFRIGERATOR": weekly}
    q = dict(own="A", competitor="X", view="competitive_comparison", prompt="怎么选，谁卖得更好？",
             compact=True, plan=True, with_evidence=True)
    result = dispatch(data, CategoryPair(**q))
    assert result.question_id == "CR-06" and result.subjects == ("A型-1", "X型-1")
    assert result.focus == "comparison" and "用电成本" in result.manager_report
    assert "CR1" not in result.manager_report and "降幅更大" in result.manager_report
    assert "16台" in result.manager_report and "12台" in result.manager_report
    assert "-50.00%" in result.manager_report and "-40.00%" in result.manager_report
    assert "20.00元" in result.manager_report and result.record["channels"]
    first = result.follow_ups[0]
    q.update(version=result.version, follow_up=dict(analysis_id=result.analysis_id, question=first.question))
    assert dispatch(data, CategoryPair(**q)).reply == first
    with pytest.raises(RoutingError):
        dispatch(data, CategoryPair(**{**q, "prompt": "两款价差如何？"}))


def test_cabinet_conditions_never_compare_different_axes(weekly):
    data = sizes(report(weekly), "760mm宽三侧无缝", "69厘米黄金宽度")
    same = answer(data, "怎么选")
    assert "窄7 cm" in same and "销量" not in same
    limited = answer(data, "柜位宽75厘米，能不能装下？")
    assert "超出1 cm" in limited and "余6 cm" in limited and "开门" in limited
    exact = answer(data, "机身宽不能超过690 mm")
    assert "上限69 cm" in exact and "刚好达到上限" in exact
    depth = sizes(data, "65cm机身深度", "65cm宽")
    assert "无法按同一方向" in answer(depth, "哪款宽")
    assert "标称尺寸待核" in answer(depth, "机身深度最多67厘米")
    assert "两款标称机身宽均为" in answer(sizes(data, "600mm宽", "60cm宽"), "比宽度")
    assert "预算" in answer(data, "预算200元能否买到")
    assert "待核" in answer(sizes(data, "750mm厚盖板", "60cm宽抽屉"), "机身宽最多75cm")


def test_sales_or_price_or_share_only(weekly):
    data = report(weekly)
    price = answer(data, "两款价差怎么变化")
    assert "从便宜5.00元到贵20.00元" in price and "销量" not in price
    assert "实测" not in price
    current = answer(data, "两款的份额")
    assert "当期观察" in current and "固定3款" in current
    assert "57.14%→50.00%" in current and "37.50%" in current
    long = answer(data, "长期份额")
    assert "不能代替十三周" in long and "固定3款" not in long
    assert "近十三周" in answer(data, "长期销量")
    assert "本次没有" in answer(data, "只看平台电商的销售额")
    assert "近四周" not in answer(data, "专业电商的销量")


def test_missing_period_zero_base_and_bounds(weekly):
    rows = weekly.catalog.retail["X"]
    weekly.catalog.retail["X"] = rows[:-1]
    partial = report(weekly)
    assert "缺完整销量对照" in answer(partial, "谁卖得更多")
    assert "不能判断价差" in answer(partial, "价格差异")
    assert "无法比较份额" in answer(partial, "份额")
    weekly.catalog.retail["X"] = tuple(r.model_copy(update={"quantity": 0, "amount": 0}) for r in rows[:-4]) + rows[-4:]
    zero = report(weekly)
    assert "基期销量为零" in answer(zero, "成长表现")
    assert "缺上期可比均价" in answer(zero, "均价")
    weekly.catalog.retail["X"] = rows[-4:]
    assert "缺完整固定样本" in answer(report(weekly), "份额")
    row = zero.channels["电商"]
    old = row.recent.competitor.model_copy(update={"current": row.recent.competitor.previous})
    invalid = row.model_copy(update={"recent": row.recent.model_copy(update={"competitor": old})})
    data = zero.model_copy(update={"channels": {"电商": invalid}})
    assert "统计窗口不一致" in answer(data, "销量和增长")


def test_unmatched_axis_never_implies_lack_of_capability(weekly):
    data = report(weekly)
    row = data.comparison.rows[0].model_copy(update={"right": None, "basis": "no_counterpart"})
    pair = data.comparison.model_copy(update={"rows": (row,)})
    missing = data.model_copy(update={"comparison": pair})
    assert "不能据此认定" in answer(missing, "谁更节能")
    assert "未见可核对" in answer(missing, "保湿效果怎样")
    assert "不能据此判断" in answer(missing, "是否有保修")
