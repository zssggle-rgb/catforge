"""Calculate the commercial comparisons from the frozen trading ledger, never from prose."""
from decimal import Decimal as D, ROUND_CEILING, ROUND_HALF_UP
import re


def amount(value):
    number = D(value)
    return f"{number:,.0f}" if number == int(number) else f"{number:,.2f}"


def money(value):
    rounded = D(value).quantize(D(".01"), rounding=ROUND_HALF_UP)
    return f"{rounded:,.2f}元"


def difference(delta, labels, unit):
    return (labels[delta < 0] + amount(abs(delta)) + unit) if delta else "持平"


def position(price, other):
    delta = (D(price) - D(other)).quantize(D(".01"), rounding=ROUND_HALF_UP)
    return difference(delta, ("贵", "便宜"), "元")


def volume(units, other):
    return difference(D(units) - D(other), ("多售", "少售"), "台")


def pair(t):
    return money(t["price"]) + "\n" + amount(t["current"]) + "台"


def _weekly(t, i):
    return t["weekly_units"][i], t["weekly_prices"][i]


def _present(*nums):
    return all(v is not None for v in nums)


def compare_weeks(t, rival):
    own, other = (t["成交"][k] for k in ("P0", rival))
    periods = t["周期"]
    current = len(periods) // 2
    rows = []
    for i, week in enumerate(periods):
        u, price = _weekly(own, i)
        v, alternative = _weekly(other, i)
        if not _present(u, v, price, alternative):
            continue
        gap, lead = D(price) - D(alternative), D(u) - D(v)
        if gap < 0 and lead < 0:
            meaning = "价格更低，销量仍落后"
        elif gap > 0 and lead > 0:
            meaning = "价格更高，销量仍领先"
        elif gap > 0 and lead < 0:
            meaning = "价格更高，销量落后"
        elif gap < 0 and lead > 0:
            meaning = "价格更低，销量领先"
        else:
            meaning = "价格持平" if not gap else "销量相同"
        rows.append([("上期" if i < current else "本期") + "\n" + week,
                     money(price) + "\n" + amount(u) + "台", money(alternative) + "\n" + amount(v) + "台",
                     position(price, alternative) + "\n" + volume(u, v), meaning])
    return rows


def _without(t, start, skip):
    values = [_weekly(t, i) for i in range(start, len(t["weekly_units"])) if i != skip]
    if any(u is None or (D(u) and p is None) for u, p in values):
        return None
    units = sum(D(u) for u, _ in values)
    if not units:
        return None
    total = sum(D(u) * D(p) for u, p in values if D(u))
    return units, total / units


def outside_peak(t, key, peak):
    weeks, sales = t["周期"], t["成交"]
    start = len(weeks) // 2
    if peak not in weeks[start:]:
        return ""
    left, right = (_without(sales[k], start, weeks.index(peak)) for k in ("P0", key))
    if not left or not right:
        return ""
    u, p = left
    v, q = right
    before = D(sales["P0"]["current"]) - D(sales[key]["current"])
    if (u - v) * before < 0:
        meaning = "双方销量排名反转。"
    elif (p - q) * (u - v) > 0:
        meaning = "价格更低的一方反而少卖，调价前应先比较实际到手权益。"
    elif abs(u - v) < abs(before):
        meaning = "该周放大了双方的销量差距。"
    else:
        meaning = "其余各周合计的销量差距并未缩小。"
    return (f"双方同时扣除{peak}，本款售{amount(u)}台，均价约{money(p)}。"
            f"{t['型号'][key]}售{amount(v)}台，均价约{money(q)}。"
            f"本款{position(p, q)}，{volume(u, v)}。{meaning}")


def shares(t):
    sales = [t["成交"][k] for k in t["成交完整"]]
    own = t["成交"]["P0"]
    result = []
    if len(sales) > 1 and all(_present(s["previous"], s["current"]) for s in sales):
        a, b = (sum(D(s[k]) for s in sales) for k in ("previous", "current"))
        if a and b:
            result.append([f"本款与{len(sales)-1}款主要竞品",
                           f"合计销量从{amount(a)}台变为{amount(b)}台，本款销量占比从"
                           f"{D(own['previous'])/a:.2%}变为{D(own['current'])/b:.2%}。"])
    for item in t["固定样本"]:
        prev, now, last = item["own_share_pct"]
        if not _present(prev, now, item["previous"], item["current"]):
            continue
        label = re.sub(r"\[(\d+),\s*(\d+)\)(L|元)", r"\1\3至不足\2\3", item["label"])
        tail = f"末周占{last}%。" if last is not None else ""
        delta = D(now) - D(prev)
        change = difference(delta, ("上升", "下降"), "个百分点")
        result.append([label, f"{item['count']}款同档产品合计销量从{amount(item['previous'])}台变为"
                       f"{amount(item['current'])}台，本款占比从{prev}%变为{now}%，{change}。{tail}"])
    return result


