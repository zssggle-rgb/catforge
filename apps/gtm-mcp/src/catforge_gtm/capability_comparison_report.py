"""Evidence-bound PR-02 comparison, computed before paging."""

from typing import Literal

from .brand_capability_comparison import Comparison, Member, _distance
from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, canonical_hash, require
from .categories import RoutingError
from .conditions import Dimension
from .retail import WeeklyEdition
from .value_brief import _literals

FIELDS = {"refrigerator_type": "嵌入类型", "refrigeration": "制冷方式", "tem_control": "温控方式",
          "ice_maker": "制冰配置", "energy_level": "能效等级", "power_consumption": "耗电量",
          "refrigerating_capacity": "冷藏容量"}


class CapabilityReview(Record):
    question_id: Literal["PR-02"] = "PR-02"
    method_version: Literal["1.1"] = "1.1"
    version: Text
    scope: ProductScope
    brand: Text
    compare_brand: Text | None
    channel: Text
    weekly_edition: WeeklyEdition
    price_period: Text | None
    band_basis: Text | None
    source_methods: dict[Text, Text]
    comparison: Comparison
    selected_metric: Text
    configuration: Text | None
    offset: int
    members: tuple[Member, ...]
    next_offset: int | None
    summary: Text
    number_literals: dict[Text, Text] = {}


class CapabilityReviewReport(CapabilityReview, Presentation):
    pass


def _label(c):
    if not isinstance(c, Dimension):
        return "开门 90° 完整取出抽屉"
    axis = "宽度" if c.metric == "body_width" else "深度"
    return f"机身{axis}不超过 {c.maximum * (10 if c.unit == 'cm' else 1):f} 毫米"


def _numbers(c):
    return f"可核 {c.known}/{c.n} 款，达标 {c.passed}、不符 {c.failed}、未知 {c.unknown}"


def _cell(c, sides):
    b = c.bounds
    left, right = (s.brand for s in sides)
    text = (f"{c.market} · {c.band}，{left}{_numbers(b.left)}。{right}{_numbers(b.right)}。"
            f"两边至少各需 {b.left.threshold}、{b.right.threshold} 款可核。")
    if b.direction == "insufficient":
        choices = [(counts, brand) for counts, brand in ((b.left, left), (b.right, right))
                   if counts.known < counts.threshold]
        counts, brand = min(choices, key=lambda item: _distance(item[0]))
        return text + (f"{brand}样本不足三款，先扩大可核样本。" if counts.n < 3 else
                       f"先补{brand}的 {counts.threshold-counts.known} 款资料才可能达到该侧门槛。")
    text += (f"已知款的达标率分别为 {b.left.known_rate:.1%} 和 {b.right.known_rate:.1%}。"
             f"计入未知款后，前者减后者的差界为 {b.low_pp:.2f} 至 {b.high_pp:.2f} 个百分点。")
    if b.direction in ("left", "right"):
        text += f"{left if b.direction == 'left' else right}在此档达标覆盖较广。"
    else:
        text += "资料齐全且达标比例相同。" if b.direction == "equal" else "差界包含零，暂不能判断方向。"
    return text


def _change(c, roster):
    if c.sensitive:
        item = c.sensitive[0]
        m = roster[item.sku]
        effect = {"lost_threshold": "样本不再达到证据门槛，不能据此反判",
                  "reversed": "差异方向反转", "disappeared": "原方向不再成立",
                  "new_direction": "原先未能定向的结果发生变化"}
        return f"逐款移除有 {len(c.sensitive)} 款会影响判断。例如移走{m.brand} {m.model}，{effect[item.effect]}。"
    if c.stable:
        return "分别移除任意一款后，该档方向都保持。"
    return "逐款移除仍不能证实哪一侧更广。"


