"""Second look at a short ranking. Never use a top-k fallback or infer missing evidence."""
from dataclasses import dataclass
from decimal import Decimal
import re

from tools.sku_competition.purchase_fit import positive

CHANGE_FORM = "异形态同用途待核"


def recheck_size(sku, peers, disputed, minimum):
    """Return the usable count for a second look, or None when no search is needed."""
    if sku in disputed:
        # Preserve the existing raw shortfall audit. Widening cannot fix the anchor's own facts.
        return 0 if len(peers) < minimum else None
    usable = len(peers - disputed)
    return usable if usable < minimum else None


def form_candidate(anchor, peer, category):
    """Widen the search, never admission. Keep commercial, mixed and specialty units separate."""
    if anchor.offer_conflicts or peer.offer_conflicts:
        return ""
    left, right = (p.row["原始规格"] for p in (anchor, peer))
    if left == right:
        return ""
    a, b = (positive(p.row.get("额定能力原值")) for p in (anchor, peer))
    if a is None or b is None or min(a, b) < Decimal("0.9") * max(a, b):
        return ""
    if category == "FREEZER" and {left, right} <= {"立式冷冻柜", "小冷冻柜", "大冷冻柜"}:
        return f"仅比较家用冷冻用途，需接受收纳与开门方式变化（{left}、{right}）"
    if category == "REFRIGERATOR" and {left, right} <= {"两门", "三门", "对开门", "多门"}:
        return f"仅在门体及分区可替换时比较（{left}、{right}），不推断安装空间相同"
    if category == "WASHER" and {left, right} <= {"无 · 波轮", "有 · 波轮", "无 · 滚筒", "有 · 滚筒"}:
        return f"仅比较洗涤用途（{left}、{right}），不将不同结构或烘干能力视为相同"
    return ""


def washer_discrepancy(doc, field):
    """A numeric mismatch warrants review. Never infer units for the untyped raw field."""
    attr = doc["parameters"].get("P." + field, {})
    raw = positive(attr.get("raw"))
    primary = [s for s in doc["source_slots"].values() if s.get("slot") == 1]
    if not raw or not attr.get("evidence_id") or len(primary) != 1:
        return None
    title, source = primary[0].get("title") or "", primary[0].get("evidence_id")
    if not source or re.search(r"[+＋/／]|套装|组合|多筒|[双二三四]筒|烘干机|干衣机|烘干容量", title):
        return None
    values = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:公斤|千克|kg(?![a-z]))", title, re.I)
    if len(values) == 1 and positive(values[0]) and raw != Decimal(values[0]):
        return dict(field=field, raw=attr["raw"], source=attr["evidence_id"], manufacturer_kg=values[0],
                    primary_sources=[source], titles={source: title})
    return None


def declared_volume(doc, field):
    """Flag conflicting source numbers. Never silently change a frozen graph measurement."""
    attr = doc["parameters"].get("P." + field, {})
    raw = positive(attr.get("raw"))
    if not raw or not attr.get("evidence_id"):
        return None
    observations = {}
    for slot in doc["source_slots"].values():
        title = slot.get("title") or ""
        values = re.findall(r"(?<![\d.+])([1-9]\d{0,3})\s*(?:升|[Ll](?![A-Za-z]))", title)
        if len(values) == 1 and slot.get("evidence_id") and not re.search("冷冻室|冷藏室|抽屉|变温室|增容|[+＋]", title):
            observations[slot["evidence_id"]] = (slot["slot"], int(values[0]), title)
    # Secondary copy may describe a compartment or delivered hot water. Preserve it
    # for review, but it cannot corroborate or override the primary product title.
    primary = {v for slot, v, _ in observations.values() if slot == 1}
    if len(primary) == 1 and raw not in primary:
        return dict(field=field, raw=attr["raw"], source=attr["evidence_id"],
                    manufacturer_litres=next(iter(primary)),
                    primary_sources=sorted(k for k, (slot, _, _) in observations.items() if slot == 1),
                    titles={k: t for k, (_, _, t) in observations.items()})
    return None


@dataclass(frozen=True)
class Alternative:
    basis: str
    channels: tuple[str, ...]
    price_note: str = ""
    condition: str = ""


