"""MCP presentation of BA-04, with bounded SKU detail and complete group totals."""

from typing import Literal

from .brief import Presentation, Writer, answer
from .catalog import Digest, ProductScope, Record, Text, canonical_hash, require
from .categories import RoutingError
from .market_size import CoverageCounts, MarketSlice, Windows, market_members
from .portfolio import GroupContribution, Portfolio, PortfolioChannel, PortfolioMember
from .portfolio_contributions import ChannelLedger, MemberKey, PortfolioFocus, contribution_ledgers
from .retail import WeeklyEdition
from .review_scope import market_week


class PortfolioPage(PortfolioChannel):
    product_count: int
    next_offset: int | None


class PortfolioData(Record):
    scope: ProductScope
    version: Text
    method_version: Text
    weekly_edition: WeeklyEdition
    market_edition: Text
    band_basis: Text | None
    price_period: Text | None
    selection: MarketSlice
    windows: Windows
    summary: Text
    category_coverage: CoverageCounts
    market_coverage: CoverageCounts
    portfolio_coverage: CoverageCounts
    members: tuple[PortfolioMember, ...]
    channels: tuple[PortfolioPage, ...]


class PortfolioReport(PortfolioData, Presentation):
    pass


def _format(value):
    return "未知" if value is None else f"{value:,.2f}"


def portfolio_report(portfolio: Portfolio, query) -> PortfolioReport:
    channels = []
    shown = set()
    stop = query.offset + query.limit
    for channel in portfolio.channels:
        if query.offset and query.offset >= len(channel.products):
            raise RoutingError("该页超出产品组合范围。")
        products = channel.products[query.offset:stop]
        shown.update(row.sku for row in products)
        channels.append(PortfolioPage(
            **channel.model_dump(exclude={"products"}), products=products,
            product_count=len(channel.products), next_offset=stop if stop < len(channel.products) else None))
    scope = portfolio.portfolio_coverage.members
    summary = f"所选范围有 {scope} 款授权本品。单款及分组贡献按各渠道的两期可比机型核算。"
    data = PortfolioData(scope=portfolio.scope, version=portfolio.version, method_version=portfolio.method_version,
                         market_edition=portfolio.market_edition, band_basis=portfolio.band_basis,
                         price_period=portfolio.price_period, weekly_edition=portfolio.weekly_edition,
                         selection=portfolio.selection,
                         windows=portfolio.windows, summary=summary, category_coverage=portfolio.category_coverage,
                         market_coverage=portfolio.market_coverage, portfolio_coverage=portfolio.portfolio_coverage,
                         members=tuple(m for m in portfolio.members if m.sku in shown), channels=channels)
    writer = Writer()
    ref = writer.add("组合范围",
                     f"{scope} 款本品来自同一授权名单。所选市场共 {portfolio.market_coverage.members} 款，"
                     f"系列登记 {sum(bool(m.series) for m in portfolio.members)} 款，"
                     f"有可读登记上线周 {sum(bool(m.registered_online_week) for m in portfolio.members)} 款。",
                     "/portfolio_coverage", "MR-04 市场成员与授权身份", "coverage")
    for i, channel in enumerate(channels):
        path = f"/channels/{i}"
        current, previous = channel.own.current, channel.own.previous
        text = (f"本期观察销量 {_format(current.units)} 台、销额 {_format(current.revenue)} 元，"
                f"对比期 {_format(previous.units)} 台、{_format(previous.revenue)} 元。"
                f"两期周记录分别为 {current.observed_cells}/{current.expected_cells}、"
                f"{previous.observed_cells}/{previous.expected_cells}。")
        writer.add(f"{channel.channel}观察量额", text, path + "/own", "MR-04 同渠道授权本品的观察周表")
        if channel.matched_change:
            d = channel.matched_change
            first = next((row for row in channel.products if row.matched_change), None)
            writer.add(f"{channel.channel}可比变化",
                       f"两期均完整的 {channel.own.growth.matched_skus} 款合计变化 "
                       f"{d.units_delta:+,.2f} 台、{d.revenue_delta:+,.2f} 元。"
                       "分组与单款均按这组机型核对净变化。",
                       path + "/matched_change", "同渠道、同成员、等长窗口")
            if first:
                model = next(m.model for m in data.members if m.sku == first.sku)
                writer.add(f"{channel.channel}当页首款",
                           f"{model} 可比销量变化 {first.matched_change.units_delta:+,.2f} 台，"
                           f"销额变化 {first.matched_change.revenue_delta:+,.2f} 元。",
                           f"{path}/products/{channel.products.index(first)}", "同渠道单款周成交")
        else:
            writer.gaps.append(f"{channel.channel}缺少两期均完整的本品，贡献留空。")
    if not scope:
        writer.gaps.append("所选市场范围无本品，贡献留空。")
    writer.gaps.append("首次有量指已发布周表内首次观测到正销量。实际上市、退市、入池时间分别核证。")
    writer.gaps.append("同期变化需对照市场、渠道覆盖、库存及权益，暂不能判定款间替代。")
    questions = (
        answer("组合净变化怎样对账？", "同一渠道两期都报齐的机型组成可比子集。单款和各分组的净变化分别对账，"
               "不同分组维度用于解释同一组变化。", ref),
        answer("怎样区别新老款？", "分别看已登记上线周、发布窗内首次有量及两期都有量。"
               "缺少退市或入池历史时保留未知。", ref),
        answer("老款下滑能说明被新品替代吗？", "先找同一渠道中两种变化同时或反向出现的样例，"
               "再核对大盘、覆盖、权益和库存。同步变化只能提示后续核查。", ref),
    )
    now, prior = "、".join(data.windows.current), "、".join(data.windows.previous) or "未覆盖"
    return PortfolioReport(**data.model_dump(), **writer.finish(
        data, f"{portfolio.scope.category_code} 产品组合增减贡献", f"本期 {now}，对比期 {prior}，成交渠道分别统计。",
        "从可比净变化定位主要增减款，再对照分组、市场及数据覆盖。", questions, query))


