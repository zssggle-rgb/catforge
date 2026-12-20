"""Fixed findings from the full CR-04 scope. Do not infer performance from coverage."""

from .brief import Writer, answer
from .strength_review import HIGH, LOW

LIMITS = ("同场同渠道对照。多场、跨档或多项价值可涉及同款，不能把这些成交和款数相加。",
          "资料只支持产品响应，缺同条件实测不能判性能优劣。观察份额不代表购买原因，未见成交也不能证明缺产品。")
ROOT = "/position_review"


def _counts(counts):
    return (f"高于基线{counts.get(HIGH, 0)}格、低于{counts.get(LOW, 0)}格、"
            f"接近{counts.get('balanced', 0)}格")


def _summary(r):
    totals = r.counts["at_five"]
    if not r.fields:
        return "当前范围没有已登记的战场，不能对照双方在同一战场的产品与成交。"
    if not r.positions:
        return "未取得同版同渠道的正式价带，不能排出价位强弱。以下核对各战场的产品与成交覆盖。"
    missing = sum(not b.positions for b in r.baselines)
    return (f"同场同渠道按我品销额份额比较，双方各至少三款，差距按未舍入值达到五个百分点才标记高低。"
            f"{len(r.positions)}格中{_counts(totals)}。另有{totals.get('insufficient', 0)}格样本或分母不足、"
            f"{totals.get('own_not_observed', 0)}格只见竞品、{totals.get('competitor_not_observed', 0)}格只见我品、"
            f"{totals.get('none_observed', 0)}格双方都无可分档成交。{missing}个战场渠道组合无发布价带。")


def _sensitivity(r):
    if not r.positions:
        return "无价带可重算。须先取得同版分界与分渠道机型周量额，再比较三、五、十个百分点和每侧四款门槛。"
    lost = sum(p.at_five in (HIGH, LOW, "balanced") and p.four_each == "insufficient" for p in r.positions)
    return (f"最低样本仍为每侧三款。门槛改为三个百分点时{_counts(r.counts['at_three'])}，"
            f"五个百分点时{_counts(r.counts['at_five'])}，十个百分点时{_counts(r.counts['at_ten'])}。"
            f"改为每侧至少四款、五个百分点时{_counts(r.counts['four_each'])}，另有{lost}格不再可比。")


def _baseline(r, b):
    f = r.fields[b.field_index]
    a, c = b.own, b.competitors
    share = (f"本场我品观察销额份额{b.own_share_pct:.2f}%。"
             if b.own_share_pct is not None and c.revenue_cells else "双方销额或分母不足，份额待核。")

    def side(label, skus, totals):
        if not skus:
            return f"本场授权名单未见{label}。"
        amount = f"{totals.revenue:,.2f}元" if totals.revenue is not None else "未知"
        return (f"{label}{len(skus)}款，观察销额{amount}，实报"
                f"{totals.revenue_cells}/{totals.expected_cells}个机型周。")

    return (f"{f.market}·{f.name}（{f.code}），{b.channel}。{share}"
            + side("我品", f.own_skus, a) + side("竞品", f.competitor_skus, c)
            + f"{len(b.no_observed_price_skus)}款没有可分档成交。")


def _position(p):
    counts = f"{p.band}，我品{len(p.own_skus)}款、竞品{len(p.competitor_skus)}款"
    result = {HIGH: "相对高", LOW: "相对低", "balanced": "接近基线"}[p.at_five]
    sensitive = []
    if p.at_ten != p.at_five or p.at_three != p.at_five:
        sensitive.append("调整份额门槛会改变判断")
    if p.four_each != p.at_five:
        sensitive.append("每侧四款时样本不足")
    return (counts + f"，我品占档内销额{p.own_share_pct:.2f}%，相差{p.gap_pp:+.2f}个百分点，{result}。"
            + ("，".join(sensitive) + "。" if sensitive else ""))


