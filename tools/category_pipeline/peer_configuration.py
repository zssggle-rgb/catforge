"""Recheck the three visible seats together against evidenced, same-task configurations."""
from dataclasses import dataclass
from itertools import product
import re

from peer_board import Review, ratio


FIELDS = {
    "AC": ("temperature",), "TV": ("oled", "miniled"),
    "ELECTRIC_WATER_HEATER": ("heating_method",), "RANGE_HOOD": ("product_style",),
    "WASHER": ("drying", "drying_type"), "REFRIGERATOR": ("refrigerator_type", "refrigeration"),
    "FREEZER": (),
}
SCALE = {"TV": 1, "ELECTRIC_WATER_HEATER": 1, "AC": 1.05}
LABELS = dict(temperature="冷暖能力", oled="OLED", miniled="Mini LED", heating_method="加热方式",
              product_style="烟机形态", drying="洗烘功能", drying_type="烘干方式",
              refrigerator_type="嵌入方式", refrigeration="制冷方式", form="产品形态")


def value(rv, k, field):
    if field == "form":
        return rv.products[k].form
    raw = rv.nodes.get(k, {}).get("parameters", {}).get("P."+field, {}).get(
        "raw", rv.data["attributes"].get(k, {}).get(field))
    return None if raw in (None, "", "-", "--", "未知", "待核") else str(raw)


def difference(rv, k, j):
    for field in FIELDS[rv.code]:
        x, y = value(rv, k, field), value(rv, j, field)
        if not x or not y or x == y:
            continue
        if field == "refrigerator_type" and "常规" not in (x, y):
            continue
        return field
    if rv.code in ("TV", "FREEZER", "REFRIGERATOR") and rv.products[k].form != rv.products[j].form:
        return "form"
    return None


@dataclass(frozen=True)
class Fit:
    sku: str
    price: float
    size: float
    weeks: int
    topics: tuple[str, ...]

    def improves(self, old):
        return (self.price <= min(1.20, old.price) and self.size <= old.size
                and self.weeks >= max(2, old.weeks) and len(self.topics) >= max(1, len(old.topics)))


def measure(rv, k, j):
    a, b = rv.products[k], rv.products[j]
    x, y = (rv.data["prices"].get(s, {}).get("cells", {}) for s in (k, j))
    weeks = {w[0] for w in x.keys() & y.keys() if (ratio(x[w], y[w]) or 2) <= 1.30}
    return Fit(j, ratio(a.price, b.price) or 0, ratio(a.scale, b.scale) or 0,
               len(weeks), tuple(sorted(rv.lead[k] & rv.lead[j])))


def comparable(rv, k, j, field):
    a, b = rv.products[k], rv.products[j]
    if rv.excluded(k, j) or a.use != b.use or a.form != b.form or difference(rv, k, j):
        return False
    if (ratio(a.scale, b.scale) or 2) > SCALE.get(rv.code, 1.1):
        return False
    required = {"REFRIGERATOR": ("door_class", "refrigerator_type"),
                "AC": ("temperature", "energy_level", "if_sus")}.get(rv.code, (field,))
    if not all(value(rv, k, f) and value(rv, k, f) == value(rv, j, f) for f in required):
        return False
    if rv.code == "RANGE_HOOD":
        try:
            x, y = (float(value(rv, s, "max_pressure")) for s in (k, j))
        except (ValueError, TypeError):
            return False
        return min(x, y) > 0 and ratio(x, y) <= 1.2
    return True


def _options(rv, k, old, field, pool):
    for t in pool:
        if not comparable(rv, k, t, field):
            continue
        opt = measure(rv, k, t)
        if not opt.price or opt.weeks < 2:
            continue
        if opt.improves(old):
            yield 0, opt
        elif rv.code == "AC" and value(rv, k, "temperature") == "冷暖" and opt.price <= 1.20:
            # Cooling-only cannot provide heating, even with overlapping selling points.
            yield 1, opt
        elif opt.price <= 1.22 and opt.price <= old.price + .02 and opt.weeks >= old.weeks - 1:
            # A second choice is only used if several seats need the very same challenger.
            if opt.topics or (not old.topics and rv.code == "TV" and
                              value(rv, k, "wlnew") and value(rv, k, "wlnew") == value(rv, t, "wlnew")):
                yield 2, opt


def _priority(rv, k, old, opt):
    common = len(set(old.topics).intersection(opt.topics))
    same = bool(rv.products[old.sku].brands & rv.products[opt.sku].brands)
    return (opt.price + opt.size - .04 * common - .025 * min(len(opt.topics), 4)
            - .015 * opt.weeks - .01 * same)