def _named(r, a):
    scope = {"left": a.sides[0].brand + "在这些共同档普遍达标覆盖更广。",
             "right": a.sides[1].brand + "在这些共同档普遍达标覆盖更广。",
             "local": "只能报告局部差异，不能推广到品牌全线。",
             "opposed": "不同档位方向相反，不能用一档代表全品牌。",
             "equal": "在这些共同档的已知达标比例一致。",
             "uncertain": "共同档的证据不能确定整体方向。",
             "no_common_band": "没有双方均有产品的共同档，不能作具名比较。"}
    detail = scope[r.scope]
    if r.priority is None:
        return detail
    detail += f"共同档 {len(r.cells)} 个，其中 {r.stable_count} 个有稳定方向。"
    c = r.cells[r.priority]
    detail += _cell(c, a.sides) + _change(c, a.roster)
    if r.counterexample is not None:
        detail += "反向例子见" + _cell(r.cells[r.counterexample], a.sides)
    return detail


def _grades(result, roster):
    if result.grades is None:
        return "没有同版价带依据，不能给相对等级。"
    n = result.grades
    text = (f"对同档全体其他款，领先 {n.get('leading', 0)}、相当 {n.get('comparable', 0)}、"
            f"落后 {n.get('lagging', 0)}、证据不足 {n.get('insufficient', 0)}、不可比 {n.get('not_comparable', 0)} 款。")
    if len(result.leading_skus) == 1:
        text += f"只有{roster[result.leading_skus[0]].model}领先，去掉该款就没有领先样例。"
    if result.lagging_skus:
        text += f"反例先核{roster[result.lagging_skus[0]].model}。"
    return text


def _limits(a, index):
    lines = []
    metric = a.conditions[index].metric
    for side in a.sides:
        result = side.results[index]
        line = side.brand + _numbers(result.counts) + "。"
        if result.failures:
            m = a.roster[result.failures[0]]
            check = m.checks[metric]
            evidence = check.observations[0].excerpt
            quote = f"原文「{evidence}」" if evidence and len(evidence) <= 90 else "详见该款原文"
            line += f"先核{m.model}，{quote}。"
            if check.excess is not None:
                line += f"超出上限 {check.excess:f} {check.condition.unit}。"
        lines.append(line)
    return "".join(lines)


def _series(a, index):
    text = ""
    for side in a.sides:
        row = side.results[index]
        text += f"{side.brand}有 {len(side.unknown_series)} 款系列待核。"
        if row.grades is None:
            continue
        if len(row.leading_examples) >= 2:
            text += f"跨系列有领先样例，涉及{'、'.join(row.leading_examples[:2])}等 {len(row.leading_examples)} 个确认系列。"
            if len(row.leading_examples) == 2:
                critical = next((s.leading[0] for s in row.series if len(s.leading) == 1), None)
                if critical:
                    text += f"若不计{a.roster[critical].model}这条样例，已有领先记录只覆盖一个确认系列。"
        elif row.leading_examples:
            text += f"只核到{row.leading_examples[0]}系列有领先样例。"
        else:
            text += "尚无已确认系列的领先样例。"
        for s in sorted(row.series, key=lambda r: (-len(r.leading), -len(r.lagging), r.name))[:2]:
            text += (f"{s.name}已评 {s.evaluated}/{len(s.skus)}，领先 {len(s.leading)}、"
                     f"落后 {len(s.lagging)}、未评 {len(s.unresolved)} 款。")
    return text + "没有已确认的旗舰名单，不能判断优势是否集中在旗舰。"


def _config(a, field):
    name = FIELDS[field] if field else "配置"
    if a.basis == "no_band_table":
        return f"缺同版分档，不能核对同档{name}分布。"
    if field in ("energy_level", "power_consumption"):
        return f"{name}缺少统一测试标准，不能比较。"
    if a.configurations:
        c = max(a.configurations, key=lambda r: (min(r.bounds.left.known, r.bounds.right.known),
                                                 r.bounds.left.known + r.bounds.right.known))
        unit = next(m.configurations[c.metric].unit for m in a.roster.values() if c.metric in m.configurations)
        return (f"{FIELDS[c.metric]}登记为「{c.registered_value}{unit or ''}」的覆盖。"
                + _cell(c, a.sides).replace("达标", "相符").replace("不符", "其他登记")
                + _change(c, a.roster) + "只比较同一登记值，不判技术性能。")
    if len(a.sides) == 1:
        values = [m.configurations[field].value for m in a.roster.values() if field in m.configurations]
        return f"{name}有 {len(values)}/{len(a.roster)} 款可核唯一登记。配置不代表性能高低。"
    return f"双方没有可核的同档{name}登记对照，不能推断技术强弱。"


