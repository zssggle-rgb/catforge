"""One immutable result for the manager, MCP charts and follow-up questions."""
from .benefit_alignment import DIRECT
from .business_performance import read_business_performance
from .business_watch import channel_watch, sibling_check
from .catalog import Selector
from .public_contract import Scope
from .public_report import Document, pct, price, qty, subject
from .sku_competition import study


def _list(items, fallback="未证实"):
    return "、".join(items) or fallback


def _condition(u):
    return u.label + ("（" + _list(u.conditions) + "）" if u.conditions else "")


def _cell(m):
    return m.state + (" · " + _list(m.conditions) if m.conditions else "")


def _issue(r, t, name):
    if r.primary == "价格压力对手":
        return f"{name} 低 {price(t.gap)}，先比同权益价和重合能力，不能由均价推出转单。"
    if r.primary == "规模替代对手":
        return f"{name} 有 {qty(t.current)}成交，直接对应 {r.direct} 项。优先实测双方都能做到的项目。"
    if r.primary == "核心替代对手":
        return f"{name} 与我品互列首位，对照导购在相同预算下如何解释两款差异。"
    if r.primary == "高价价值标杆":
        return f"{name} 贵 {price(-t.gap)}，核对多花的钱对应哪些配置与服务，不能拆成单项溢价。"
    if r.primary == "功能标杆":
        return f"{name} 另主打{_list(r.distinct)}。核对适用场景和使用步骤，避免把表达差异当成硬件缺口。"
    return f"{name} 用于对照双方购买理由，保留原榜位置和资料限制。"


def _decisions(snap, x, names):
    book, selling = x.price_volume_analysis, x.selling_point_analysis
    risks, actions, alerts = [], [], []
    mine, *others = book.trades
    for r, t in zip(x.competitor_roles, others, strict=True):
        name = names[r.sku]
        if r.primary in ("核心替代对手", "价格压力对手", "规模替代对手"):
            risks.append(_issue(r, t, name))
        if t.pressure == "watch":
            alerts.append(f"{name} 触发连续压力，复核同渠道权益、库存和活动时点。")
        if (None not in (mine.previous, mine.current, t.current, t.previous)
                and mine.current < mine.previous and t.current > t.previous and t.current >= mine.current):
            risks.append(f"{name} 增加 {qty(t.current - t.previous)}，同期我品减少 {qty(mine.previous - mine.current)}。"
                         "查双方促销节奏与在售链接，不能确认流向。")
    unknown = sum(t.pressure == "unavailable" for t in others)
    if not alerts:
        alerts.append(f"可判断的 {len(others) - unknown} 款均未触发连续压力。" if unknown < len(others)
                      else "本期没有足够的连续三周成交记录。")
    if unknown:
        alerts.append(f"{unknown} 款缺少连续可比量价，不计入未触发。")
    for group in book.samples[:1]:
        before, now, last = group.own_share_pct
        if None not in (before, now, last) and now > before and last < before:
            alerts.append(f"{group.label}固定样本内，四周份额从 {pct(before)} 升至 {pct(now)}，"
                          f"末周回到 {pct(last)}。下周核对是否仍低于前期。")
    # Reuse the BA-06 counterexample, without pulling a brand-wide action or
    # a recommendation for a different peer pool into this fixed comparison.
    subject_row = read_business_performance(snap, Selector(role="own", value=mine.sku), channel=book.channel)
    counter = sibling_check(snap, subject_row, channel_watch(snap.category_pack, book.channel, subject_row, {}))
    if mine.missing or unknown == len(others):
        actions.append("补齐缺报周的成交与供货记录，暂缓调价判断。")
    elif any(t.pressure == "watch" for t in others):
        actions.append("先查触发预警的对手是否持续低价。若同权益下价差仍扩大、固定样本份额同步下降，再评估小范围价格试验。")
    elif counter:
        actions.append(f"暂不跟价。先核对与{counter.model}的选购分工。")
    else:
        actions.append("先核对同渠道同权益成交和缺货记录。单凭本期价差不启动跟价。")
    if counter:
        actions.append(f"同市场的{counter.model}从 {qty(counter.previous.units)} 到 {qty(counter.current.units)}，"
                       f"两款合计从 {qty(mine.previous + counter.previous.units)} 到 {qty(mine.current + counter.current.units)}。"
                       "核对导购推荐、链接权益及合计成交，反向变动不能证明内部分流。")
    for t in others:
        if t.gap and t.gap > 0 and t.previous_gap is not None and t.previous_gap < 0:
            actions.append(f"对{names[t.sku]}的价差由低 {price(-t.previous_gap)} 转为高 {price(t.gap)}。"
                           "同周核对补贴、套装与安装权益，记录净价差后再评估。")
    for v in selling.values:
        if v.classification == "条件覆盖差异":
            u = next(u for u in x.products[0].core if u.label == v.label)
            actions.append(f"分别测试{_list(u.conditions)}，记录“{u.label}”的实际表现及用户需要完成的步骤。")
        if v.classification == "主打差异":
            others_with_result = [names[r.sku] for r in x.competitor_roles
                                  if any(m.label == v.label and m.state in DIRECT for m in r.forward)]
            actions.append(f"针对“{v.label}”，与{_list(others_with_result)}按相同条件对测。"
                           "对方已有依据，先核实效果差距，再决定是否突出宣传。")
    if selling.common:
        actions.append(f"把{_list(selling.common)}放入基础对比表，不作独有宣传。")
    return x.model_copy(update=dict(risks=tuple(risks), alerts=tuple(alerts), recommendations=tuple(actions)))


