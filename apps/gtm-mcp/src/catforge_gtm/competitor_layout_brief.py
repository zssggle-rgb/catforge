"""Evidence-bound brand layout findings for CR-01."""

from .brief import Writer, answer

LIMITS = ("战场可重叠，关联销额不能相加或解释成购买原因。渠道分列，未分档的观察销额仍在品牌分母内。",
          "客群和价值来自厂家与选购资料，不能推定实际购买者、实测效果或长期策略。")


def _short(items, limit=2):
    names = list(items)
    return "、".join(names[:limit]) + (f"等{len(names)}项" if len(names) > limit else "")


def _rank(groups, ranking):
    if not ranking.first:
        return "无正销额可排名"

    def tier(indices, pct):
        labels = _short(f"{groups[i].market}·{groups[i].name}" for i in indices)
        return ("并列" if len(indices) > 1 else "") + f"{labels}（{pct:.2f}%）"

    lead = groups[ranking.first[0]]
    first = tier(ranking.first, ranking.first_pct)
    size = f"首项覆盖{len(lead.skus)}款，其中{len(lead.positive_skus)}款有正销额"
    other = "，次位为" + tier(ranking.second, ranking.second_pct) if ranking.second else "，没有次位可比"
    return f"{first}，{size}{other}"


def _leader(ch, models):
    if not ch.leaders:
        return f"{ch.channel}无可核对的正额主力款。"
    names = "、".join(models[s] for s in ch.leaders[:3])
    note = f"等{len(ch.leaders)}款并列" if len(ch.leaders) > 1 else ""
    sku = ch.leaders[0]
    bands = [f"{b.market}·{b.name}" for b in ch.bands if sku in b.skus]
    outside = ch.band_ranking.first and not any(sku in ch.bands[i].skus for i in ch.band_ranking.first)
    return f"{ch.channel}销额最高的是{names}{note}。{models[sku]}" + (
        "有记录落在" + _short(bands) + "。" if bands else "没有已分档记录。") + (
        "该款不在首档。" if outside else "")


def _effect(ch, kind, noun, models):
    groups = getattr(ch, kind)
    base = ch.band_ranking if kind == "bands" else ch.field_ranking
    if not base.first:
        return ""

    def impact(item):
        rank = getattr(item, kind)
        risk = 0 if not rank.first else 1 if rank.first != base.first else 2
        return (risk, rank.lead_pp is None, rank.lead_pp or 0, item.sku)

    trial = min(ch.removals, key=impact)
    after = getattr(trial, kind)
    who = "品牌首款" if trial.brand_leader else "首档主力"
    prefix = f"去掉{who}{models[trial.sku]}后，{noun}"
    if not after.first:
        return prefix + "无正额组可排。"
    changed = sum(getattr(t, kind).first != base.first for t in ch.removals)
    label = "首位变化" if changed else "首位不变"
    title = _short(f"{groups[i].market}·{groups[i].name}" for i in after.first)
    status = f"{len(after.first)}项并列" if len(after.first) > 1 else ""
    lead = f"，领先{after.lead_pp:.2f}个百分点" if after.lead_pp is not None and not status else ""
    second = f"，次位{after.second_pct:.2f}%" if after.second_pct is not None else ""
    return prefix + f"{label}，{status}{title}占{after.first_pct:.2f}%{second}{lead}。"


def _sensitivity(ch, models):
    if not ch.removals:
        return "没有正额主力款，无法做移除检验。"
    extra = sum(not t.brand_leader for t in ch.removals)
    scope = f"逐一移去{len(ch.leaders)}款品牌主力"
    if extra:
        scope += f"及另{extra}款首档主力"
    bands = _effect(ch, "bands", "价带", models)
    fields = _effect(ch, "fields", "战场", models)
    return scope + "。" + (bands + fields or "没有可比较的档或战场。")


def _channel(layout, ch, n, models):
    total = layout.totals.current
    amount = "未知" if total.revenue is None else f"{total.revenue:f}元"
    text = (f"本渠道品牌观察销额{amount}。{n}款中{len(ch.complete_skus)}款逐周量额齐全，"
            f"{len(ch.positive_skus)}款有正销额，销额实报{total.revenue_cells}/{total.expected_cells}个机型周。")
    market = next((m for m in layout.market_mix if m.key and m.revenue), None)
    if market:
        text += f"已归属市场中{market.label}居前，占品牌销额{market.revenue_share_pct:.2f}%。"
    if ch.bands:
        text += "价带按品牌内销额排，" + _rank(ch.bands, ch.band_ranking) + "。"
    else:
        text += "没有同版可分档记录，价带重点待核。"
    if ch.unpriced_skus:
        text += f"{len(ch.unpriced_skus)}款有未分档记录或未报。"
        if ch.unpriced_revenue is not None:
            text += f"未分档观察销额{ch.unpriced_revenue:f}元。"
    if ch.fields:
        width = max(len(g.skus) for g in ch.fields)
        names = _short(f"{g.market}·{g.name}" for g in ch.fields if len(g.skus) == width)
        text += (f"按铺款看，{names}各覆盖{width}款，跨战场{len(ch.overlapping_skus)}款。"
                 "战场按关联销额排，" + _rank(ch.fields, ch.field_ranking) + "。")
    else:
        text += "缺少已归属战场的机型。"
    return text + _leader(ch, models) + _sensitivity(ch, models)