def _market_fit(rv, k, old, field, outside):
    """When the strongest profiled choice is taken, check current market observations."""
    for j in sorted(outside):
        if not comparable(rv, k, j, field):
            continue
        opt = measure(rv, k, j)
        if not opt.price or opt.price > min(1.15, old.price) or opt.weeks < max(2, old.weeks - 1):
            continue
        if opt.size > old.size or len(rv.products[k].features & rv.products[j].features) < 2:
            continue
        text = " ".join(rv.data["passages"].get(j, {}).values())
        if rv.code == "TV" and value(rv, j, "miniled") == "否" and re.search("mini[ -]?led", text, re.I):
            continue
        if not text and opt.weeks < 3:
            continue
        yield opt


def changes(rv: Review, k: str, before: list[str], signed: str | None, outside=frozenset()) -> dict:
    """Maximize strict improvements first. One candidate can fill at most one position."""
    if k not in rv.nodes:
        return {}
    choices, details = {}, {}
    for i, j in enumerate(before):
        field = difference(rv, k, j)
        if not field or j == signed:
            continue
        old = measure(rv, k, j)
        if not old.price:
            continue
        options = sorted(_options(rv, k, old, field, rv.nodes.keys() - set(before)),
                         key=lambda x: (x[0], _priority(rv, k, old, x[1]), x[1].sku))
        if not options or options[0][0] == 2:
            continue
        # At most two better options can be occupied by the other positions.
        choices[i] = options[:3] + [(4, old)]
        details[i] = (field, old, [o.sku for level, o in options if level < 2])
    if not choices:
        return {}

    def cost(assignment):
        weak = sum(level == 4 for level, _ in assignment)
        relaxed = sum(level in (2, 3) for level, _ in assignment)
        loss = sum(_priority(rv, k, details[i][1], opt) for i, (_, opt) in zip(choices, assignment))
        new = list(before)
        for i, (level, opt) in zip(choices, assignment):
            new[i] = opt.sku
            if level == 3 and not rv.data["passages"].get(opt.sku):
                loss += .1
        brands = [rv.products[t].brands for t in new]
        return (weak+relaxed, weak, sum(level == 3 for level, _ in assignment),
                bool(brands[0] & brands[1] & brands[2]), round(loss, 6),
                tuple(level for level, _ in assignment), tuple(opt.sku for _, opt in assignment))

    def best():
        possible = (a for a in product(*choices.values()) if len({opt.sku for _, opt in a}) == len(a))
        return min(possible, key=cost)

    selected = best()
    if outside and any(level == 4 for level, _ in selected):
        for i, (field, old, _) in details.items():
            market = _market_fit(rv, k, old, field, outside - set(before))
            options = sorted(market, key=lambda o: (_priority(rv, k, old, o), o.sku))
            choices[i].extend((3, o) for o in options[:3])
        selected = best()
    # Put the best evidenced option first when several changed seats are interchangeable.
    if len(choices) > 1 and all(level != 4 for level, _ in selected):
        ordered = sorted(selected, key=lambda x: (x[0], x[1].price, x[1].sku))
        if all(opt in choices[i] for i, opt in zip(choices, ordered)):
            selected = ordered
    result = {}
    for i, (level, opt) in zip(choices, selected):
        field, old, candidates = details[i]
        result[i] = dict(field=field, previous=old.sku, selected=opt.sku, candidates=candidates,
                         basis=("同配置近价", "制热能力", "同配置次选", "市场同配置", "候选已占用")[level],
                         shared=list(opt.topics), near_weeks=opt.weeks, price_ratio=opt.price,
                         scale_ratio=opt.size)
    return result


def explain(rv, k, j, change, outside):
    notes = []
    if change and change["selected"] != change["previous"]:
        f = change["field"]
        title = LABELS[f]
        notes.append(f"两款登记{title}均为{value(rv, k, f)}，近四周有{change['near_weeks']}周同渠道价格接近")
    else:
        f = difference(rv, k, j)
        if f == "temperature" and "单冷" in (value(rv, k, f), value(rv, j, f)):
            notes.append("仅比较夏季制冷，单冷款不支持制热")
        elif f:
            notes.append(f"登记{LABELS[f]}有别，{value(rv, k, f)}与{value(rv, j, f)}")
    for sku, label in ((k, "本款"), (j, "对方")):
        passages = rv.data["passages"].get(sku, {})
        if sku in outside:
            if rv.products[sku].own:
                notes.append(label + "为同品牌补充机型，未列入正式我品名单")
            if not passages:
                notes.append(label + "缺商详卖点，仅据登记与市场数据比较")
        if rv.code == "REFRIGERATOR" and value(rv, sku, "refrigerator_type") == "常规":
            if any(re.search("平嵌|零嵌|嵌入|无缝嵌", v) for v in passages.values()):
                notes.append(label + "登记常规，商详提及嵌入，安装需核预留间隙")
        if rv.code == "TV" and value(rv, sku, "miniled") == "否":
            if any(re.search("mini[ -]?led", v, re.I) for v in passages.values()):
                notes.append(label + "登记非 Mini LED，商详提及该技术，需核具体版本")
    return "。".join(notes)
