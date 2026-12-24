"""Evidence-bound findings for the optional two-period MR-05 report."""

from decimal import Decimal

from .brief import Finding, Writer, answer
from .catalog import canonical_hash, require
from .position_comparison import Metric, opposite
from .product_position import ProductChannel, ProductPlace, ProductPosition

_LABEL = {"units": "量", "revenue": "额"}
_GAP = {"no_previous": "没有完整对照窗", "incomplete": "本款未在两期逐周报齐量额",
        "no_peers": "两期报齐的只有本款"}
_SIGNALS = {"sales_share": "成交与份额反向", "rank_share": "名次与份额反向",
            "coverage_share": "观察与同款份额反向"}


def _number(value, suffix=""):
    return "未知" if value is None else f"{value:,.2f}{suffix}"


def _movement(value):
    if value is None:
        return "不可比"
    if not value:
        return "持平"
    direction = "升" if value > 0 else "降"
    amount = "不足0.01" if abs(value) < Decimal("0.01") else f"{abs(value):.2f}"
    return f"{direction}{amount}个百分点"


def _direction(place):
    c = place.comparison
    if c.status in _GAP:
        return _GAP[c.status] + "，不判相对升降"
    u, r = c.units.fixed_pp, c.revenue.fixed_pp
    if u is None and r is None:
        return "同款分母为零，不判升降"
    if c.opposite_metrics:
        return f"同款量额份额反向，量{_movement(u)}、额{_movement(r)}"
    if u is not None and r is not None and u * r > 0:
        return "同款量额份额均" + ("上升" if u > 0 else "下降")
    return f"同款量份额{_movement(u)}、额份额{_movement(r)}"


def _between(previous, current):
    return current if previous is None else previous + "→" + current


def _retail(row: ProductChannel):
    def sales(p):
        return (f"{_number(p.units, '台')}、{_number(p.revenue, '元')}"
                f"（量额各报{p.reported_volume_weeks}、{p.reported_revenue_weeks}周）")
    return "本款" + _between(row.previous and sales(row.previous), sales(row.retail)) + "。"


def _metric(place, metric):
    ledger = place.size
    change = getattr(place.comparison, metric)
    label = _LABEL[metric]
    unit = "台" if metric == "units" else "元"

    def observation(name, point):
        value = getattr(getattr(ledger, name), metric)
        return (f"{_number(value, unit)}、{_number(point.observed_share_pct, '%')}、"
                f"{point.observed_rank or '未知'}/{point.ranked_skus}")

    def fixed(name, point):
        total = getattr(ledger.growth, name + "_" + metric)
        return (f"{_number(total, unit)}、{_number(point.fixed_share_pct, '%')}、"
                f"{point.fixed_rank or '未知'}/{ledger.growth.matched_skus}")

    old, now = change.previous, change.current
    observed = _between(old and observation("previous", old), observation("current", now))
    result = f"观察{label} {observed}"
    if change.observed_pp is not None:
        result += "，份额" + _movement(change.observed_pp)
    if change.entered or change.exited:
        result += f"（可排名单进{change.entered}出{change.exited}）"
    if place.comparison.status == "comparable":
        pair = _between(fixed("previous", old), fixed("current", now))
        gain = change.rank_gain
        shift = "" if gain is None else ("，名次不变" if not gain else f"，净{'进' if gain > 0 else '退'}{abs(gain)}名")
        growth = _number(getattr(ledger.growth, metric + "_pct"), "%")
        result += f"。同款{label} {pair}，市场增速{growth}，份额{_movement(change.fixed_pp)}{shift}"
        for code in change.conflicts:
            if code == "sales_share":
                absolute = "减少" if change.product_change < 0 else "增加"
                relative = "上升" if change.fixed_pp > 0 else "下降"
                result += f"，本款销{label}{absolute}但份额{relative}"
            else:
                result += "，" + _SIGNALS[code]
    return result + "。"


def _opposing(base, place):
    return [label for key, label in _LABEL.items() if opposite(getattr(place.comparison, key).fixed_pp,
                                                              getattr(base.comparison, key).fixed_pp)]


def _signals(base, place):
    c = place.comparison
    opposite_base = _opposing(base, place)
    text = ["".join(opposite_base) + "份额与基础市场反向"] if opposite_base else []
    if c.opposite_metrics:
        text.append("量额份额反向")
    for key, label in _LABEL.items():
        text.extend(label + " · " + _SIGNALS[x] for x in getattr(c, key).conflicts)
    return "、".join(text)


def _order(place, base, metric):
    change = getattr(place.comparison, metric).fixed_pp
    total = getattr(place.size.growth, "current_" + metric)
    return (not _opposing(base, place), change is None, -abs(change or 0), -(total or 0), place.field)