def _proof(data):
    c = data.layout_comparison
    values = {g.code: g.name for g in data.value_groups}
    targets = {g.code: g.name for g in data.audience_groups}

    def top(groups):
        if not groups:
            return "待核"
        count = len(groups[0].skus)
        return _short(g.name for g in groups if len(g.skus) == count) + f"（各{count}款）"

    text = (f"厂家资料中，覆盖最多的价值为{top(data.value_groups)}，客群为{top(data.audience_groups)}。"
            f"两类证据同款{len(c.both_skus)}款，仅价值{len(c.value_only)}款，仅客群{len(c.audience_only)}款。")
    if c.shared:
        best = c.shared[0]
        m = next(x for x in data.members if x.market.sku == best.example)
        field = next(f for f in m.market.fields if f.code == best.field)
        proof = m.values[best.value][best.proof_index]
        solution = proof.solutions[best.solution_index]
        text += (f"在{best.market}·{field.name}，{targets[best.audience]}与{values[best.value]}有{len(best.skus)}款同题证据，"
                 f"例如{m.market.model}的“{solution.name}”。")
    else:
        text += "缺少同款、同一选购问题且在同一战场的方案依据，不能把两项拼成偏好。"
    return text


def _series(data):
    count = len(data.series_groups)
    labels = _short(f"{g.series}（{len(g.member_evidence)}款）" for g in data.series_groups)
    return (f"已登记{count}个系列" + (f"，包括{labels}" if count else "") +
            f"。{len(data.series_unknown_skus)}款没有唯一登记系列，不能用型号或子品牌代替。")


def describe_layouts(data, query):
    models = {m.market.sku: m.market.model for m in data.members}
    c = data.layout_comparison
    w = Writer()
    root = "/layout_comparison"
    refs, leaders, effects = [], [], []
    for i, (layout, ch) in enumerate(zip(data.layouts, c.channels, strict=True)):
        label = ch.channel + "布局与删款"
        ref = w.add(label, _channel(layout, ch, len(models), models), f"{root}/channels/{i}",
                    "按渠道、机型和业务周核对同品牌分母", "conditional")
        refs.append(ref)
        leaders.append(_leader(ch, models))
        effects.append(ch.channel + "：" + _sensitivity(ch, models))
    series = _series(data)
    own = sum(m.role == "own" for m in data.members)
    roles = f"所选范围含我品{own}款、竞品{len(models) - own}款。"
    scope = w.add("客群、价值与系列", roles + _proof(data) + series, root, "同款同题与唯一登记系列", "conditional")
    series_ref = w.cite(series, "/series_groups", "登记系列与待核名单")
    if c.shared:
        best = c.shared[0]
        j = next(i for i, m in enumerate(data.members) if m.market.sku == best.example)
        p = data.members[j].values[best.value][best.proof_index]
        code = best.value.replace("~", "~0").replace("/", "~1")
        path = f"/members/{j}/values/{code}/{best.proof_index}"
        ref = w.cite(p.quote, path, "同款方案原栏 " + p.source.evidence_id)
        k = next(i for i, g in enumerate(data.audience_groups) if g.code == best.audience)
        target = w.cite(best.question_node, f"/audience_groups/{k}/evidence", "同款客群选购问题")
        w.findings[-1] = w.findings[-1].model_copy(update={"evidence_refs": (scope, series_ref, ref, target)})
    for i, v in enumerate(data.value_groups[:2]):
        sku = v.skus[0]
        index = next(j for j, m in enumerate(data.members) if m.market.sku == sku)
        p = data.members[index].values[v.code][0]
        code = v.code.replace("~", "~0").replace("/", "~1")
        quote = f"原文“{p.quote}”" if len(p.quote) < 160 else "长引文请回查本款原栏"
        w.add(f"价值举例 · {v.name}", f"{models[sku]}厂家资料，{quote}。", f"/members/{index}/values/{code}/0",
              "本款厂家原栏 " + p.source.evidence_id, "conditional")
    w.gaps.extend(LIMITS)
    questions = (
        answer("哪款支撑主要成交？", "".join(leaders), *refs),
        answer("删掉主力款后还领先吗？", "".join(effects), *refs),
        answer("哪些系列已确认？", series, scope, series_ref),
    )
    period = "、".join(data.windows.current)
    context = f"观察周 {period}，范围为{data.market or '全品类'}，价带规则期{c.price_period or '未发布'}。"
    return w.finish(data, f"{data.brand} 竞争品牌画像", context,
                    "建议先核主力款连续供给和缺报，再核同题产品原文及登记系列。", questions, query)