class ContributionPage(PortfolioPage, ChannelLedger):
    market_week_sha256: Digest


class ContributionData(PortfolioData):
    question_id: Literal["BA-04"] = "BA-04"
    method_version: Literal["1.1"] = "1.1"
    portfolio_focus: PortfolioFocus
    brand: str | None
    offset: int
    limit: int
    roster: tuple[MemberKey, ...]
    market_members_sha256: Text
    channels: tuple[ContributionPage, ...]
    limitations: tuple[Text, ...]


class ContributionReport(ContributionData, Presentation):
    pass


def _number(value):
    if value is None:
        return "未知"
    return format(value, ",.4f").rstrip("0").rstrip(".")


def _signed(value):
    return ("+" if value > 0 else "") + _number(value)


def _percent(value):
    return f"{value:.2f}%" if value is not None else "未知"


def _leaders(driver, limit=3):
    unit = "台" if driver.metric == "units" else "元"
    direction = "增加" if driver.direction == "up" else "减少"
    if driver.gross is None:
        return "无可比款，增减未知"
    if not driver.gross:
        return f"没有{direction}的机型"
    rows = []
    for lead in driver.leaders[:limit]:
        tie = f"，同位共{lead.tie_count}款" if lead.tie_count > 1 else ""
        rows.append(f"{lead.model} {_signed(lead.delta)}{unit}（占{_percent(lead.direction_share_pct)}{tie}）")
    if len(driver.leaders) > limit:
        rows.append(f"前三名含并列共{len(driver.leaders)}款，详见贡献表")
    return f"{driver.participants}款合计{direction}{_number(driver.gross)}{unit}，" + "、".join(rows)


def _coverage(page):
    groups = page.reporting_groups
    counts = "、".join(f"{label}{len(g.skus)}款" for g, label in zip(groups[1:],
                       ("仅本期", "仅对比期", "两期未齐", "均无行"), strict=True))

    def period(t):
        return f"量{t.units_cells}、额{t.revenue_cells}，有行{t.observed_cells}/应报{t.expected_cells}"

    return (f"两期齐报{len(groups[0].skus)}/{page.product_count}款，{counts}。"
            f"对比期{period(page.own.previous)}，本期{period(page.own.current)}。")