def _window(labels):
    if not labels:
        return "未覆盖"
    return labels[0] if len(labels) == 1 else labels[0] + "至" + labels[-1]


def _channel(w, channel, rows, field, metric, retail_ref):
    base = rows[0][1]
    main = next(place for _, place in rows if place.field == field)
    ordered = sorted(rows[1:], key=lambda pair: _order(pair[1], base, metric))
    rest = [pair for pair in ordered if pair[1] != main]
    priority = [pair for pair in rows if pair[1] == main]
    if field:
        priority.append(rows[0])
    if rest:
        priority.append(rest.pop(0))

    def add(pair, label):
        i, place = pair
        name = place.label if not place.field else f"{place.label}（{place.field}）"
        detail = f"{_direction(place)}。授权{place.coverage.members}款，两期同款{place.size.growth.matched_skus}款。"
        other = "units" if metric == "revenue" else "revenue"
        detail += _metric(place, metric) + _metric(place, other)
        if against := _opposing(base, place):
            detail += "".join(against) + "份额与基础市场反向。"
        ref = w.cite(detail, f"/places/{i}", "MR-04 同渠道位置 " + place.size.evidence_sha256)
        refs = [ref, retail_ref]
        if against:
            refs.append(w.cite(base.label, f"/places/{rows[0][0]}", "基础市场 " + base.size.evidence_sha256))
        w.findings.append(Finding(label=f"{channel} · {label} · {name}", detail=detail, evidence_refs=refs,
                                  confidence="conditional" if place.comparison.status == "comparable" else "coverage"))

    for j, pair in enumerate(priority):
        add(pair, "主问" if not j else "核对")
    # Conflicting signals remain mandatory even if their full tables are not picked.
    alerts = [(i, p, message) for i, p in rest if (message := _signals(base, p))]
    if alerts:
        detail = "。".join(f"{p.field} {message}" for _, p, message in alerts) + "。"
        refs = [w.cite(detail, f"/places/{rows[0][0]}", "基础市场 " + base.size.evidence_sha256), retail_ref]
        refs.extend(w.cite(message, f"/places/{i}", "战场反例 " + p.size.evidence_sha256)
                    for i, p, message in alerts)
        w.findings.append(Finding(label=f"{channel} · 其他战场反例", detail=detail, evidence_refs=refs,
                                  confidence="conditional"))
    for pair in rest:
        add(pair, "战场")
    return f"{channel} · {main.label}，{_direction(main)}。"


def position_findings(result: ProductPosition, metric: Metric, field: str | None):
    w = Writer()
    member = result.product
    require(not field or any(x.code == field for x in member.fields), "请指定本款直接参与的战场编码")
    basis = (f"基础市场为{member.market}，有{len(member.fields)}个直接战场。" if member.market else
             "基础市场归属待核，只列本款成交。")
    identity = w.cite(basis, "/product", "MR-03 同版机型关系")
    time = (f"本期{_window(result.windows.current)}（{len(result.windows.current)}周），"
            f"对比期{_window(result.windows.previous)}。")
    window = w.cite(time, "/windows", "同版周表窗口")
    leads = []
    for j, row in enumerate(result.retail):
        name = row.channel
        evidence = canonical_hash(row.model_dump(mode="json"))
        ref = w.add(f"{name} · 本款成交", _retail(row), f"/retail/{j}", "BA-05 同款周成交 " + evidence)
        rows = [(i, p) for i, p in enumerate(result.places) if p.size.channel == name]
        if rows:
            leads.append(_channel(w, name, rows, field, metric, ref))
    if not result.retail:
        w.gaps.append("周表无授权渠道记录，无法核对成交或市场位置。")
        w.add("市场归属", basis, "/product", "MR-03 同版机型关系", "coverage")
    if not member.market:
        w.gaps.append(basis)
    summary = f"{member.model}，" + "".join(leads) + time + basis
    context = ("前期→本期，各行依次为市场成交、本款份额、名次/可排名数。观察含部分周，排名按该指标逐周报齐，"
               "同款限两期每周量额齐全。分母为零时份额未知，并列不代表领先。净名次变化不等于反超款数。"
               "名单进出不代表上市退市。渠道分列，重叠战场不相加，不作同档推断。")
    questions = (
        answer("为什么部分排名留空？", "观察排名须本款该指标每周报齐。同款排名另需两期量额完整且有其他可比款。", window),
        answer("为什么同一机型有多个份额？", "基础市场与直接战场分别取同渠道成员和成交，重叠战场的份额不能相加。", identity),
        answer("为什么名次改善而份额可能下降？", "名次按成交严格高于本款的机型数加一。份额还取决于同组总成交，二者可能反向。", identity, window),
    )
    return w, summary, context, questions