def category_alternative(anchor, peer, scope, matches, budgets, prices, rule):
    """Allow one trade-off at a time, with two independent proofs and paired prices."""
    if not rule or anchor.offer_conflicts or peer.offer_conflicts or len(matches) < 2:
        return None
    if not any(m.left.question in anchor.core or m.left.priority >= 1 or m.right.priority >= 1 for m in matches):
        return None
    a, b = (positive(p.row.get("额定能力原值")) for p in (anchor, peer))
    if not a or not b:
        return None
    same = anchor.row.get("原始规格") and anchor.row["原始规格"] == peer.row.get("原始规格")
    paired = {}
    for channel in budgets:
        left, right = (positive(prices.get((p.sku, channel))) for p in (anchor, peer))
        if left and right:
            paired[channel] = right / left
    if not paired:
        return None
    if scope in ("同市场，覆盖能力待核", "相邻规格，适用范围待核"):
        limit = (positive(rule.get("adjacent_screen_ratio")) if scope.startswith("相邻规格")
                 else same and positive(rule.get("capacity_ratio")))
        allowed = tuple(c for c in paired if budgets[c][0] is True)
        if (allowed and limit and max(a, b) <= min(a, b) * limit
                and any(m.left.tasks & m.right.tasks for m in matches)):
            return Alternative("共同任务下的规格取舍", allowed,
                               condition=f"仅比较共同任务，需接受规格量值从 {a} 到 {b}，不推断容量或性能相同")
        return None
    if not same or scope != "同基础市场" or min(a, b) < max(a, b) * Decimal(str(rule["near"])):
        return None
    if any(budgets[c][0] is True for c in paired):
        return None
    floor = positive(rule.get("saving"))
    inverse = positive(rule.get("upgrade_inverse"))
    saving = tuple(c for c, r in paired.items() if floor and floor <= r < 1 and budgets[c][0] is False)
    upgrade = tuple(c for c, r in paired.items() if inverse and 1 < r <= 1 / inverse and budgets[c][0] is False)
    if saving:
        return Alternative("同规格段跨价带低价替代", saving, f"低价替代，价格比至少 {floor}",
                           "需接受配置或定位差异，只按有原文的共同利益比较")
    if upgrade and any(m.left.tasks & m.right.tasks for m in matches):
        return Alternative("同规格段跨价带升级替代", upgrade, f"需接受加价，反向价格比至少 {inverse}",
                           "限共同任务及有成对报价的渠道，不能当作同预算")
    return None


def reconsider(anchor, peer, scope, matches, budgets, prices, market, category, *, discount_floor=None):
    """Use only independent, permitted, two-sided proofs returned by the normal matcher."""
    if not matches:
        return None
    paired = (category == "WASHER" and scope == "销售组合与单机事实待核"
              and anchor.declared_set and peer.declared_set
              and anchor.row["原始规格"] == peer.row["原始规格"])
    if (anchor.offer_conflicts or peer.offer_conflicts) and not paired:
        return None
    adjacent = category == "TV" and scope == "相邻规格，适用范围待核"
    changed = scope == CHANGE_FORM
    if scope != "同基础市场" and not (adjacent or paired or changed):
        return None
    a, b = (positive(product.row.get("额定能力原值")) for product in (anchor, peer))
    if a is None or b is None:
        return None
    close = min(a, b) >= Decimal("0.90") * max(a, b)
    important = [m for m in matches if (m.left.question in anchor.core or m.left.priority >= 1)
                 and m.right.priority >= 1]
    if not important:
        return None
    core = any(m.left.question in anchor.core or m.right.priority == 2 for m in important)
    channels = tuple(c for c, result in budgets.items() if result[0])
    if changed:
        if not (close and core and len(matches) >= 2 and (channels or all(v[0] is None for v in budgets.values()))):
            return None
        if category == "WASHER" and any(re.search("烘干|干衣|洗烘", r.name + r.standard)
                                        for m in matches for r in (m.left, m.right)):
            return None
        if any(m.left.tasks & m.right.tasks for m in important):
            return Alternative("近规格异形态共同任务", channels)
        return None
    if paired:
        # A washing component's "drying=无" says nothing about an accompanying dryer.
        # Use only like-for-like manufacturer offers. No component or bundle price is inferred.
        if close and len(matches) >= 2 and core and channels:
            return Alternative("双方厂家明示洗烘套装", channels,
                               "仅核对原SKU同周同渠道报价，不拆价，成交单元须独立核实",
                               f"本款 {anchor.declared_set}，候选 {peer.declared_set}。仅比较共同洗护利益，容量仅指洗涤部件")
        return None
    if channels or all(result[0] is None for result in budgets.values()):
        if close and (core or len(matches) >= 2):
            return Alternative("相邻屏幕尺寸与共同重要购买理由" if adjacent else "接近规格与双方重要购买理由", channels)
        return None

    # The cheaper direction may qualify even when the more expensive peer falls
    # just above a band boundary. Keep the actual directional budget unchanged.
    if adjacent or len(matches) < 2 or not core:
        return None
    # Use the category's own price bounds in both directions. A trade-up
    # requires the cheaper product to qualify in the reverse direction.
    ratio = positive(market.get("minimum_peer_price_ratio"))
    floor = positive(discount_floor) or ratio
    if ratio is None or floor is None:
        return None
    upgrades, savings = [], []
    for channel in budgets:
        left, right = (positive(prices.get((product.sku, channel))) for product in (anchor, peer))
        if not left or not right:
            continue
        if left < right and left >= right * ratio:
            upgrades.append(channel)
        elif right < left and right >= left * floor:
            savings.append(channel)
    if upgrades:
        return Alternative("同市场跨价带升级替代", tuple(upgrades),
                           "；".join(upgrades) + f"高于常规预算，须接受加价，反向价格比至少 {ratio}")
    if savings:
        return Alternative("同市场跨价带低价替代", tuple(savings),
                           "；".join(savings) + f"低于常规价带，同市场多项共同理由，价格比至少 {floor}")
    return None
