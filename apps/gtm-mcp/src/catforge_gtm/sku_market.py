"""Translate the selected channel's ledger into bounded commercial decisions."""
from .catalog import Record, Text
from .competition_metrics import Ledger, Trade
from .sku_trading import weakening


class Observation(Record):
    sku: Text
    role: Text
    finding: Text
    response: Text
    escalation: Text | None = None
    priority: int
    complete: bool


def _direction(t):
    if t.current is None or t.previous is None:
        return "销量缺少同期对照"
    if not t.previous and t.current:
        return "从上期无成交转为有成交"
    volume = "销量" + ("回落" if t.current < t.previous else "增长" if t.current > t.previous else "持平")
    if t.price_change is None:
        return volume
    price = "均价" + ("走高" if t.price_change > 0 else "回落" if t.price_change < 0 else "持平")
    return price + "、" + volume


def observe(own: Trade, peer: Trade, others: tuple[Trade, ...]):
    def view(role, message, next_step, priority, trigger=None):
        return Observation(sku=peer.sku, role=role, finding=message, response=next_step, escalation=trigger,
                           priority=priority, complete=not own.missing and not peer.missing)

    if peer.pressure == "watch" and weakening(peer) and weakening(own):
        return view("双方回落", "末周双方销量都在下降，相对差距变化尚不能说明对方在增量。",
                    "对比同期供货和活动结束时间，观察对手恢复销售后价差是否仍在扩大。", 6)
    if peer.pressure == "watch" and not (own.missing or peer.missing):
        return view("连续竞争压力", "近期双方的销量差和相对价格连续向对手有利的方向变化。",
                    "逐周对齐到手价、库存和活动时间，区分常规销售和短期促销。", 0,
                    "若同权益下对方仍拉开销量优势或继续追近，启动重点渠道专项复盘。")
    if peer.gap is None or own.current is None or peer.current is None:
        return view("产品跟踪", "近期缺少可比成交均价。", "保留产品比较，核实在售和报数情况。", 9)
    below = peer.gap > 0
    crosses = below and peer.previous_gap is not None and peer.previous_gap <= 0
    larger = peer.current > own.current
    up = peer.previous is not None and peer.current > peer.previous
    down = peer.previous is not None and peer.current < peer.previous
    falling = own.previous is not None and own.current < own.previous
    costly = peer.gap < 0
    price_up = peer.price_change is not None and peer.price_change > 0
    rebound = up and falling and larger
    start = ("成交均价从高于我品转为低于我品" if crosses and peer.previous_gap < 0
             else "成交均价从持平转为低于我品" if crosses else "成交均价低于我品")
    if below and (crosses or larger):
        if down and peer.price_change is not None and peer.price_change < 0:
            return view("价格防御", start + "，但均价下行期间销量也在回落。",
                    "先核对补贴、套装与安装权益。均价走低时销量仍未增长，跟价缺少支持。", 1 if crosses else 3,
                        "若价差维持且对方销量回升、我品常态成交走弱，评估局部促销。")
        return view("价格防御", start + "，" + _direction(peer) + ("，本期销量领先。" if larger else "。"),
                    "对齐同渠道同权益到手价，查清我品价差能对应哪些具体便利。", 1 if crosses or rebound else 3,
                    "若同权益下持续低价且对方相对销量走强，评估重点渠道的价格试验。")
    if rebound:
        pricing = "均价提高后仍比我品贵" if costly and price_up else "本期卖得比我品贵" if costly else "均价与我品持平"
        lead = "销量反超我品" if peer.previous <= own.previous else "销量领先我品"
        return view("增长跟踪", pricing + "，" + lead + "。对方增长的同时我品销量回落。",
                    "优先复盘在售链接、渠道活动与选购承诺，查清哪些做法值得借鉴。", 2,
                    "若非活动周仍能在不低于我品的价格下保持销量领先，专项复盘对方如何解释购买价值。")
    if larger and costly:
        most = len(others) > 1 and all(t.price is not None and peer.price >= t.price for t in others)
        biggest = len(others) > 1 and all(t.current is not None and peer.current >= t.current for t in others)
        role = "高价标杆" if most else "规模对手" if biggest else "高价对照"
        return view(role, _direction(peer) + "，本期成交均价和销量均高于我品。",
                    ("拆开产品组合和服务权益，研究本组最高价产品如何解释购买价值。" if most else
                     "仍是本组销量领先的竞品，优先对照双方争夺的购买理由。" if biggest else
                     "核对对方高价成交集中在哪些周，再研究同期产品组合和服务权益。"), 4,
                    "若保持较高价格且销量恢复增长，重新检视我品主推理由。" if down else None)
    if below:
        return view("低价观察", "成交均价更低，销量尚未超过我品。" + _direction(peer) + "。",
                    "跟踪价格优势能否转成持续的销量增长，再决定是否调整权益。", 5)
    if larger:
        return view("同价竞争", "成交均价持平，对方销量更多。" + _direction(peer) + "。",
                    "先查供货、页面承诺和渠道曝光差异。", 5)
    return view("产品对照", _direction(peer) + "，本期销量未超过我品。",
                "保留有启发的产品做法，暂不据此调整价格。", 7)


def market(book: Ledger):
    own, *peers = book.trades
    observations = sorted((observe(own, p, tuple(peers)) for p in peers), key=lambda o: (o.priority, o.sku))
    if any(o.priority == 0 for o in observations):
        decision = "先核对连续承压的渠道和实际到手价，再决定是否做小范围价格试验。"
    elif own.missing or own.price is None or not any(p.gap is not None and not p.missing for p in peers):
        decision = "缺少完整的同渠道成交对照，暂缓跟价判断。"
    elif any(p.gap and p.gap > 0 and not p.missing for p in peers):
        decision = "暂不全面跟价，先核对低价对手的实际成交权益。"
    else:
        decision = "在可比的成交记录中，尚无低价压力需要立即跟进。"
    detail = "我品" + _direction(own) + "。"
    if book.samples:
        before, now, last = book.samples[0].own_share_pct
        if None not in (before, now, last):
            if now > before and last < before:
                detail += "固定样本中的销量份额虽有提高，末周却低于前期，先看常态成交能否恢复。"
            elif now < before and last < before:
                detail += "固定样本中的销量份额走低，末周仍低于前期，优先排查可售库存和渠道资源。"
            elif now > before and last > before:
                detail += "固定样本中的销量份额上升，末周仍高于前期。"
    if book.peak_week and book.peak_pct > 50:
        detail += f"近期成交集中在{book.peak_week}，应单独复盘该周活动和供货，再看其他周的表现。"
    return observations, decision, detail