def _core(page, focus, models):
    current, previous = page.own.current, page.own.previous
    lines = []
    if page.matched_change:
        change = page.matched_change
        for driver in _priority(page, focus)[:2]:
            lines.append(_leaders(driver) + "。")
        lines.append(f"齐报款销量{_number(change.previous_units)}→{_number(change.current_units)}台"
                     f"（净{_signed(change.units_delta)}台），销额{_number(change.previous_revenue)}→"
                     f"{_number(change.current_revenue)}元（净{_signed(change.revenue_delta)}元）。")
        if change.units_delta * change.revenue_delta < 0:
            lines.append("可比量额方向相反。")
        if change.previous_units == 0 or change.previous_revenue == 0:
            lines.append("零基期只看绝对变化。")
    else:
        lines.append("没有两期量额都齐报的本品，无法排名，先查报送。")
    if page.opposite_metrics:
        metrics = "、".join("销量" if m == "units" else "销额" for m in page.opposite_metrics)
        lines.insert(0, metrics + "观察与可比方向相反，先核缺报及单期覆盖。")
    lines.append(_coverage(page))
    for group, period, label in ((page.reporting_groups[1], "current", "仅本期"),
                                 (page.reporting_groups[2], "previous", "仅对比期")):
        if group.skus:
            example = "、".join(models[sku] for sku in group.skus[:2])
            t = getattr(group, period)
            lines.append(f"{label}有行的{len(group.skus)}款（如{example}）"
                         f"观察到{_number(t.units)}台、{_number(t.revenue)}元，不能计作增减。")
    lines += [f"观察销量{_number(previous.units)}→{_number(current.units)}台，"
              f"销额{_number(previous.revenue)}→{_number(current.revenue)}元。",
              f"同期市场观察销量{_number(page.market.previous.units)}→{_number(page.market.current.units)}台，"
              f"销额{_number(page.market.previous.revenue)}→{_number(page.market.current.revenue)}元。"
              f"组合观察量份额{_percent(page.previous_units_share_pct)}→{_percent(page.current_units_share_pct)}，"
              f"额份额{_percent(page.previous_revenue_share_pct)}→{_percent(page.current_revenue_share_pct)}。"]
    if any(t.units_cells != t.expected_cells or t.revenue_cells != t.expected_cells
           for t in (page.market.previous, page.market.current)):
        lines.append("市场分母有缺报，观察份额受报送范围影响。")
    return "".join(lines)


def _priority(page, focus):
    start = 2 if focus.startswith("revenue") else 0
    pair = page.drivers[start:start + 2]
    return pair[::-1] if focus.endswith("_up") else pair


_COHORTS = {"registered_in_window": "本期登记上线", "registered_before": "此前登记上线",
            "registered_after": "登记晚于窗口", "unknown": "登记未知",
            "first_positive_in_window": "本期首次有量", "positive_in_both": "两期都有量",
            "observed_zero_now": "本期明确零量", "other_or_unknown": "其他或未知"}


def _group_text(page, axis):
    groups = [g for g in page.groups if g.dimension == axis]
    groups.sort(key=lambda g: (-abs(g.matched_change.units_delta) if g.matched_change else 0, g.label))
    lines = []
    for g in groups[:4]:
        label = _COHORTS.get(g.label, g.label)
        d = g.matched_change
        delta = f"{_signed(d.units_delta)}台、{_signed(d.revenue_delta)}元" if d else "无可比变化"
        lines.append(f"{label}（本期有行{g.current_observed_skus}款，齐报{g.matched_skus}款）{delta}")
    if len(groups) > 4:
        lines.append(f"其余{len(groups) - 4}组见贡献表")
    return "，".join(lines) + "。" if lines else "无分组记录。"


