"""Read the existing directed choice links and rankings without inventing another score."""
from .analysis import Report
from .business_performance import read_business_performance
from .catalog import Selector
from .competitor_dynamics import DynamicsReport, read_competitor_dynamics
from .impact_report import _price_free
from .manager_brief import Delivery, movement, name, num, period, quote, units
from .own_competitors import OwnCompetitors


def _basis(row):
    reasons = []
    for edge, side in ((row.own_to_competitor, "我品→竞品"), (row.competitor_to_own, "竞品→我品")):
        if edge:
            detail = edge.rationale
            label = side + " " + "、".join(edge.types)
            if detail:
                label += " " + (detail.channel or "渠道未注明")
                if _price_free(detail.reason, detail.quote):
                    label += "。" + detail.reason
                elif _price_free(detail.decision.task, detail.quote):
                    label += "。" + detail.decision.task
            reasons.append(label)
    return "；".join(reasons)


def relationships(data):
    forward = isinstance(data, OwnCompetitors)
    if forward:
        choices = data.choices.rows if data.choices else ()
        ranked = data.rankings.rows if data.rankings else ()
    else:
        choices = getattr(data, "matches", ())
        board = data if isinstance(data, Report) else data.rankings
        ranked = board.comparisons if board else ()

    def partner(row):
        return row.competitor if forward else row.own

    linked = {partner(row).sku: (partner(row), _basis(row)) for row in choices}
    ranks = {}
    for row in ranked:
        notes = []
        for direction, side in ((row.own_to_competitor, "我品榜"), (row.competitor_to_own, "竞品榜")):
            if direction.status == "matched" and direction.pair:
                tied = "并列" if (direction.pair.tied or 1) > 1 else ""
                owner, candidate = (data.own, row.competitor) if forward else (row.own, data.competitor)
                if side == "竞品榜":
                    owner, candidate = candidate, owner
                notes.append(f"{name(candidate)}在{name(owner)}的榜单{tied}第{direction.pair.rank}")
        if notes:
            ranks[partner(row).sku] = (partner(row), "、".join(notes))
    result = []
    if not forward and getattr(data, "matches", None) is not None and data.coverage:
        c = data.coverage
        result.append(f"选购图两向已查，覆盖我品{c.covered_own}/{c.own_count}款。"
                      f"{c.own_to_competitor}款我品将该竞品列为备选，该竞品将{c.competitor_to_own}款我品列为备选，"
                      f"其中双向{c.mutual}款。")
    for key, (product, why) in linked.items():
        result.append(f"{name(product)} {ranks[key][1] if key in ranks else ''} {why}")
    others = [rank for sku, (_, rank) in ranks.items() if sku not in linked]
    if others:
        label = "仅原榜命中" if choices or getattr(data, "matches", None) is not None else "原榜命中"
        result.append(f"{label}{len(others)}款，" + "，".join(others))
    if not linked and not ranks:
        result.append("本次查询未命中可见关系，不能据此排除竞争。")
    if not forward and ranked:
        missing = sum(row.own_to_competitor.status == "board_missing" for row in ranked)
        result.append(f"{len(ranked)}款我品中{missing}款无原榜。"
                      + ("竞品侧无原榜。" if all(row.competitor_to_own.status == "board_missing"
                                                   for row in ranked) else ""))
    return result


def _shares(b):
    return "→".join(num(x, "%") for x in (b.previous_share_pct, b.current_share_pct, b.latest_share_pct))


def _erosion(ref):
    if not ref:
        return False
    shares = (ref.own_units, ref.own_revenue)
    return (all(item.delta_pp is not None and item.delta_pp < 0 for item in shares)
            and any(item.recovery == "below" for item in shares))


def _state(row):
    labels = {"watch": "三周连续压力信号", "unavailable": "末三周缺可比量价，无法判定",
              "no_sustained_signal": "三周未触发连续信号"}
    text = labels[row.pressure]
    ref = row.review.reference if row.review else None
    if not ref:
        return text + "，缺可比市场基准"
    vol, money = ref.own_units, ref.own_revenue
    if vol.delta_pp is None or money.delta_pp is None:
        return text + "，市场基数不足"
    if _erosion(ref):
        return text + "，我品量额份额双降且末周未完全恢复，先查在售、库存和活动权益"
    if vol.recovery == "restored":
        return text + "，我品末周量份额回到前期水平或以上，跟踪能否持续"
    return text + ("，我品四周量份额下滑" if vol.delta_pp < 0 else "，我品四周量份额未降")