def _products(doc, x, names):
    mine, *peers = x.products
    roles = x.competitor_roles
    n = x.selling_point_analysis.unique
    doc.section("一、竞争态势与跟踪对象",
                f"{x.selection} {len(peers)} 款。排名按我品看对方、对方看我品分列。重合度按双方主打主题交集除以并集，"
                "只衡量主张。原榜、补位和指定比较保留各自口径。", ["G", "T"],
                ("竞品", "主角色 / 兼任", "正向 / 反向", "关系", "重合度", "判断依据"),
                [(names[r.sku], " / ".join((r.primary, *r.secondary)),
                  f"{r.forward_rank or '—'} / {r.reverse_rank or '—'}",
                  r.selection + (" · " + r.relation if r.relation else ""), pct(r.overlap_pct), "。".join(r.reasons))
                 for r in roles])
    rows = []
    for r, t in zip(roles, x.price_volume_analysis.trades[1:], strict=True):
        different = [m.label for m in r.reverse if m.state not in DIRECT and m.state != "同维度"]
        rows.append((names[r.sku], f"{r.direct}/{n}" if n else "未拆出", str(r.partial),
                     f"{r.reverse_direct}/{r.reverse_count}" if r.reverse_count else "未拆出",
                     _list(different, "无已拆出的差异"), _issue(r, t, names[r.sku])))
    doc.section("二、产品对比与重点风险",
                "正向看对手能覆盖我品几项，反向看我品能覆盖对手几项。分母仅含已拆出的结果，"
                "图谱维度另列。反向未直接覆盖只说明本版证据边界。", ["G", "T"],
                ("对手", "正向直接", "部分", "反向直接", "对手主打中我品未直接覆盖", "产品经理应查什么"), rows)
    claims = [x.evidence_index[k] for u in mine.core for k in u.evidence]
    doc.section("三、核心用户需求与购买依据",
                f"我品有证据的 {len({p.reason for p in claims})} 个主打理由涉及 "
                f"{len({q for p in claims for q in p.questions})} 个购买问题，拆出 {n} 项可比结果。"
                "主打和具备计直接覆盖。部分含不同实现或条件不全。仅理由缺少结果原句。未证实不能判定没有。"
                "同维度仅说明关注方向一致。", ["G"],
                ("用户结果或维度", *(names[p.sku] for p in peers)),
                [(("〔维度〕" if u.level == "维度" else "") + _condition(u),
                  *(_cell(r.forward[i]) for r in roles)) for i, u in enumerate(mine.core)])
    doc.section("四、使用过程与维护负担",
                "提醒、触发、机器执行、拆卸分别核对。自动执行仍可能需要手动启动。只列有依据的动作，不给步骤重复加分。"
                "右列保留未能拆成结果的主打维度。", ["G"],
                ("机型", "有依据的操作或减负", "仍按图谱维度比较"),
                [(p.name, _list(a.label for a in p.operations),
                  _list([u.label for u in p.core if u.level == "维度"], "—")) for p in x.products])


