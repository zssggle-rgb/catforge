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


def relationships(data, preview=False):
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
    if not preview and not forward and getattr(data, "matches", None) is not None and data.coverage:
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
    if not preview and not forward and ranked:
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
    labels = {"watch": "三周连续压力信号", "unavailable": "缺连续三周，无法判定",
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


def _channel(channel, row, detailed, own, peer, preview=False):
    t = row.review
    if not t:
        return channel + " " + _state(row)
    a, b = t.own.recent, t.competitor.recent
    ref = t.reference
    if not detailed:
        delta = f"，量份额变化{num(ref.own_units.delta_pp)}个百分点" if ref else ""
        return f"{channel}我品{name(own)} {units(a.previous.units)}→{units(a.current.units)}{delta}，{_state(row)}。"
    lines = [f"{channel}｜{_state(row)}。",
             f"{channel} 我品{name(own)} {movement(a)}。竞品{name(peer)} {movement(b)}。"]
    x, y = t.previous_own_premium_cny, t.current_own_premium_cny
    if x is not None and y is not None:
        lines.append(f"均价我品减竞品{num(x)}→{num(y)}元。")
    if ref:
        v, m = ref.own_units, ref.own_revenue
        lines.append(f"{ref.market}固定{ref.count}款销量变化{num(ref.growth_pct, '%')}。"
                     f"前四周→近四周→末周，我品量份额{_shares(v)}，额份额{_shares(m)}；"
                     f"竞品量份额{_shares(ref.peer_units)}（四周变化{num(ref.peer_units.delta_pp)}个百分点）。")
        if v.gap is not None and m.gap is not None:
            lines.append(f"按原份额折算我品差额{num(v.gap)}台、{num(m.gap / 10000)}万元，仅作参照。")
    else:
        lines.append("缺同市场完整八周样本，不能比较份额。")
    if row.pressure == "watch":
        latest = row.comparisons[-3:]
        lines.append("三周信号只来自以下两项差值连续下降，和前后四周均价变化分开判断。" + "、".join(f"{x.week} 我品减竞品{units(x.own_minus_other_units)}，"
                                       f"竞品减我品{num(x.other_minus_own_cny, '元')}" for x in latest))
    if preview:
        return "\n".join(lines)
    for side, facts in (("我品", t.own), ("竞品", t.competitor)):
        if facts.weeks:
            lines.append(side + "周成交 " + "、".join(
                f"{p.week} {units(p.units)}/{num(p.average_cny, '元')}" for p in facts.weeks))
    return "\n".join(lines)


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


def dynamic_lines(snapshot, data, priorities=None):
    preview = priorities is not None
    peer = data.relations.competitor
    if not peer:
        return [data.summary]
    p = read_business_performance(snapshot, Selector(role="competitor", value=peer.sku))
    lines = [name(peer) + "｜" + _price(data, p, preview), *relationships(data.relations, preview)]
    if data.products and not preview:
        signals = [r.pressure for prod in data.products for r in prod.channels.values()]
        lines.append(f"机型与渠道组合，三周触发{signals.count('watch')}组，"
                     f"未触发{signals.count('no_sustained_signal')}组，不可判{signals.count('unavailable')}组。")
    edges = {row.own.sku: {e.rationale.channel for e in (row.own_to_competitor, row.competitor_to_own)
                           if e and e.rationale and e.rationale.channel}
             for row in getattr(data.relations, "matches", ())}
    if not data.products:
        return lines + ["本版未命中关联款，不能排除竞争。"]
    first = next(iter(p.channel_trends.values()), None)
    if first:
        lines.append(period(first.recent) + "，分渠道观察。")
    if not preview:
        lines.append(data.summary)
    for item in sorted(data.products, key=lambda x: not x.matches_choices):
        if preview and not item.matches_choices and not any(r.pressure == "watch" for r in item.channels.values()):
            continue
        lines.append(name(item.own) + ("（有选购依据）" if item.matches_choices else "（仅榜单）"))
        for channel, row in item.channels.items():
            detail = item.matches_choices or row.pressure == "watch"
            if preview and not detail:
                continue
            direct = channel in edges.get(item.own.sku, set())
            if preview:
                if row.pressure == "watch":
                    priorities.append(f"{channel} {name(item.own)}与{name(peer)}有三周连续压力信号。")
                elif direct and row.review and _erosion(row.review.reference):
                    priorities.append(f"{channel} {name(item.own)}量额份额双降且末周未完全恢复，"
                                      f"可对照{name(peer)}，原因待查。")
            if row.review:
                t = row.review
                missing = [name(prod) for prod, facts in ((item.own, t.own), (peer, t.competitor))
                           if facts.recent.current.units is None or facts.recent.previous.units is None]
                if missing:
                    lines.append(channel + "缺完整四周对照的是" + "、".join(missing) + "，不能判断冲击。")
                    if preview:
                        continue
            if preview and not direct and row.pressure != "watch":
                continue
            label = channel if direct else channel + "（仅作经营对照，未核同渠道选购关系）"
            lines.append(_channel(label, row, detail, item.own, peer, preview))
            if detail and row.review and row.review.reference:
                alternative = _alternative(snapshot, item.own.sku, peer.sku, channel)
                if alternative:
                    lines.append(alternative)
    return lines


LIMIT = "上榜不等于销量受损。三周未触发不等于没有压力。仅上榜不表示缺成交。固定样本不等于全市场。成交不能证明转单或内部原因，缺周不补零，渠道不相加。"


def preview(snapshots, selection, q):
    if (selection.field != "competitor" or q.view != "dynamics" or len(selection.options) > 5
            or q.follow_up or not q.compact):
        return selection
    lines = []
    linked, others, signals = set(), set(), []
    priorities = []
    for opt in selection.options:
        snap = snapshots[opt.category_code]
        sub = q.model_copy(update={"competitor": opt.sku, "lookup": "sku"})
        data = read_competitor_dynamics(snap, sub)
        for product in data.products:
            (linked if product.matches_choices else others).add(product.own.sku)
            signals.extend(row.pressure for row in product.channels.values())
        lines.append("\n## " + opt.model)
        lines.extend(dynamic_lines(snap, data, priorities))
        snap.check_current()
    summary = (f"请确认完整型号或链接。共{len(selection.options)}款候选，去重关联{len(linked | others)}款我品，"
               f"其中{len(linked)}款有选购依据、{len(others - linked)}款仅榜单。按竞品、我品、渠道分开，"
               f"末三周触发{signals.count('watch')}组、未触发{signals.count('no_sustained_signal')}组、"
               f"资料不足{signals.count('unavailable')}组。不能自行选款，不合并销量。")
    opening = [summary]
    if priorities:
        opening.append("优先核查 " + "".join(priorities[:3]))
    opening.append("店铺采样日与周成交截止周分别列示。不同日期、不同链接的报价不能排出哪款最低，"
                   "两日之间一次调价也不能算连续降价。")
    return selection.model_copy(update={"manager_report": "\n".join([*opening, LIMIT, *lines])})


def competition_delivery(snapshot, data):
    if isinstance(data, DynamicsReport):
        return Delivery(data, "CR-07", "\n".join([*dynamic_lines(snapshot, data), LIMIT]))
    subject = data.own if isinstance(data, OwnCompetitors) else data.competitor
    return Delivery(data, "CR-05", "\n".join(
        [name(subject) if subject else "未定位机型", *relationships(data),
         "缺榜、未上榜和未建立选购关系须区分。原榜名次不代表实际威胁。"]))