def _channel(channel, row, own, peer):
    """Bind all period numbers to one model pair and channel, even for a missing side."""
    review = row.review
    if not review:
        return f"{channel} {name(own)}与{name(peer)}，{_state(row)}。"
    a, b = review.own.recent, review.competitor.recent
    parts = [f"{channel}｜我品{name(own)} {movement(a)}。竞品{name(peer)} {movement(b)}。"]
    x, y = review.previous_own_premium_cny, review.current_own_premium_cny
    if x is not None and y is not None:
        parts.append(f"均价我品减竞品{num(x)}→{num(y)}元。")
    ref = review.reference
    if ref:
        parts.append(f"{ref.market}固定{ref.count}款销量变化{num(ref.growth_pct, '%')}，"
                     f"我品量份额{_shares(ref.own_units)}，额份额{_shares(ref.own_revenue)}，"
                     f"竞品量份额{_shares(ref.peer_units)}。")
    parts.append(_state(row) + "。")
    if row.pressure == "watch":
        parts.append("三周信号依据为" + "、".join(
            f"{x.week} 我品减竞品{units(x.own_minus_other_units)}，竞品减我品{num(x.other_minus_own_cny, '元')}"
            for x in row.comparisons[-3:]) + "。")
    return "".join(parts)


def _price(data, performance, preview=False):
    if data.quote_changes:
        change = data.quote_changes[-1]
        a, b = change.previous, change.current
        history = ""
        for listing in performance.offers:
            if any(o.evidence_id == b.evidence_id for o in listing.observations):
                later = [o for o in listing.observations if o.day > b.day and o.day not in listing.conflicting_days]
                if later:
                    history = " 同链接后续采样（时点可能不同）" + "、".join(
                        f"{o.day} {num(o.low_hand_price_cny)}元" for o in later[:5]) + "。"
                break
        return (f"{b.platform} {b.shop} 同链接{b.goods_id or b.platform_sku}到手报价"
                f"{a.day} {num(a.low_hand_price_cny)}→{b.day} {num(b.low_hand_price_cny)}元，"
                f"变化{num(b.low_hand_price_cny - a.low_hand_price_cny)}元。仅为采价，不能确认持续或归因。" + history)
    return quote(performance, single=not preview)


def _alternative(snapshot, sku, peer, channel):
    if not snapshot.choices:
        return ""
    products = snapshot.catalog.products
    for (left, right), edge in sorted(snapshot.choices.edges.items()):
        if sku not in (left, right) or "直接竞品" not in edge.types:
            continue
        other = left if right == sku else right
        if other == peer or other not in snapshot.catalog.grant.competitors or not edge.rationale:
            continue
        if edge.rationale.channel != channel:
            continue
        perf = read_business_performance(snapshot, Selector(role="competitor", value=other))
        trend = perf.channel_trends.get(channel)
        if not trend:
            continue
        w = trend.recent
        if (w.average_change_cny is not None and w.average_change_cny < 0
                and w.units_growth_pct is not None and w.units_growth_pct > 0):
            return f"{channel}另有直接竞品{name(products[other])}降价且放量，{movement(w)}，也应核查。"
    return ""


def _choice_channels(data):
    return {row.own.sku: {e.rationale.channel for e in (row.own_to_competitor, row.competitor_to_own)
                          if e and e.rationale and e.rationale.channel}
            for row in getattr(data.relations, "matches", ())}


def _details(snapshot, data, *, multiple, priorities):
    peer = data.relations.competitor
    if not peer:
        return [data.summary]
    p = read_business_performance(snapshot, Selector(role="competitor", value=peer.sku))
    lines = [name(peer) + "｜" + _price(data, p, multiple)]
    if not data.products:
        return lines + ["本版未命中关联款，不能排除竞争。"]
    edges = _choice_channels(data)
    board = [name(item.own) for item in data.products if not item.matches_choices]
    if board:
        lines.append("仅榜单关联 " + "、".join(board) + "。")
    for item in sorted(data.products, key=lambda x: not x.matches_choices):
        for channel, row in item.channels.items():
            direct = channel in edges.get(item.own.sku, set())
            watch = row.pressure == "watch"
            review = row.review
            if watch:
                priorities.append(f"{channel} {name(item.own)}与{name(peer)}有三周连续压力信号。")
            elif direct and review and _erosion(review.reference):
                priorities.append(f"{channel} {name(item.own)}量额份额双降且末周未完全恢复，原因待查。")
            if multiple and not watch:
                if not item.matches_choices:
                    continue
                if review:
                    missing = [name(prod) for prod, facts in ((item.own, review.own), (peer, review.competitor))
                               if None in (facts.recent.current.units, facts.recent.previous.units)]
                    if missing:
                        lines.append(f"{channel} {name(item.own)}对{name(peer)}，{'、'.join(missing)}缺完整四周对照。")
                        continue
                if not direct and edges.get(item.own.sku):
                    continue
            tag = "选购关联" if direct else "仅经营对照" if item.matches_choices else "仅榜单"
            lines.append(_channel(f"{channel}（{tag}）", row, item.own, peer))
            if direct and review and review.reference:
                alternative = _alternative(snapshot, item.own.sku, peer.sku, channel)
                if alternative:
                    lines.append(alternative)
    return lines