def _selection(r):
    if not r.priority:
        return []
    selected = [r.priority[0]]
    p = r.positions[selected[0]]
    if p.at_five not in (HIGH, LOW, "balanced"):
        return []
    if p.opposite:
        selected.append(p.opposite[0])
    for state in (LOW, HIGH):
        if not any(r.positions[i].at_five == state for i in selected):
            other = next((i for i in r.priority if r.positions[i].at_five == state), None)
            if other is not None:
                selected.append(other)
    return selected


def _example(r, f, p=None):
    left = set(p.own_skus if p else f.own_skus)
    right = set(p.competitor_skus if p else f.competitor_skus)
    options = []
    for v in f.values:
        one, two = left.intersection(v.own_skus), right.intersection(v.competitor_skus)
        if not one and not two:
            continue
        direct = (one | two).difference(v.no_linked_scheme)
        counter = p is not None and ((p.at_five == LOW and one) or (p.at_five == HIGH and two))
        key = (not counter, not (one and two), -len(direct), -len(one), -len(two), v.code)
        options.append((key, v, one, two))
    if not options:
        return "所列机型缺可核实的价值资料，不能认定产品没有响应。", []
    _, v, one, two = min(options, key=lambda t: t[0])
    a, b = one.difference(v.no_linked_scheme), two.difference(v.no_linked_scheme)
    text = (f"{v.name}有原文的我品{len(one)}款、竞品{len(two)}款，"
            f"其中同场同题方案分别覆盖{len(a)}款、{len(b)}款。")
    refs = []
    for role, ids in (("我品", a), ("竞品", b)):
        if ids:
            i, link = next((i, x) for i, x in enumerate(f.citations)
                           if x.value == v.code and x.sku in ids and x.solution)
            scheme = next(s for s in v.linked_schemes if s.solution_id == link.solution)
            text += f"{role}{r.models[link.sku]}有“{scheme.name}”的记录。"
            refs.append(i)
    if p and p.at_five == LOW and one:
        text += "我品份额偏低但已有响应，先核同条件适配、可售与价格。"
    elif p and p.at_five == HIGH and not a:
        text += "我品份额偏高，同题产品依据仍待补。"
    return text, refs


def _add_case(w, r, b_index, position=None):
    b = r.baselines[b_index]
    f = r.fields[b.field_index]
    p = r.positions[position] if position is not None else None
    detail = _baseline(r, b)
    if p:
        detail += _position(p)
    elif not b.positions:
        detail += "本渠道没有可用的发布价带。"
    else:
        detail += "以下核对本场产品覆盖，不据此判断价位强弱。"
    example, indices = _example(r, f, p)
    label = b.channel + (" · 相邻档反向" if p and p.opposite else " · 战场核对")
    path = f"{ROOT}/positions/{position}" if p else f"{ROOT}/baselines/{b_index}"
    first = w.add(label, detail + example, path, "同战场同渠道的授权机型和周成交", "conditional")
    refs = [first]
    if p:
        refs.append(w.cite(detail, f"{ROOT}/baselines/{b_index}", "含未分档观察成交的战场分母"))
    root = f"{ROOT}/fields/{b.field_index}"
    refs.append(w.cite(example, root, "我品与竞品的同题方案覆盖"))
    for i in indices:
        x = f.citations[i]
        refs.append(w.cite(x.quote, f"{root}/citations/{i}", "厂家原栏 " + x.source_id))
    w.findings[-1] = w.findings[-1].model_copy(update={"evidence_refs": tuple(refs)})
    return refs


