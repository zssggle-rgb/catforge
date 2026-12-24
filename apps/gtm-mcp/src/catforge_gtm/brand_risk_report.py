"""BA-02 ranks on the complete population and cites the same rows on every page."""

from pydantic import model_serializer

from .brand_risk import BrandRisk, RiskSignal
from .brief import Presentation, Writer, answer
from .catalog import Text
from .categories import RoutingError
from .environment_changes import difference
from .operating_review import OperatingReview


class BrandRiskPage(BrandRisk):
    operating_review: OperatingReview | None = None
    summary: Text
    offset: int
    limit: int
    signal_count: int
    next_offset: int | None
    priority_signals: tuple[RiskSignal, ...]
    limitations: tuple[Text, ...]

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        # Preserve standalone analysis IDs and original follow-up references.
        data = handler(self)
        if self.operating_review is None:
            data.pop("operating_review", None)
        return data


class BrandRiskReport(BrandRiskPage, Presentation):
    pass


def _num(value, suffix="元", signed=False):
    if value is None:
        return "未知"
    if 0 < abs(value) < 0.005:
        return ("减少" if value < 0 else "增加" if signed else "") + "不足0.01" + suffix
    return (f"{value:+,.2f}" if signed else f"{value:,.2f}") + suffix


def _names(names):
    return "、".join(names[:2]) + (f"等{len(names)}款" if len(names) > 2 else "")


def _contribution(c):
    if not c.matched_skus:
        return "没有两期量额齐报的品牌款，正负增量和依赖程度均未知。先核在售与缺报。"
    note = (f"{c.matched_skus}款齐报，销量变化{_num(c.net_units, '台', True)}，销额变化{_num(c.net_revenue, signed=True)}。"
            f"增额合计{_num(c.gross_growth)}，减额合计{_num(c.gross_decline)}。")
    if c.net_units * c.net_revenue < 0:
        note += "量额反向，先核结构和成交均价。"
    if c.reporting_conflict:
        note += "观察与同款方向相反，先核报送覆盖。"
    if c.growth_count:
        tied = len(c.growth_leaders) > 1
        note += (f"{c.growth_count}款增额，{_names(c.growth_leaders)}"
                 f"{'并列首位，各' if tied else ''}占正向增量{_num(c.largest_growth_share_pct, '%')}，"
                 f"前三款合计{_num(c.top_three_growth_share_pct, '%')}。"
                 f"移去{'任一并列' if tied else ''}首款的增量后净变{_num(c.after_one_leader, signed=True)}。")
        if c.half_or_more:
            note += "首款贡献至少一半，需核依赖。"
        if c.turns_nonpositive:
            note += "净增转为非正，优先核该款的可售与持续性。"
    else:
        note += "没有正向增量，首款占比未知。"
    if c.decline_count:
        fraction = c.decline_contributors[0].share_of_gross_pct
        note += (f"减额首位{_names(c.decline_leaders)}"
                 f"{'并列，各' if len(c.decline_leaders) > 1 else ''}占负向增量{_num(fraction, '%')}，"
                 f"前三款合计{_num(c.top_three_decline_share_pct, '%')}。")
    return note


def _group(d):
    prefix = {"market": "基础市场", "battlefield": "战场", "need": "需求关联货品"}[d.kind]
    return prefix + (d.market_name + "·" if d.market_name else "") + d.label


def _capture(d):
    if d.capture == "short_only":
        return "只有末周对前一周双升，长窗未确认。"
    if d.capture == "none":
        return ""
    verdict = {"captured": "品牌销额增加且份额未降，已观察到承接",
               "lagging": "品牌份额下降，未同步跟上",
               "unknown": "品牌承接证据不足"}[d.capture]
    return (f"组额和结构双升，占所选市场比重提高{_num(d.weight_delta_pp, '个百分点')}。"
            f"{verdict}。")