def _selling(doc, x, names):
    s, b = x.selling_point_analysis, x.price_volume_analysis
    common = "。样本共同项有" + _list(s.common) if s.common else ""
    doc.section("五、用户价值与卖点称重",
                f"直接覆盖机型的当期销量除以所选竞品总销量（{qty(b.peer_units)}），衡量这一能力面对多大的竞争规模。"
                "同一机型可覆盖多项，各行不能相加，也不能解释成消费者偏好或销量贡献" + common + "。", ["G", "T"],
                ("结果", "判断", "主打款数", "直接款数", "部分款数", "对应销量", "样本占比"),
                [(v.label, v.classification, str(v.promoted), str(v.direct), str(v.partial),
                  qty(v.covered_units), pct(v.covered_pct)) for v in s.values])
    rows = []
    for bundle in s.bundles:
        proof = next(p for p in x.evidence_index.values() if p.sku == x.products[0].sku and p.reason == bundle.reason)
        rows.append((bundle.assessment + " · " + proof.statement, _list(bundle.independent, "—"), _list(bundle.shared, "—"),
                     f"{bundle.credit:.2f}", _list([names[k] for k in bundle.matched_by], "未见完整对应")))
    doc.section("六、组合优势与重复贡献",
                f"{s.supports} 次结果支撑去重后为 {s.unique} 项。每项只记一次，由多个理由支撑时均分。"
                "同款竞品须逐项直接覆盖才算完整对应。高价值组合要求每个对手都直接覆盖其中一项，"
                "每项至少有一种可对照路径，有条件差异且未见整组对应，反映样本内竞争差异。计数不表示消费者偏好。", ["G"],
                ("我品购买理由", "独立支撑", "与其他理由共享", "去重份数", "整组有对应的竞品"), rows)


def _market(doc, x, names):
    b = x.price_volume_analysis
    details = [f"{g.label}固定 {g.count} 款从 {qty(g.previous)} 到 {qty(g.current)}，我品份额"
               + " → ".join(pct(v) for v in g.own_share_pct) + "（前期、近期、末周）。" for g in b.samples]
    if b.peak_week:
        details.append(f"我品峰值周 {b.peak_week} 占近四周 {pct(b.peak_pct)}。各款同步剔除该周，检查结论是否靠单周支撑。")
    if b.largest_brand:
        details.append(f"{b.largest_brand}合计 {qty(b.brand_units)}，占所选竞品销量 {pct(b.brand_pct)}，仅限该样本。")
    doc.section("七、量价变化与稳定性",
                f"{b.channel}按销额除以销量计算均价，价差为我品减竞品，单位为元。缺报保留空缺。"
                + "\n\n".join(details), ["T"],
                ("机型", "前四周", "近四周", "变化", "近四周均价", "均价变化", "价差 前→近→末周", "剔峰后", "末周"),
                [(names[t.sku], qty(t.previous), qty(t.current), pct(t.growth_pct), price(t.price),
                  price(t.price_change), " → ".join(map(price, (t.previous_gap, t.gap, t.latest_gap))) if t.pressure else "—",
                  qty(t.peak_excluded), qty(t.latest)) for t in b.trades])
    doc.section("八、观察预警与行动建议",
                "最近三周连续两次出现我品销量差缩小且相对价格上升才触发压力。"
                + "".join(x.alerts) + "\n\n" + "\n\n".join(f"{i}. {line}" for i, line in enumerate(x.recommendations, 1))
                + "\n\n降价演算仅以维持近四周销额为目标，向上取整，不预测销量或利润。", ["T", "A"],
                ("测算口径", "降幅", "假设均价", "保销额最低销量", "比本期多卖"),
                [(("对齐 " + names[z.comparison_sku]) if z.comparison_sku else "固定降幅", price(z.cut),
                  price(z.price), qty(z.minimum_units), qty(z.minimum_units - b.trades[0].current)) for z in b.scenarios])


