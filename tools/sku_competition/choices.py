"""Independent shopping scenarios. These never change the direct substitution ranking."""
from collections import defaultdict
from decimal import Decimal
import re
from typing import TypedDict

from tools.sku_competition.matching import budget
from tools.sku_competition.purchase_fit import positive


class Choice(TypedDict):
    anchor: dict
    peer: dict
    route: str
    limits: list[str]
    prices: dict
    shared_tasks: list[str]
    needs: list[str]


def _citations(product):
    for group in product.by_code.values():
        for reason in group:
            if reason.source and reason.quote and not reason.benefit_conflict and not reason.from_claim_review:
                yield reason


def _slot(product, reason):
    # A compressed claim may omit an additional use in the cited manufacturer slot.
    return getattr(product, "cited_slots", {}).get(reason.source, "")


def _needs(product, rules):
    text = " ".join(product.positioning.get(k) or "" for k in ("title", "description"))
    signals = {name: 3 for name, pattern in rules.items() if re.search(pattern, text)}
    for r in _citations(product):
        if r.priority:
            for name, pattern in rules.items():
                if re.search(pattern, r.quote + " " + _slot(product, r)):
                    signals[name] = max(signals.get(name, 0), r.priority)
    return signals


def _tasks(product):
    # A task can have different technical responses. Keep the cited point on each side.
    by_task = {}
    for reason in _citations(product):
        for code in reason.tasks:
            if code and (code not in by_task or by_task[code].priority < reason.priority):
                by_task[code] = reason
    return by_task


def _side(product, codes, tasks, omit_size, patterns):
    # Show the product's own priorities even if the two designs use disjoint task codes.
    priorities = {}
    def quality(r):
        return (-sum(bool(re.search(p, r.quote + " " + _slot(product, r))) for p in patterns), -r.priority)
    for reason in sorted((r for r in _citations(product) if r.priority), key=quality):
        priorities.setdefault(reason.source, reason)
    top = list(priorities.values())[:2]
    return dict(sku=product.sku, brand=product.row["品牌"], model=product.row["型号"],
                market=product.row["基础市场"], spec=product.row["原始规格"],
                size=None if omit_size else product.row.get("额定能力原值"),
                positioning=product.positioning,
                priorities=[dict(question=r.text, quote=r.quote, evidence_id=r.source,
                                 description=_slot(product, r)) for r in top],
                tasks={k: dict(question=tasks[k].text, quote=tasks[k].quote,
                               evidence_id=tasks[k].source) for k in codes})


def _quotes(a, b, prices, refs, market, cuts):
    pairs = {}
    for channel in market["channels"]:
        left, right = (positive(prices.get((p.sku, channel))) for p in (a, b))
        if not left or not right or not all(refs.get((p.sku, channel)) for p in (a, b)):
            continue
        ok, _, note = budget(float(left), float(right), cuts, market)
        pairs[channel] = dict(anchor=f"{left:.2f}", peer=f"{right:.2f}", in_budget=ok,
                              difference=f"{right-left:+.2f}", note=note,
                              sources=[refs[a.sku, channel], refs[b.sku, channel]])
    return pairs


def _area(product):
    if product.comparison_range:
        return product.comparison_range
    # Accept only an explicit, unambiguous range. Do not infer floor area from cooling power.
    areas = {}
    evidence = [(r.source, r.quote) for r in _citations(product)]
    evidence.extend(getattr(product, "cited_slots", {}).items())
    for source, text in evidence:
        for lo, hi in re.findall(r"(?<![\d.])(\d+)\s*[-~～至–]\s*(\d+)\s*(?:㎡|m²|平方米|平米)", text):
            if 0 < int(lo) <= int(hi):
                areas[int(lo), int(hi)] = source
    if len(areas) != 1:
        return ()
    (low, high), source = next(iter(areas.items()))
    return low, high, source


def _room_condition(a, b, matched_spec=False):
    left, right = _area(a), _area(b)
    commercial = "商用|商铺|办公室|商店|店铺|酒店"
    for first, other in ((a, b), (b, a)):
        if re.search(commercial, first.positioning["title"]) and not (
                re.search(commercial, other.positioning["title"])
                or any(re.search(commercial, r.quote) for r in _citations(other))
                or any(re.search(commercial, t) for t in getattr(other, "cited_slots", {}).values())):
            return ""
    if not left or not right:
        if matched_spec and not any(re.search(commercial, p.positioning["title"]) for p in (a, b)):
            return "仅比较同规格下的舒适或使用方案，推荐面积待核，不得推断同一房间适配或同等冷暖能力"
        return ""
    low, high = max(left[0], right[0]), min(left[1], right[1])
    if low > high:
        return ""
    return f"仅比较推荐面积交集 {low:g}–{high:g} ㎡，制热另核。依据 {left[2]} 和 {right[2]}"