def _decision(d):
    cohort = d.matched
    before, now = cohort.periods
    text = (f"{_group(d)}。两期齐报{cohort.market_skus}款，品牌{cohort.brand_skus}款，其中本品{cohort.own_skus}款。"
            f"组内销量变化{_num(difference(now.market_units, before.market_units), '台', True)}，"
            f"组额变化{_num(d.group_delta, signed=True)}。")
    if cohort.brand_skus:
        text += (f"品牌销量变化{_num(difference(now.brand_units, before.brand_units), '台', True)}，"
                 f"销额变化{_num(difference(now.brand_revenue, before.brand_revenue), signed=True)}，"
                 f"销额份额由{_num(before.share_pct, '%')}至{_num(now.share_pct, '%')}。")
    else:
        text += "缺品牌齐报款，承接未知。"
    if d.biggest_declines:
        lead = d.biggest_declines[0]
        tied = "并列，每款" if len(d.biggest_declines) > 1 else ""
        text += (f"组内减额首位{_names([r.model for r in d.biggest_declines])}{tied}"
                 f"少{_num(lead.previous - lead.current)}。")
        if any(not r.own for r in d.biggest_declines):
            text += "首位含非本品。"
    if d.three and d.urgency != "none":
        path = "、".join(_num(p.share_pct, "%") for p in d.three.periods)
        text += f"三期同组{d.three.market_skus}款，品牌{d.three.brand_skus}款，份额依次为{path}。"
    if d.exposure_cny is not None:
        text += (f"三期同组连续下降。本期组额{_num(d.three.periods[-1].market_revenue)}，"
                 f"按上期份额折算相差{_num(d.exposure_cny)}，仅作排查参照。")
        if now.share_pct is None or before.share_pct is None or now.share_pct >= before.share_pct:
            text += "两期名单未确认下降。"
        sensitive = [t.model for t in d.exclusions if t.still_declining is False]
        missing = [t.model for t in d.exclusions if t.still_declining is None]
        if sensitive:
            text += f"逐一移去{_names(sensitive)}后趋势消失。"
        if missing:
            text += f"移去{_names(missing)}后基数不足。"
        if not missing and not sensitive:
            text += f"逐一移去销额首款{_names([t.model for t in d.exclusions])}后仍下降。"
    elif d.urgency == "watch":
        text += "只有两期下降可核，连续性待证。"
    elif d.urgency == "recovered":
        text += "三期固定名单先降后升，转跟踪。"
    if d.latest_share_change_pp is not None and d.latest_share_change_pp > 0 and d.urgency != "none":
        text += f"两期共同名单末周份额较上周回升{_num(d.latest_share_change_pp, '个百分点')}。"
    if d.reporting_conflict or d.short_conflict:
        text += "组内观察与齐报方向冲突。" if d.reporting_conflict else ""
        text += "共同名单短窗与长窗反向。" if d.short_conflict else ""
    if cohort.brand_skus and not cohort.own_skus:
        text += "可比品牌款均非本品，只作观察。"
    return text + _capture(d) + d.next_check


def _summary(data):
    parts = []
    for review, c in zip(data.reviews, data.concentration, strict=True):
        risk = data.decisions[review.risk] if review.risk is not None else None
        if c.reporting_conflict:
            text = "先核报送，观察与同款方向相反"
        elif risk:
            action = {"check_sample": "先核样本与反证", "persistent": "先查持续失份额", "sensitive": "先核首款影响",
                      "watch": "跟踪两期下降", "recovered": "复核份额恢复"}[risk.urgency]
            text = action + "的" + _group(risk)
        elif not c.matched_skus:
            text = "先补品牌齐报样本"
        elif review.opportunity is not None:
            text = "先核增长线索" + _group(data.decisions[review.opportunity])
        else:
            text = "当前未确认持续失份额或双升组"
        if c.turns_nonpositive:
            text += "，并查首款依赖"
        parts.append(c.channel + text)
    return f"{data.brand_name}在{data.market_name or data.scope.category_code}有{data.brand_members}款授权机型，" + "。".join(parts) + "。"