def _bands(page):
    if page.band_changes is None:
        return "缺同版有效分界或对应周，不判断分档及迁移。"
    moved = [r for r in page.band_changes if r.status == "moved"]
    mixed = sum(r.status == "mixed" for r in page.band_changes)
    unknown = sum(r.status == "unclassified" for r in page.band_changes)
    examples = "、".join(f"{r.model} {r.previous[0]}→{r.current[0]}" for r in moved[:3])
    return (f"可比款中明确换档{len(moved)}款，多档混合{mixed}款，未能判档{unknown}款。"
            + (examples + "。" if examples else "") + _group_text(page, "price_band")
            + "按同渠道每周成交分别入档，不重复计整款，换档不能证明调价效果。")


def _window(weeks):
    return "未覆盖" if not weeks else weeks[0] if len(weeks) == 1 else weeks[0] + "至" + weeks[-1]


def _questions(data, refs, scope_ref):
    # Keep every selected clause complete even when a category has many channels.
    def build(title, clauses, fallback):
        text = " ".join(line for line, _ in clauses)
        if not text or len(text) > 1200:
            return answer(title, fallback, scope_ref)
        return answer(title, text, *(ref for _, keys in clauses for ref in keys))

    direction, missing, turn = [], [], []
    for page in data.channels:
        name = page.channel
        keys = refs[name]
        metric = "销额" if data.portfolio_focus.startswith("revenue") else "销量"
        pair = _priority(page, data.portfolio_focus)
        if page.matched_change:
            text = "，".join(_leaders(row, 1) for row in pair)
            direction.append((name + metric + "，" + text + "。", [keys[d.metric, d.direction] for d in pair]))
        else:
            direction.append((name + "缺可比本品，不能判断抵消。", [keys["core"]]))
        roster = {m.sku: m.model for m in data.roster}
        examples = [roster[sku] for group in page.reporting_groups[1:] for sku in group.skus]
        extra = "请核对" + "、".join(examples[:3]) + "等款的报送。" if examples else ""
        missing.append((name + _coverage(page) + extra, [keys["core"]]))
        turn.append((name + _group_text(page, "observed_turn"), [keys["turn"]]))
    turn.append(("首次有量不等于新品上市。一增一减也不能认定替代，需核对库存、权益、市场及其他周窗。", [scope_ref]))
    return (
        build("哪些款在抵消，合计增减多少？", direction, "请按渠道分开查同向合计和可比款。"),
        build("哪些款需要先复核报送？", missing, "请按渠道核对两期量额是否逐周齐报，缺报不作零。"),
        build("新品放量能说明老款被替代吗？", turn, "不能。需区分登记上线与首次有量，并核对市场、供货和权益。"),
    )


def _page_groups(channel, ledger):
    if ledger.band_changes is not None:
        return channel.groups
    # The legacy table can contain cuts outside the published week range.
    # Preserve the same evidence, but assign no transaction to a named tier.
    groups = [g for g in channel.groups if g.dimension != "price_band"]
    if channel.own.current.observed_cells or channel.own.previous.observed_cells:
        groups.append(GroupContribution(
            dimension="price_band", label="未分档", current_observed_skus=channel.own.current.observed_skus,
            previous_observed_skus=channel.own.previous.observed_skus, matched_skus=channel.own.growth.matched_skus,
            matched_change=channel.matched_change,
            evidence_ids=[ref for p in channel.products if p.matched_change for ref in p.evidence_ids]))
    return groups