def shortlist(anchor, peers, groups, needs, market, cuts, prices, refs, disputed, excluded, limit=6, *,
              room=False, ranked=None):
    """Retrieve by offer, task or budget across the entire eligible pool. Never pad to a quota."""
    if not anchor.positioning:
        return []
    left = _tasks(anchor)
    focus = _needs(anchor, needs)
    queues = defaultdict(list)
    preferred = {}
    for peer in peers:
        if peer.sku in excluded or not peer.positioning:
            continue
        specs = {p.row["原始规格"] for p in (anchor, peer)}
        same_market = anchor.row["基础市场"] == peer.row["基础市场"]
        position = (ranked or {}).get(peer.sku)
        if not same_market and not position and not any(specs.issubset(group) for group in groups):
            continue
        bundle = bool(anchor.declared_set and peer.declared_set)
        if (anchor.offer_conflicts or peer.offer_conflicts or anchor.declared_set or peer.declared_set) and not bundle:
            continue
        right = _tasks(peer)
        signals = _needs(peer, needs)
        aims = sorted(focus.keys() & signals.keys())
        shared = sorted(left.keys() & right.keys(),
                        key=lambda k: (-min(left[k].priority, right[k].priority),
                                       -left[k].priority, -right[k].priority, k))
        quotes = {} if bundle else _quotes(anchor, peer, prices, refs, market, cuts)
        affordable = any(q["in_budget"] for q in quotes.values())
        conflict = anchor.sku in disputed or peer.sku in disputed
        limits = []
        if room:
            condition = _room_condition(anchor, peer, position and same_market and len(specs) == 1)
            if not condition:
                continue
            limits.append(condition)
        if bundle:
            route = "洗烘套装方案"
            limits.append("仅比较双方明示套装的洗护方案，未核成交单元，不作整套价格、容量或主机替代判断")
        elif conflict:
            if not shared and not aims and not (same_market and affordable):
                continue
            route = "容量待核的用途比较"
            limits.append("容量来源冲突，屏蔽两端量值，不依赖升数、公斤数、储量、安装尺寸或容量分档认定")
        elif aims:
            route = "同场景替代"
        elif affordable:
            route = "同预算选购" if len(specs) == 1 else "同预算不同方案"
        elif shared or position:
            route = "跨预算任务替代" if quotes else "缺价任务替代"
        else:
            continue
        if len(specs) > 1:
            limits.append("需接受产品形态或结构变化，核实使用和安装条件")
        if not bundle and not affordable:
            limits.append("仅在接受所列价差时比较" if quotes else "缺成对价格，仅判断用途")
        codes = shared[:2]
        patterns = [needs[name] for name in aims]
        item = Choice(anchor=_side(anchor, codes, left, bundle or conflict, patterns),
                      peer=_side(peer, codes, right, bundle or conflict, patterns), route=route,
                      limits=limits, prices=quotes, shared_tasks=codes, needs=aims)
        # Price and size order the review queue, never decide admission.
        a, b = (positive(item[k]["size"]) for k in ("anchor", "peer"))
        size = min(a, b) / max(a, b) if a and b else 0
        values = [(Decimal(q["anchor"]), Decimal(q["peer"])) for q in quotes.values()]
        price = max((min(x, y) / max(x, y) for x, y in values if max(x, y) > 0), default=0)
        overlap = sum(min(focus[name], signals[name]) for name in aims)
        quality = (-overlap, not affordable, -bool(codes), -(size + price), -len(shared), peer.sku)
        if position and not conflict and not bundle:
            preferred[peer.sku] = (position, item)
        direction = ""
        if ranked is not None and quotes and not affordable:
            direction = "加价" if all(x < y for x, y in values) else "低价" if all(x > y for x, y in values) else "分渠道"
        queues[route, direction].append((quality, item))

    # Interleave routes so a crowded price band cannot hide a different solution.
    ordered = [(i, score, item) for queue in queues.values()
               for i, (score, item) in enumerate(sorted(queue, key=lambda row: row[0]))]
    # Keep up to three existing rivals, then alternate between other ways to solve the task.
    selected = {sku: preferred[sku][1] for sku in sorted(preferred, key=lambda s: (preferred[s][0], s))[:3]}
    for _, _, item in sorted(ordered, key=lambda row: row[:2]):
        selected.setdefault(item["peer"]["sku"], item)
    return list(selected.values())[:limit]