def _scope(a, period):
    text = "、".join(f"{s.brand}授权 {len(s.skus)} 款" for s in a.sides)
    text += f"。品类另有 {a.unknown_brand_count} 款主品牌待核。"
    if a.basis == "no_band_table":
        return text + "缺同版价带表，没有同档名单和比较分母。只核各款原文，不给品牌排优劣。"
    text += f"分档业务周 {period}。"
    for s in a.sides:
        text += s.brand
        if s.common is not None:
            text += f"共同档 {len(s.common)} 款、单边档 {len(s.exclusive)} 款、"
        text += f"未分档 {len(s.unpriced)} 款。"
    return text + ("指定品牌只在同一基础市场的共同档比较。" if a.basis == "named" else
                   "每款与同档其余全部授权机型比较，可能包括同品牌其他款。")


def _page_skus(a):
    """Follow requested brand order even if the roster was loaded by band."""
    skus = tuple(sku for side in a.sides for sku in side.skus)
    require(len(skus) == len(set(skus)) and set(skus) == a.roster.keys()
            and all(a.roster[s].sku == s and a.roster[s].brand == side.brand for side in a.sides for s in side.skus),
            "授权品牌成员不完整或顺序不符")
    return skus


def describe_comparison(source, a, query):
    indices = {c.metric: i for i, c in enumerate(a.conditions)}
    selected = query.metric or a.conditions[0].metric
    if selected not in indices:
        raise RoutingError("请从所查条件中选择机型页指标。")
    start, stop = query.offset, query.offset + query.limit
    skus = _page_skus(a)
    if start >= len(skus):
        raise RoutingError("机型页超出本次授权范围。")
    scope = _scope(a, source.price_period)
    label = _label(a.conditions[indices[selected]])
    summary = f"{query.channel}，{scope}"
    if not query.conditions:
        summary += f"未指定机身上限，安装条件仅核{label}。"
    data = CapabilityReview(
        version=source.version, scope=source.scope, brand=a.sides[0].brand,
        compare_brand=a.sides[1].brand if len(a.sides) == 2 else None, channel=query.channel,
        weekly_edition=source.weekly_edition, price_period=source.price_period, band_basis=source.band_basis,
        source_methods={"PR-01": "1.0", "PR-06": "1.0"}, comparison=a, selected_metric=selected,
        configuration=query.configuration, offset=start, members=[a.roster[s] for s in skus[start:stop]],
        next_offset=stop if stop < len(skus) else None, summary=summary)
    data = data.model_copy(update={"number_literals": dict(_literals(data.model_dump(mode="json")))})
    w = Writer()

    def add(title, detail, paths, confidence="conditional"):
        ref = w.add(title, detail, paths[0], "同一授权主品牌及条件", confidence)
        refs = (ref, *(w.cite(detail, path, "同版成员与直接证据") for path in paths[1:]))
        w.findings[-1] = w.findings[-1].model_copy(update={"evidence_refs": refs})
        return refs

    base, roster = "/comparison/sides", "/comparison/roster"
    scope_refs = add("比较对象", scope, [base, "/comparison/basis"], "coverage")
    order = sorted(range(len(a.conditions)), key=lambda i: (not any(s.results[i].failures for s in a.sides),
                                                            i != indices[selected], i))
    for i in order:
        add(_label(a.conditions[i]), _limits(a, i),
            [f"{base}/{j}/results/{i}" for j in range(len(a.sides))] + [roster], "observed")
    reports = {}
    for j, r in enumerate(a.ranges):
        text = _named(r, a)
        refs = add("共同档 · " + _label(a.conditions[indices[r.metric]]), text, [f"/comparison/ranges/{j}", roster])
        reports[r.metric] = text, refs
    if a.basis != "no_band_table":
        for i, condition in enumerate(a.conditions):
            text = "".join(s.brand + _grades(s.results[i], a.roster) for s in a.sides)
            refs = add("全体同档 · " + _label(condition), text,
                       [f"{base}/{j}/results/{i}" for j in range(len(a.sides))] + [roster])
            reports.setdefault(condition.metric, (text, refs))
    if query.configuration or a.configurations:
        add("配置登记", _config(a, query.configuration), ["/comparison/configurations", roster])
    series = _series(a, indices[selected])
    series_refs = add("系列与旗舰 · " + label, series, [base, "/comparison/flagship_identification", roster], "coverage")
    m = data.members[0]
    check = m.checks[selected]
    state = {"pass": "原文符合条件", "fail": "原文不符合条件", "unknown": "同条件原文待核"}[check.status]
    add("本页机型", f"{m.brand} {m.model}，{label}，{state}。", ["/members/0"])
    w.gaps.extend(["明确不符可能同时落在任一相对等级中。未知不能当失败，安装还需核对预留和安装图。",
                   "单款等级按同档全体其余款计算，具名差界只比较指定双方。系列样例不证明品牌全线或长期领先。"])
    if data.offset or data.next_offset is not None:
        w.gaps.append(f"以全部授权成员研究。本页明细从第 {start+1} 款开始，共 {len(skus)} 款。")
    text, refs = reports.get(selected, ("缺同版价带表，不能判断移除后的相对强弱。", scope_refs))
    questions = (
        answer("这次的同档对手指谁？", scope, *scope_refs),
        answer("拿掉一款后差异还成立吗？", label + "。" + text, *refs),
        answer("能说旗舰或多个系列都领先吗？", label + "。" + series, *series_refs),
    )
    meta = w.finish(data, "品牌产品优势与短板", "按授权主品牌、渠道和相同使用条件核查。",
                    "建议先核有明确限制的型号及同档原文，再补关键系列和旗舰登记。", questions, query)
    return CapabilityReviewReport(**data.model_dump(), **meta)


