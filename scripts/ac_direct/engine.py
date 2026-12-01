"""Directional gates and score components for a target/candidate/market row."""

from dataclasses import dataclass, field
from fractions import Fraction

from .inputs import Product


@dataclass(frozen=True)
class Rules:
    version: str
    price: Fraction
    cooling: Fraction
    top: int
    weights: dict

    @classmethod
    def parse(cls, config):
        price, cooling = (
            Fraction(str(config[k])) for k in ("price_tolerance", "cooling_tolerance")
        )
        top = config["top_k"]
        weights = config["claim_weights"]
        if not (0 < price < 1 and 0 < cooling < 1 and isinstance(top, int) and top > 0):
            raise ValueError("invalid tolerance or top_k")
        if any(
            not topics or any(v <= 0 for v in topics.values())
            for topics in weights.values()
        ):
            raise ValueError("claim weights must be positive")
        return cls(config["version"], price, cooling, top, weights)


@dataclass(frozen=True)
class Price:
    target: Fraction
    peer: Fraction
    channels: tuple

    @property
    def delta(self):
        return self.peer / self.target - 1


def compare_price(target, peer, market=None):
    channels = target.trades.keys() & peer.trades.keys()
    if market is not None:
        for product in (target, peer):
            admitted = product.markets[market].admitted_channels
            if admitted is not None:
                channels.intersection_update(admitted)
    channels = tuple(sorted(channels))
    if not channels:
        return None
    a = b = weight = 0
    for ch in channels:
        aq, ap = target.trades[ch]
        bq, bp = peer.trades[ch]
        n = min(aq, bq)
        a += n * ap
        b += n * bp
        weight += n
    return Price(a / weight, b / weight, channels)


@dataclass
class Decision:
    status: str
    reason: str
    points: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    known: float = 0
    missing: float = 0
    rank: int = 0


def eligibility(target, peer, market, price, rules):
    if not target.brand or not peer.brand:
        return "待核", "品牌缺失"
    if price is not None and abs(price.delta) > rules.price:
        return "排除", "价格高出范围" if price.delta > 0 else "价格低出范围"
    forms_known = all(
        f and f not in {"未知", "-", "—"} for f in (target.form, peer.form)
    )
    if forms_known and target.form != peer.form:
        return "排除", "安装形态不同"
    if (
        target.cooling
        and peer.cooling
        and abs(peer.cooling / target.cooling - 1) > rules.cooling
    ):
        return "排除", "额定冷量超限"
    if target.thermal_type == "冷暖" and peer.thermal_type == "单冷":
        return "排除", "单冷对手无法承担目标机制热功能"
    if price is None:
        if target.markets[market].admitted_channels is not None:
            return "待核", "无共同入场成交渠道"
        return "待核", "无共同成交渠道"
    if not forms_known:
        return "待核", "形态缺失"
    if not target.cooling or not peer.cooling:
        return "待核", "额定冷量缺失"
    if target.thermal_type not in {"单冷", "冷暖"} or peer.thermal_type not in {
        "单冷",
        "冷暖",
    }:
        return "待核", "制冷制热类型缺失"
    a, b = target.markets[market], peer.markets[market]
    if any("混款" in f or "参数登记为否" in f for f in a.flags + b.flags):
        return "待核", "本款来源混款或战场与参数冲突"
    if not a.purchases or not b.purchases:
        return "待核", "入场购买理由证据缺失"
    if not a.purchases.keys() & b.purchases.keys():
        return "同场观察", "同场但已证实的购买理由不同"
    return "通过", ""


def overlap(a, b):
    return 20 * len(a & b) / (len(a) + len(b)) if a or b else None


def cover(a, b):
    return 10 * len(a & b) / len(a) if a else None


def capacity_points(target: Product, peer: Product):
    cooling = float(
        5 * min(target.cooling, peer.cooling) / max(target.cooling, peer.cooling)
    )
    if target.thermal_type == "单冷" or peer.thermal_type == "单冷":
        return cooling, 5 if target.thermal_type == peer.thermal_type else 0
    if not target.heating or not peer.heating:
        return cooling, None
    return cooling, float(
        5 * min(target.heating, peer.heating) / max(target.heating, peer.heating)
    )


def evaluate(target, peer, market, price, rules):
    status, reason = eligibility(target, peer, market, price, rules)
    if status == "同场观察":
        return Decision(
            status,
            reason,
            evidence={
                "target_purchases": sorted(target.markets[market].purchases),
                "peer_purchases": sorted(peer.markets[market].purchases),
            },
        )
    if status != "通过":
        return Decision(status, reason)
    a, b = target.markets[market], peer.markets[market]
    common = sorted(a.purchases.keys() & b.purchases.keys())
    a, b = a.for_directions(common), b.for_directions(common)
    a_tasks = {t for code in common for p in a.purchases[code] for t in p.tasks}
    b_tasks = {t for code in common for p in b.purchases[code] for t in p.tasks}
    weights = rules.weights.get(market, dict.fromkeys(a.claims, 1))
    expected = {t: w * a.claims[t][0] for t, w in weights.items() if t in a.claims}

    def comparable_topic(topic):
        left = {
            c
            for c, proofs in a.purchases.items()
            if any(topic in p.topics for p in proofs)
        }
        right = {
            c
            for c, proofs in b.purchases.items()
            if any(topic in p.topics for p in proofs)
        }
        # A single common purpose also permits comparing its supporting in-field
        # features. Multi-purpose markets require the same supported purpose.
        return bool(left & right) or (
            len(a.purchases) == len(b.purchases) == len(common) == 1
        )

    hits = {
        t: min(a.claims[t][0], b.claims[t][0]) * weights[t]
        for t in expected
        if t in b.claims and comparable_topic(t)
    }
    cooling, heating = capacity_points(target, peer)
    points = {
        "卖点": 20 * sum(hits.values()) / sum(expected.values())
        if expected and b.claims
        else None,
        "任务": overlap(a_tasks, b_tasks) if a_tasks and b_tasks else None,
        "客群": cover(a.audiences, b.audiences) if b.audiences else None,
        "场景": overlap(a.scenes, b.scenes) if a.scenes and b.scenes else None,
        "关注点": cover(a.concerns, b.concerns) if b.concerns else None,
        "制冷参数": cooling,
        "制热参数": heating,
        "成交规模": b.volume_points,
        "份额趋势": None,
        "价格": float(
            10 * min(price.target, price.peer) / max(price.target, price.peer)
        ),
    }
    missing = sum(
        (20 if k == "卖点" else 5 if k == "制热参数" else 10)
        for k, v in points.items()
        if v is None
    )
    evidence = {
        "purchase_matches": {
            c: {
                "label": a.purchases[c][0].label,
                "target": [[p.source, p.quote, p.prominence] for p in a.purchases[c]],
                "peer": [[p.source, p.quote, p.prominence] for p in b.purchases[c]],
            }
            for c in common
        },
        "tasks": sorted(a_tasks & b_tasks),
        "audiences": sorted(a.audiences & b.audiences),
        "scenes": sorted(a.scenes & b.scenes),
        "concerns": sorted(a.concerns & b.concerns),
        "claim_matches": {t: [a.claims[t][1], b.claims[t][1]] for t in sorted(hits)},
        "target_topics": sorted(expected),
        "matched_weights": hits,
    }
    return Decision(
        status,
        "",
        points,
        evidence,
        sum(v for v in points.values() if v is not None),
        missing,
    )
