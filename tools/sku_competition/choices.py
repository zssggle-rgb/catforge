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


def _needs(product, rules):
    text = " ".join(product.positioning.get(k) or "" for k in ("title", "description"))
    return {name for name, pattern in rules.items() if re.search(pattern, text)}


def _tasks(product):
    # A task can have different technical responses. Keep the cited point on each side.
    by_task = {}
    for group in product.by_code.values():
        for reason in group:
            if not reason.source or not reason.quote or reason.benefit_conflict or reason.from_claim_review:
                continue
            for code in reason.tasks:
                if code and (code not in by_task or by_task[code].priority < reason.priority):
                    by_task[code] = reason
    return by_task


def _side(product, codes, tasks, omit_size):
    # Show the product's own priorities even if the two designs use disjoint task codes.
    priorities = {}
    for group in product.by_code.values():
        for reason in group:
            if (reason.priority and reason.source and reason.quote
                    and not reason.benefit_conflict and not reason.from_claim_review):
                priorities.setdefault(reason.source, reason)
    top = sorted(priorities.values(), key=lambda r: -r.priority)[:2]
    return dict(sku=product.sku, brand=product.row["品牌"], model=product.row["型号"],
                market=product.row["基础市场"], spec=product.row["原始规格"],
                size=None if omit_size else product.row.get("额定能力原值"),
                positioning=product.positioning,
                priorities=[dict(question=r.text, quote=r.quote, evidence_id=r.source) for r in top],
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


def shortlist(anchor, peers, groups, needs, market, cuts, prices, refs, disputed, excluded, limit=6):
    """Retrieve by offer, task or budget across the entire eligible pool. Never pad to a quota."""
    if not anchor.positioning:
        return []
    left = _tasks(anchor)
    focus = _needs(anchor, needs)
    queues = defaultdict(list)
    for peer in peers:
        if peer.sku in excluded or not peer.positioning:
            continue
        specs = {p.row["原始规格"] for p in (anchor, peer)}
        same_market = anchor.row["基础市场"] == peer.row["基础市场"]
        if not same_market and not any(specs.issubset(group) for group in groups):
            continue
        bundle = bool(anchor.declared_set and peer.declared_set)
        if (anchor.offer_conflicts or peer.offer_conflicts or anchor.declared_set or peer.declared_set) and not bundle:
            continue
        right = _tasks(peer)
        aims = sorted(focus & _needs(peer, needs))
        shared = sorted(left.keys() & right.keys(),
                        key=lambda k: (-min(left[k].priority, right[k].priority),
                                       -left[k].priority, -right[k].priority, k))
        quotes = {} if bundle else _quotes(anchor, peer, prices, refs, market, cuts)
        affordable = any(q["in_budget"] for q in quotes.values())
        conflict = anchor.sku in disputed or peer.sku in disputed
        limits = []
        if bundle:
            route = "洗烘套装方案"
            limits.append("仅比较双方明示套装的洗护方案，未核成交单元，不作整套价格、容量或主机替代判断")
        elif conflict:
            if not shared and not aims and not (same_market and affordable):
                continue
            route = "容量待核的用途比较"
            limits.append("容量来源冲突，屏蔽两端量值，不依赖升数、储量、安装尺寸或容量分档认定")
        elif aims:
            route = "同场景替代"
        elif affordable:
            route = "同预算选购" if len(specs) == 1 else "同预算不同方案"
        elif shared:
            route = "跨预算任务替代" if quotes else "缺价任务替代"
        else:
            continue
        if len(specs) > 1:
            limits.append("需接受产品形态或结构变化，核实使用和安装条件")
        if not bundle and not affordable:
            limits.append("仅在接受所列价差时比较" if quotes else "缺成对价格，仅判断用途")
        codes = shared[:2]
        item = Choice(anchor=_side(anchor, codes, left, bundle or conflict),
                      peer=_side(peer, codes, right, bundle or conflict), route=route,
                      limits=limits, prices=quotes, shared_tasks=codes, needs=aims)
        # Price and size order the review queue, never decide admission.
        a, b = (positive(item[k]["size"]) for k in ("anchor", "peer"))
        size = min(a, b) / max(a, b) if a and b else 0
        values = [(Decimal(q["anchor"]), Decimal(q["peer"])) for q in quotes.values()]
        price = max((min(x, y) / max(x, y) for x, y in values if max(x, y) > 0), default=0)
        quality = (-len(aims), not affordable, -bool(codes), -(size + price), -len(shared), peer.sku)
        queues[route].append((quality, item))

    # Interleave routes so a crowded price band cannot hide a different solution.
    ordered = [(i, score, item) for queue in queues.values()
               for i, (score, item) in enumerate(sorted(queue, key=lambda row: row[0]))]
    return [item for _, _, item in sorted(ordered, key=lambda row: row[:2])[:limit]]
