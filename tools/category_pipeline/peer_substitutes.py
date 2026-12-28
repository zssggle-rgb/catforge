"""Product substitution by use, independent of graph admission and price monitoring."""
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite, log

from intake import require


@dataclass(frozen=True)
class Product:
    sku: str
    category: str
    brands: frozenset[str]
    model: str
    own: bool
    use: str
    form: str
    scale: float | None
    price: float | None
    features: frozenset[str]
    evidence: str
    uncertain: tuple[str, ...] = ()


@dataclass(frozen=True)
class Pick:
    sku: str
    scale_ratio: float | None
    price_ratio: float | None
    common: tuple[str, ...]
    conditions: tuple[str, ...]
    evidence: tuple[str, str]


def _ratio(x, y):
    return max(x, y) / min(x, y) if x and y else None


def _distance(a, b, price_weight):
    # Distances are ranking costs, never a probability or an approval threshold.
    size = _ratio(a.scale, b.scale)
    price = _ratio(a.price, b.price)
    cost = 0.0 if a.form == b.form else .40
    if a.category == "WASHER" and a.form != b.form:
        if "待核" in a.form or "待核" in b.form:
            cost = .12
        elif a.form.split("·")[0] == b.form.split("·")[0]:
            cost = .19
        elif "洗烘" in a.form and "洗烘" in b.form:
            cost = .26
        if ("·多筒或组合" in a.form) != ("·多筒或组合" in b.form):
            cost += .28
    cost += (2.5 if a.category == "TV" else 1.35) * (log(size) if size else .65)
    # Absence of a quote cannot count as an exact price match.
    cost += price_weight * (log(price) if price else (.90 if a.price else 0.0))
    cost += .09 * bool(b.uncertain)
    cost -= .045 * min(5, len(a.features & b.features))
    return cost


def _explain(a, b):
    size = _ratio(a.scale, b.scale)
    price = _ratio(a.price, b.price)
    conditions = list(dict.fromkeys(a.uncertain + b.uncertain))
    if a.form != b.form:
        conditions.append("形态或配置不同")
    if not size:
        conditions.append("主规格待补")
    elif size > 1.3:
        conditions.append("规格比超过1.30")
    if not price:
        conditions.append("成交价待补")
    elif price >= 2:
        conditions.append("跨两倍预算")
    return Pick(b.sku, size, price, tuple(sorted(a.features & b.features)),
                tuple(conditions), (a.evidence, b.evidence))


def rank_products(products: list[Product], targets: set[str], *, price_weight: float = .72
                  ) -> dict[str, list[Pick]]:
    """Rank distinct cross-brand alternatives sharing a specific purchasing use."""
    require(isfinite(price_weight) and price_weight >= 0, "价格权重无效")
    index = {}
    groups = defaultdict(list)
    for item in products:
        require(item.sku and item.sku not in index, "机型编码缺失或重复")
        require(item.category and item.brands and all(item.brands) and item.model
                and item.use and item.evidence, "机型身份、用途或证据缺失")
        for value in (item.scale, item.price):
            require(value is None or (isfinite(value) and value > 0), "规格或价格无效")
        groups[item.category, item.use].append(item)
        index[item.sku] = item
    require(targets <= index.keys(), "目标机型未载入")
    result = {}
    for sku in sorted(targets):
        a = index[sku]
        options = []
        for b in groups[a.category, a.use]:
            if a.brands & b.brands or (a.own and b.own) or a.sku == b.sku:
                continue
            options.append((_distance(a, b, price_weight), b.sku))
        picks = []
        ordered = sorted(options)
        while len(picks) < 3:
            best = None
            for score, candidate in ordered:
                if best and score > best[0]:
                    break
                b = index[candidate]
                siblings = [p for p in picks if p.brands & b.brands]
                if any(p.model == b.model for p in siblings):
                    continue
                # Keep one comparison that preserves a distinctive installation
                # when the other, closer options give up that capability.
                if (a.form == "移动" or "·壁挂" in a.form) and not any(
                        p.form == a.form for p in picks) and a.form != b.form:
                    score += .85
                # A small tie-break favors another brand over a near-identical sibling.
                key = score + .085 * len(siblings), candidate
                if best is None or key < best:
                    best = key
            if best is None:
                break
            picks.append(index[best[1]])
        result[sku] = [_explain(a, p) for p in picks]
    return result