def document(snap, q):
    x = study(snap, q.own, q.peer_skus, q.channel, top_n=q.top_n)
    names = {p.sku: p.name for p in x.products}
    x = _decisions(snap, x, names)
    b, s = x.price_volume_analysis, x.selling_point_analysis
    closest = max(r.direct for r in x.competitor_roles)
    mine = x.products[0]
    axes = sum(u.level == "维度" for u in mine.core)
    headline = ("直接覆盖最多的是" + _list(sorted(names[r.sku] for r in x.competitor_roles if r.direct == closest))
                + f"，覆盖 {closest}/{s.unique} 项。" if closest else "本期缺少可直接确认的共同结果。")
    if not s.unique:
        headline = ("本款仅能比较价值方向，不能计算直接覆盖率。" if axes else
                    "本版没有可计入分母的核心主张，只保留可核实的选品和成交观察。")
    elif axes or mine.unresolved or s.unique == 1:
        headline += f"分母仅含已拆出的 {s.unique} 项结果，不能代表整机替代程度。"
    peers = [subject(snap.catalog.products[p.sku], "competitor") for p in x.products[1:]]
    featured = [z for z in s.bundles if z.assessment == "高价值组合"]
    if featured:
        headline += "优先对比" + "、".join("“" + " + ".join(z.labels) + "”" for z in featured) + "。"
    doc = Document(f"{names[q.own]} 单款竞品分析 · {q.channel}", headline + x.recommendations[0],
                   Scope(category_code=q.category_code, channels=[q.channel], previous=(b.weeks[0], b.weeks[3]),
                         current=(b.weeks[4], b.weeks[-1]), last_week=b.weeks[-1], signal=b.weeks[-3:]),
                   dict(related_competitors=peers, related_competitors_count=len(peers)), dict(sku_report=x))
    doc.cite("G", "授权产品图谱、双向原榜与可比较引文", [snap.version, x])
    doc.cite("T", "同渠道两组四周、连续三周信号与固定样本", [snap.weekly_edition.version, b])
    doc.cite("A", "同门成交反例与销售额情景复算", [snap.version, x.recommendations, b.scenarios])
    if x.risks:
        doc.add("重点风险", " ".join(x.risks), "G", "T", confidence="conditional")
    doc.add("观察预警", "".join(x.alerts), "T")
    contrasts = [v.label for v in s.values if v.classification in ("条件覆盖差异", "主打差异")]
    if contrasts:
        doc.add("值得演示", _list(contrasts) + "。区分主打方式与实际能力，按适用条件核对。", "G", confidence="coverage")
    _products(doc, x, names)
    _selling(doc, x, names)
    _market(doc, x, names)
    for p, t in zip(x.products, b.trades, strict=True):
        if t.missing:
            doc.gap(f"{p.name} 量价缺报周为{_list(t.missing)}，未按零处理。")
        if not p.core or p.unresolved:
            doc.gap(f"{p.name} 核心依据未完整落到可用引文，覆盖分母限于已确认部分。")
    if any(u.level == "维度" for p in x.products for u in p.core):
        doc.gap("有主张仅支持同维度对照，未计入直接覆盖率。")
    if s.unique == 0:
        doc.gap("未能核实可拆分的核心结果，本次只提供有依据的对照及量价判断。")
    if b.peak_week and b.peak_pct > 50:
        doc.next_checks.append(f"复核 {b.peak_week} 的活动、链接和供货。该周贡献超过半数，剔除后再比较常态销量。")
    doc.ask("谁覆盖了更多核心需求？", headline, "G")
    doc.ask("需要立即调整价格吗？", x.recommendations[0], "A")
    doc.ask("如何判断竞争压力是否加剧？", "".join(x.alerts), "T")
    return doc
