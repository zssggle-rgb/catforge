"""CR-06 maps shared buying questions, then compares like-for-like channel periods."""
from .business_performance import read_business_performance
from .catalog import Selector
from .competitor_dynamics import read_competitor_dynamics
from .impact import ImpactQuery
from .manager_brief import name
from .pair_study import _dimension, aligned_claim, aligned_responses
from .public_contract import Scope
from .public_report import Document, change, pct, price, qty, rounded, trading_scope


# Labels and checks describe the refrigerator criteria, never the selected products.
CHECKS = {
    "CR10": ("嵌入安装", "窄柜位先核净宽，再看开门和散热余量。"),
    "CR05": ("除菌净味", "需要同一空间、时长和测试条件下的结果，不能仅凭名称判优。"),
    "CR08": ("快速冷冻", "标称温度不能单独证明冷冻速度和保鲜效果。"),
    "CR04": ("分区和取放", "分别检查分类存放和大件取放。"),
    "CR02": ("能效", "核对相同测试标准下的耗电量。"),
    "CR09": ("外观与清洁", "家居搭配与日常清洁应分别评价。"),
}


def _topics(data, evidence):
    left = {n.number: n for n in data.own.demand.needs}
    right = {n.number: n for n in data.competitor.demand.needs}
    for r in data.comparison.rows:
        if r.basis != "shared_axis" or r.left not in left or r.right not in right:
            continue
        a, b = left[r.left], right[r.right]
        title, check = (CHECKS[r.axes[0]] if len(r.axes) == 1 and r.axes[0] in CHECKS
                        else (f"{a.factor} / {b.factor}", "核对适用条件和同口径测量结果。"))
        evidence.extend(q for need in (a, b) for claim in aligned_responses(need, r.axes) for q in claim.quotes)
        yield title, aligned_claim("", a, r.axes), aligned_claim("", b, r.axes), check


def _fixed(snapshot, a, b):
    if not (snapshot.choices or snapshot.rankings):
        return {}
    dynamic = read_competitor_dynamics(snapshot, ImpactQuery(competitor=b, own_skus=[a]))
    return {ch: row.review.reference for item in dynamic.products if item.own.sku == a
            for ch, row in item.channels.items() if row.review and row.review.reference}