def contribution_report(snapshot, study, portfolio, query):
    ledgers = contribution_ledgers(snapshot, study, portfolio, query.channel)
    population = market_members(study, portfolio.selection)
    roster = [MemberKey(sku=m.sku, model=m.model, brand=m.brand, market=m.market, series=m.series,
                        registered_online_week=m.registered_online_week, member_sha256=canonical_hash(m.model_dump(mode="json")))
              for m in portfolio.members]
    models = {r.sku: r.model for r in roster}
    pages, shown = [], set()
    stop = query.offset + query.limit
    for c in portfolio.channels:
        require(not query.offset or query.offset < len(c.products), "该页超出产品组合范围。")
        rows = c.products[query.offset:stop]
        shown.update(p.sku for p in rows)
        ledger = ledgers[c.channel]
        pages.append(ContributionPage(**c.model_dump(exclude={"products", "groups"}), **ledger.model_dump(),
                                      market_week_sha256=market_week(study, population, snapshot.catalog.grant.own, c.channel),
                                      groups=_page_groups(c, ledger),
                                      products=rows, product_count=len(c.products),
                                      next_offset=stop if stop < len(c.products) else None))
    label = (portfolio.brand or "全部品牌") + "授权本品"
    scope = f"{label}{len(roster)}款，所选市场共{portfolio.market_coverage.members}款。"
    if query.market:
        scope = query.market + "，" + scope
    if query.fields or query.coverage != "all":
        scope += f"按战场或归属筛选（{'、'.join(query.fields) or query.coverage}）。"
    window = f"本期{_window(portfolio.windows.current)}，对比期{_window(portfolio.windows.previous)}。"
    limitations = []
    if not roster or not pages:
        limitations.append("没有授权本品或可核对的渠道，不判贡献。")
    if not portfolio.windows.previous:
        limitations.append("周表未覆盖完整对比期，仅报本期观察。")
    if any(page.band_changes is None for page in pages):
        limitations.append("部分或全部渠道缺同版价档分界，相关渠道不判迁移。")
    limitations.append("首见有量不等于实际上市，缺报不等于零或退市。同门一增一减不能证明替代。")
    data = ContributionData(**portfolio.model_dump(exclude={"members", "channels", "method_version"}),
                            summary=scope + window, limitations=limitations, portfolio_focus=query.portfolio_focus,
                            members=[m for m in portfolio.members if m.sku in shown], roster=roster, channels=pages,
                            offset=query.offset, limit=query.limit,
                            market_members_sha256=canonical_hash(sorted(m.sku for m in population)))
    writer = Writer()
    writer.gaps.extend(limitations)
    series = sum(m.series is not None for m in portfolio.members)
    online = sum(m.registered_online_week is not None for m in portfolio.members)
    refs = {}
    scope_ref = writer.add("名册", f"{scope}可核系列{series}款，登记上线周可核{online}款。"
                           "各分组分别对账，不跨渠道相加。", "/roster", "授权本品与事实主品牌交集", "coverage")
    for i, page in enumerate(pages):
        name, path = page.channel, f"/channels/{i}"
        keys = refs[name] = {}
        keys["core"] = writer.add(name + "增减与覆盖", _core(page, query.portfolio_focus, models), path,
                                  "同渠道本品与市场周成交 " + page.own.evidence_sha256, "coverage")
        for j, driver in enumerate(page.drivers):
            metric = "销量" if driver.metric == "units" else "销额"
            direction = "减量" if driver.direction == "down" else "增量"
            keys[driver.metric, driver.direction] = writer.add(
                name + metric + direction, _leaders(driver) + "。", f"{path}/drivers/{j}", "齐报本品同向贡献")
        for key, title, body in (
            ("turn", "上线和首见", _group_text(page, "registered_online") + _group_text(page, "observed_turn")),
            ("series", "系列", _group_text(page, "series")),
            ("band", "成交价档", _bands(page)),
        ):
            pointer = path if key == "band" else path + "/groups"
            keys[key] = writer.add(name + title, body, pointer, "同一可比组分维度对账", "conditional")
    title = f"{query.category_code} 组合增减贡献"
    context = "各渠道按两期每周量额齐报的同款排名，份额用同期市场观察总量或总额。"
    if any(p.next_offset is not None for p in pages) or query.offset:
        context += "单款明细已分页，排名和分组覆盖完整范围。"
    questions = _questions(data, refs, scope_ref)
    snapshot.check_current()
    return ContributionReport(**data.model_dump(), **writer.finish(
        data, title, context, "建议先查缺报及主要增减款的库存和权益，下一完整周再看是否延续。", questions, query))