def _findings(writer, data, i):
    review, c = data.reviews[i], data.concentration[i]
    refs = [writer.add(c.channel + "增长依赖", _contribution(c), f"/concentration/{i}", "BA-01 同款正负贡献",
                       "conditional" if c.matched_skus else "coverage")]
    for index, label in ((review.risk, "风险与反证"), (review.opportunity, "增长与承接")):
        if index is not None:
            text, path = _decision(data.decisions[index]), f"/decisions/{index}"
        else:
            path = f"/reviews/{i}"
            text = ("尚无可核的连续或两期失份额线索。" if label == "风险与反证" else
                    ("除已列风险组外，" if review.risk is not None else "") + "暂无其他可核的双升线索。")
            if review.missing_brand_groups:
                text += f"有{review.missing_brand_groups}组缺可比品牌款，先核覆盖。"
        if label == "增长与承接" and review.overlap_skus:
            text += f"与前项重叠{review.overlap_skus}款，不能相加。"
        refs.append(writer.add(c.channel + label, text, path, "同窗份额与 BA-03 同款环境",
                               "coverage" if index is None else "conditional"))
    return refs


def brand_risk_report(data: BrandRisk, query, review: OperatingReview | None = None):
    if query.offset and query.offset >= len(data.signals):
        raise RoutingError("该页超出品牌经营风险与机会范围。")
    stop = query.offset + query.limit
    priority = tuple(data.signals[i] for r in data.reviews for i in (r.risk, r.opportunity) if i is not None)
    writer = Writer()
    if not data.earlier_window:
        writer.gaps.append("缺少相邻的第三个完整窗口，不判断持续失份额。")
    writer.gaps.append("缺跨品类分母与渠道可加证据，依赖只按渠道内同方向增量判断，不能跨渠道合计。")
    writer.gaps.append("市场、战场与需求组可能交叠。关联成交不能证明偏好或动作效果，移除增量不代表停售。")
    page = BrandRiskPage(**data.model_dump(exclude={"signals"}), summary=_summary(data), signal_count=len(data.signals),
                         signals=data.signals[query.offset:stop], next_offset=stop if stop < len(data.signals) else None,
                         offset=query.offset, limit=query.limit, priority_signals=priority, limitations=writer.gaps,
                         operating_review=review)
    refs = [_findings(writer, page, i) for i in range(len(page.reviews))]
    writer.add("授权范围", f"市场共{page.market_members}款，品牌{page.brand_members}款，其中本品{page.brand_own_members}款。",
               "/brand_members", "BA-01 事实主品牌授权范围", "coverage")
    if review:
        for i, check in enumerate(review.checks):
            writer.add(check.channel + "首查与改判", check.detail, f"/operating_review/checks/{i}",
                       "同组品牌款与环境账", "conditional" if check.reason != "coverage" else "coverage")
    base = next((i for i, c in enumerate(page.concentration) if c.matched_skus), 0)
    channel = page.concentration[base].channel
    questions = ("移去首款增量还增长吗？", "怎样核对持续失份额与反证？", "哪些增长值得核实承接？")
    qa = tuple(answer(channel + q, writer.findings[base * 3 + i].detail, refs[base][i])
               for i, q in enumerate(questions))
    periods = "，".join("、".join(p) or "缺失" for p in (page.earlier_window, page.windows.previous, page.windows.current))
    return BrandRiskReport(**page.model_dump(), **writer.finish(
        page, f"{data.brand_name}品牌经营风险与机会",
        f"从早到晚的三个窗口为{periods}。来源为授权主品牌齐报周账与同版市场、战场和需求关联名单。",
        "先核报送与恢复，再按同组份额差额复查主力款和增长线索。", qa, query))