def collect_comparison_pages(first, query, fetch, *, limit=15):
    """Reject page substitutions, including a different opponent, version or condition."""
    require(query.capability_insights and query.offset == 0 and query.version in (None, first.version)
            and 1 <= limit <= 15, "请从同版能力研究首页开始")
    rows, page = [], first
    expected = _page_skus(first.comparison)
    baseline = first.model_dump(include=set(CapabilityReview.model_fields) - {
        "offset", "members", "next_offset", "number_literals"})
    while True:
        require(page.model_dump(include=set(baseline)) == baseline and page.offset == query.offset == len(rows)
                and not page.reply, "品牌能力页范围、版本或顺序不一致")
        raw = page.model_dump(mode="json")
        signature = ["suggestions-v1", "CapabilityReview", {k: raw[k] for k in CapabilityReview.model_fields},
                     query.model_dump(mode="json", exclude={"ai", "follow_up", "version"}),
                     raw["report"], raw["follow_ups"], raw["provenance"]["evidence"]]
        require(canonical_hash(signature) == page.analysis_id, "品牌条件或来源不一致")
        require(page.members == tuple(first.comparison.roster[s] for s in expected[query.offset:query.offset+query.limit]),
                "品牌机型页重复或缺失")
        rows.extend(page.members)
        offset = len(rows) if len(rows) < len(expected) else None
        require(page.next_offset == offset, "品牌机型页缺页或错位")
        if offset is None:
            return tuple(rows)
        query = query.model_copy(update={"version": first.version, "offset": offset, "limit": limit})
        page = fetch(query)