def price_tests(t, scenarios, focus, *, alternatives=()):
    sales = t["成交"]
    own = sales["P0"]
    rows = []

    def add(label, p, u, target):
        if not _present(p, u, target) or not (D(p) > D(target) > 0 and D(u) > 0):
            return
        required = (D(p) * D(u) / D(target)).to_integral_value(rounding=ROUND_CEILING)
        rows.append([label, money(p) + " → " + money(target), amount(u) + "台 → " + amount(required) + "台",
                     "增加" + amount(required - D(u)) + "台"])

    cheaper = [k for k in t["成交完整"] if 0 < D(sales[k]["price"]) < D(own["price"])]
    if cheaper:
        nearest = max(cheaper, key=lambda k: D(sales[k]["price"]))
        largest = max(cheaper, key=lambda k: D(sales[k]["current"]))
        for k in dict.fromkeys([nearest, largest, min(cheaper, key=lambda k: D(sales[k]["price"]))]):
            add("本期 · " + t["型号"][k], own["price"], own["current"], sales[k]["price"])
    else:
        for scenario in scenarios:
            if not scenario.get("comparison_sku"):
                add("本期下调" + amount(scenario["cut"]) + "元", own["price"], own["current"], scenario["price"])
    for k in sorted(sales):
        if not k.startswith("P") or k == "P0" or k in cheaper:
            continue
        u, price = _weekly(own, -1)
        v, other = _weekly(sales[k], -1)
        if _present(u, v) and D(v) > 0 and (k == focus or not cheaper or D(v) >= D(u)):
            add("末周 · " + t["型号"][k], price, u, other)
    for key in alternatives:
        add("外围对照 · " + t["型号"][key], own["price"], own["current"], sales[key]["price"])
    # Only use a supplemental offer when it was selected for like-for-like pricing.
    for line in t["依据"].values():
        if not re.search(r"跟价|保住.*销|试价", line[0]):
            continue
        for key in dict.fromkeys(x for x in line[3] if re.fullmatch(r"X\d+", x)):
            if not re.search("不跟|不同用途|用途不同|不宜|不可比|规格不同", line[2]):
                add("外围对照 · " + t["型号"][key], own["price"], own["current"], sales[key]["price"])
    return rows


def changes(t, key):
    own, other = (t["成交"][k] for k in ("P0", key))
    u, p = _weekly(own, -1)
    v, q = _weekly(other, -1)
    if not _present(u, v, p, q, own["current"], other["current"], own["price"], other["price"]):
        return ""
    delta = D(other["current"]) - D(own["current"])
    diff = D(other["price"]) - D(own["price"])
    prior = ""
    if _present(other.get("previous"), own.get("previous")):
        before = D(other["previous"]) - D(own["previous"])
        if before * delta < 0:
            prior = f"对手上期{volume(other['previous'], own['previous'])}，本期{volume(other['current'], own['current'])}。"
        elif before and delta:
            if abs(delta) == abs(before):
                prior = f"两期销量均相差{amount(abs(delta))}台。"
            elif delta > 0:
                movement = "扩大" if delta > before else "收窄"
                prior = f"销量领先幅度从{amount(before)}台{movement}至{amount(delta)}台。"
            else:
                movement = "扩大" if delta < before else "缩小"
                prior = f"上期落后{amount(-before)}台，本期差距{movement}至{amount(-delta)}台。"
    detail = prior + f"末周比本款{position(q, p)}，{volume(v, u)}。"
    for ref, row in t["依据"].items():
        owners = {x.partition(".")[0] for x in row[3]} - {"P0"}
        if ref.startswith("7.") and owners == {key} and not re.search("缺报|缺周|补零|缺[0-9]+W|榜外不并入", row[2]):
            return detail + "\n" + row[2]
    if delta * (D(v) - D(u)) < 0:
        return detail + "末周销量排名与整期相反。"
    if diff * (D(q) - D(p)) < 0:
        return detail + "双方价格高低已经互换。"
    if diff > 0 and delta > 0:
        return detail + "整期对手在更高价位仍多卖，需比较同等权益下的产品吸引力。"
    if diff < 0 and delta < 0:
        return detail + "整期对手低价仍少卖，暂不以其均价为降价目标。"
    return detail


def outside_rivals(t):
    rows = []
    keys = [k for k in t["型号"] if k.startswith("X")]
    for key in sorted(keys, key=lambda k: D(t["成交"][k]["current"] or 0), reverse=True):
        name = t["型号"][key]
        sale = t["成交"][key]
        choices = [(n, r) for n, r in t["依据"].items() if n.startswith(("2.", "7."))
                   and key in r[3] and ("榜外" in r[0] or "观察" in r[0])]
        if not choices or not _present(sale["price"], sale["current"]):
            continue
        # Prefer the comparison that explains the specific product challenge.
        _, row = min(choices, key=lambda item: (sum(x.startswith("X") for x in item[1][3]), item[0]))
        owners = {x for x in row[3] if x in keys}
        explanation = row[1:3]
        if len(owners) > 1:
            # A single observation may contrast several sizes or brands.
            # Do not repeat another offer's terms under the current model.
            token = re.sub(r"\s", "", name.partition(" ")[2])
            named = [part for part in explanation if token and token in re.sub(r"\s", "", part)]
            if named:
                explanation = named
        rows.append([name, pair(sale), "\n".join(explanation)])
    return rows