def pair(snapshot, data):
    a, b = data.own.definition.product, data.competitor.definition.product
    left, right = a.brand or a.model, b.brand or b.model
    if left == right:
        left, right = a.model, b.model
    evidence = []
    topics = list(_topics(data, evidence))
    matches = [ch for ch, c in data.channels.items() if c.recent.price_difference_cny is not None]
    scope = Scope(category_code=data.scope.category_code)
    if data.channels:
        scope = trading_scope(data.scope.category_code, data.channels, next(iter(data.channels.values())).recent.own)
    doc = Document(f"{name(a)} 与 {name(b)} · 价值和成交", data.summary, scope,
                   dict(shared_topics=len(topics), comparable_channels=matches),
                   dict(channels=[], share_scope=[], topics=topics))
    product = doc.cite("P", "共同选购问题与两款厂家回应", [data.comparison.rows, topics, evidence])
    intro = "厂家资料不能证明实际效果或购买动机。"
    if topics:
        title, x, y, check = topics[0]
        intro = f"{title}方面，{left}{x}，{right}{y}。"
        detail = _dimension(data.comparison, (left, right), "", "宽") if title == "嵌入安装" else ""
        doc.add("看" + title, (detail or check) + ("先查安装图，标称机宽不能代替预留净宽。" if detail else ""),
                product, confidence="conditional")
    else:
        doc.gap("暂无能配对的共同关注点。未匹配不能推断另一款没有该能力。")
    doc.section(f"{len(topics)} 组共同关注点", "逐项对照厂家回应。未匹配不代表没有相应能力。",
                [product], ("关注点", left, right, "比较时看什么"), topics)
    fixed = _fixed(snapshot, a.sku, b.sku) if matches else {}
    latest = [read_business_performance(snapshot, Selector(value=p.sku, role=role)).channel_trends
              for p, role in ((a, "own"), (b, "competitor"))]
    summary = []
    for i, (ch, row) in enumerate(data.channels.items()):
        window = row.recent
        periods = [(w.previous, w.current, t[ch].latest.current)
                   for w, t in zip((window.own, window.competitor), latest, strict=True)]
        aa, bb = periods
        gaps = [change(x.average_cny, y.average_cny) for x, y in zip(aa, bb, strict=True)]
        numbers = dict(zip(("previous", "current", "last_week"), gaps, strict=True))
        doc.details["channels"].append(dict(channel=ch, average_gap_cny=numbers,
            own_units=[p.units for p in aa], competitor_units=[p.units for p in bb],
            own_average_cny=[p.average_cny for p in aa], competitor_average_cny=[p.average_cny for p in bb]))
        ref = doc.cite(f"S{i+1}", ch + " · 同渠道周成交与份额", [periods, row.recent_shares, fixed.get(ch)])
        doc.section(ch + " · 成交均价和销量", f"价差按{left}减{right}，各期均价按销额除以销量计算。",
                    [ref], ("指标", "前四周", "近四周", "末周"),
                    [(left + "均价", *(price(p.average_cny) for p in aa)),
                     (right + "均价", *(price(p.average_cny) for p in bb)),
                     ("价差", *map(price, gaps)),
                     (left + "销量", *(qty(p.units) for p in aa)),
                     (right + "销量", *(qty(p.units) for p in bb))])
        if ch not in matches:
            missing = "、".join(side for side, periods_ in ((left, aa), (right, bb))
                               if periods_[1].average_cny is None)
            doc.gap(f"{ch}的{missing}缺少可比成交均价，不能计算近四周价差。")
            continue
        if len(matches) == 1:
            doc.details["average_gap_cny"] = numbers
        diff = gaps[1]
        label = ("高 " if diff > 0 else "低 ") + price(abs(diff)) if diff else "相同"
        summary.append(f"近四周{ch}，{left}成交均价比{right}{label}。")
        doc.add(ch, f"近四周{left}销量 {qty(aa[1].units)}，{right} {qty(bb[1].units)}。"
                f"前四周价差 {price(gaps[0])}，近四周 {price(diff)}，末周 {price(gaps[2])}。", ref)
        if gaps[2] is not None:
            doc.ask(f"为什么{ch}末周价差和近四周不同？", f"末周价差为 {price(gaps[2])}。"
                    f"近四周两款各用四周总销额除以总销量，价差为 {price(diff)}。", ref)
        else:
            doc.gap(f"{ch}末周均价资料不完整。")
        scopes = []
        s, f = row.recent_shares, fixed.get(ch)
        if s and s.own_units_share_pct is not None and s.competitor_units_share_pct is not None:
            scopes.append(("current_observed", s.size.current.observed_skus, s.own_units_share_pct,
                           s.competitor_units_share_pct))
        if f:
            scopes.append(("fixed_8w", f.count, f.own_units.current_share_pct, f.peer_units.current_share_pct))
        if len(scopes) < 2:
            doc.gap(f"{ch}没有完整的两组份额分母，缺少的口径不作比较。")
        for basis, n, own, competitor in scopes:
            doc.details["share_scope"].append(dict(channel=ch, basis=basis, members=n, own_pct=rounded(own),
                                                    competitor_pct=rounded(competitor)))
        if scopes:
            doc.section(ch + " · 近四周销量份额", "当期样本看市场位置，连续八周固定样本看变化。不同分母不可相减。",
                        [ref], ("样本", left, right), [(("当期" if k == "current_observed" else "固定")
                        + f" {n} 款", pct(x), pct(y)) for k, n, x, y in scopes])
    if not matches:
        doc.gap("没有可比成交渠道，暂不能判断价差。")
    doc.summary = ("".join(summary[:2]) or "缺少同渠道可比均价。") + intro + "现有资料不能解释顾客愿为哪项差异多付钱。"
    for title, x, y, check in topics:
        doc.ask(f"比较{title}，两款分别要核什么？", f"{left}{x}，{right}{y}。{check}", product)
    doc.gap("厂家主张不能证明实测效果或购买动机。", partial=False)
    doc.next_checks.append(("先核对" + "、".join(t[0] for t in topics[:2]) + "的使用条件，再比较适用性。")
                           if topics else "先补齐同一选购条件下的产品资料。")
    return doc