def _report(snapshot, datasets, multiple=False):
    linked, others, signals, priorities, body = set(), set(), [], [], []
    for data in datasets:
        for item in data.products:
            (linked if item.matches_choices else others).add(item.own.sku)
            signals.extend(row.pressure for row in item.channels.values())
        body.extend(_details(snapshot, data, multiple=multiple, priorities=priorities))
    watch = signals.count("watch")
    known = signals.count("no_sustained_signal")
    unknown = signals.count("unavailable")
    conclusion = ("发现短期竞争压力信号，不能据此确认转单。" if watch else
                  "可比组未触发连续压力，不能认定竞品抢走销量。" if known else
                  "可比资料不足，不能判断销量是否受冲击。")
    head = [conclusion]
    if priorities:
        head.append("优先核查 " + "".join(dict.fromkeys(priorities[:3])))
    if multiple:
        head.append(f"共{len(datasets)}款候选，不能自行选款，销量不合并。请确认完整型号或链接。")
    head.append(f"去重关联{len(linked | others)}款我品，{len(linked)}款有选购依据，{len(others - linked)}款仅榜单。")
    if not multiple and getattr(datasets[0].relations, "coverage", None) and hasattr(datasets[0].relations, "matches"):
        c = datasets[0].relations.coverage
        head.append(f"选购图两向已查，{c.own_to_competitor}款我品将该竞品列为备选，"
                    f"该竞品将{c.competitor_to_own}款我品列为备选。")
    weeks = datasets[0].weeks[-3:]
    span = f"{weeks[0]}–{weeks[-1]}" if len(weeks) == 3 else "缺少连续周"
    head.append(f"末三周（{span}）按型号对和渠道共{len(signals)}组，触发{watch}组、未触发{known}组、资料不足{unknown}组。")
    first = next((r.review for d in datasets for p in d.products for r in p.channels.values() if r.review), None)
    if first:
        head.append(f"成交对比为{period(first.own.recent)}，份额依次为前四周、近四周、末周。")
    if multiple:
        head.append("按选购渠道和压力信号展开，另列缺报。不同日期和链接不能排出哪款最低。")
    checks = []
    if watch:
        checks.append("建议下周复核量差、价差是否继续同向变化。")
    if priorities:
        checks.append("建议先查相关渠道的在售、库存和活动权益。")
    if unknown:
        checks.append("建议补齐同渠道缺报周后再判断。")
    checks.append("建议核对同链接优惠条件及实际成交变化。")
    snapshot.check_current()
    return "\n\n".join([head[0], "".join(head[1:]), *body]), tuple(checks)


def preview(snapshots, selection, q):
    if (selection.field != "competitor" or q.view != "dynamics" or len(selection.options) > 5
            or q.follow_up or not q.compact):
        return selection
    # resolve() has already rejected cross-category ambiguities.
    snap = snapshots[selection.options[0].category_code]
    datasets = [read_competitor_dynamics(snap, q.model_copy(update={"competitor": opt.sku, "lookup": "sku"}))
                for opt in selection.options]
    report, checks = _report(snap, datasets, multiple=True)
    return selection.model_copy(update={"manager_report": report, "next_checks": checks})


def competition_delivery(snapshot, data):
    if isinstance(data, DynamicsReport):
        report, checks = _report(snapshot, [data])
        return Delivery(data, "CR-07", report, checks)
    subject = data.own if isinstance(data, OwnCompetitors) else data.competitor
    return Delivery(data, "CR-05", "\n".join(
        [name(subject) if subject else "未定位机型", *relationships(data),
         "缺榜、未上榜和未建立选购关系须区分。原榜名次不代表实际威胁。"]))