def _overlap(r):
    if not r.repeated:
        return "未见同一渠道同向信号使用完全相同的我品名单。各战场仍可能重叠。"
    group = max(r.repeated, key=lambda g: (g.position == LOW, len(g.positions)))
    prefix = "相对低" if group.position == LOW else "相对高"
    labels = []
    for i in group.positions[:3]:
        p = r.positions[i]
        f = r.fields[r.baselines[p.baseline_index].field_index]
        labels.append(f"{f.code}·{p.band}")
    return (f"有{len(r.repeated)}组可合并核查。{group.channel}的{len(group.positions)}个{prefix}位置"
            f"涉及同一组{len(group.own_skus)}款我品，包括{'、'.join(labels)}。仅核查一次，份额仍用各自分母。")


def _cases(w, r):
    refs = []
    selected = _selection(r)
    for i in selected:
        refs.extend(_add_case(w, r, r.positions[i].baseline_index, i))
    shown = {r.baselines[r.positions[i].baseline_index].channel for i in selected}
    for channel in r.channels:
        if channel in shown:
            continue
        candidate = next((i for i in r.priority if r.baselines[r.positions[i].baseline_index].channel == channel
                          and r.positions[i].at_five in (HIGH, LOW, "balanced")), None)
        if candidate is not None:
            refs.extend(_add_case(w, r, r.positions[candidate].baseline_index, candidate))
            continue
        choices = [i for i, b in enumerate(r.baselines) if b.channel == channel]
        if choices:
            def scope_size(i):
                f = r.fields[r.baselines[i].field_index]
                return min(len(f.own_skus), len(f.competitor_skus)), len(f.questions)
            refs.extend(_add_case(w, r, max(choices, key=scope_size)))
    return refs


def describe_strength(page, query):
    r = page.position_review
    w = Writer()
    overlap = _overlap(r) if r.positions else ""
    core = w.add("全范围对照", _summary(r) + overlap, ROOT, "筛选后全部战场、渠道和发布价带", "conditional")
    if overlap:
        repeated = w.cite(overlap, ROOT + "/repeated", "同渠道、方向和完整我品名单")
        w.findings[-1] = w.findings[-1].model_copy(update={"evidence_refs": (core, repeated)})
    refs = _cases(w, r)
    relevant = {s for f in r.fields for s in f.questions}
    missing = {s for f in r.fields for s in f.without_value}
    pending = {s for f in r.fields for s in f.pending_review}
    detail = (f"匹配战场去重后{len(relevant)}款，{len(missing)}款无已确认价值，其中{len(pending)}款缺审阅。"
              f"基础市场范围另有{page.coverage.base_only}款只归到市场，不能由成交缺口推定产品缺位。")
    gap = w.add("产品资料与缺口", detail, ROOT + "/fields", "机型与同题价值覆盖", "coverage")
    sensitivity = w.add("换门槛再看", _sensitivity(r), ROOT + "/counts", "同批机型分别更换份额和款数门槛", "conditional")
    weak = next((r.positions[i] for i in r.priority if r.positions[i].at_five == LOW), None)
    if weak:
        b = r.baselines[weak.baseline_index]
        answer_low = _baseline(r, b) + _position(weak) + _example(r, r.fields[b.field_index], weak)[0]
    else:
        answer_low = "本次没有可确认的相对低份额位置，不能据此认定没有弱点。" + _summary(r)
    questions = (
        answer("哪些位置相对弱？", answer_low, core, *refs),
        answer("能据此判断缺产品吗？", detail + overlap + "还须核对缺报、在售与同题方案。",
               gap, *w.findings[0].evidence_refs, *refs),
        answer("调整份额和样本门槛会怎样？", _sensitivity(r), sensitivity),
    )
    w.gaps.extend(LIMITS)
    period = "、".join(page.windows.current)
    context = (f"观察周 {period}，{r.market or '全部基础市场'}，{r.field or '全部战场'}，"
               f"{'、'.join(r.channels)}，价带发布期{page.price_period or '待核'}。明细按战场分页，判断覆盖全部匹配场。")
    return w.finish(page, "战场强弱与产品布局", context,
                    "建议先核同一批机型的方案和缺报，再按同条件核价与可售性。", questions, query)
