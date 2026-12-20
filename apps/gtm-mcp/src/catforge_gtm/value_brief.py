"""PR-03 manager findings. Figures come only from the frozen map or its own channel rows."""

import json

from .brief import Finding, Writer, answer

LABEL = {"units": "销量", "revenue": "销额", "members": "款数"}
SCOPE = {"linked_parameters": "可核关联参数", "check_parameters": "参数待核",
         "manufacturer_only": "只有厂家表述"}


def _amount(n, unit):
    if n is None:
        return "未知"
    return f"{n:,f}".rstrip("0").rstrip(".") + unit if n.as_tuple().exponent < 0 else f"{n:,f}{unit}"


def _sales(t):
    return (f"销量{_amount(t.units, '台')}、销额{_amount(t.revenue, '元')}"
            f"（量、额分别有 {t.units_cells}/{t.expected_cells}、{t.revenue_cells}/{t.expected_cells} 个机型周记录）")


def _change(row):
    ch, g = row.channel, row.channel.growth
    if not ch.previous.expected_cells:
        return "没有完整前窗，无法比较。"
    if not g.matched_skus:
        return "两期逐周量额均完整的同款为 0，增速未知。"
    parts = []
    for metric in ("units", "revenue"):
        pct = getattr(g, metric + "_pct")
        delta = getattr(g, "current_" + metric) - getattr(g, "previous_" + metric)
        change = f"{pct:+.2f}%" if pct is not None else "基期为零，增速未知"
        parts.append(f"{LABEL[metric]}净变化{_amount(delta, '台' if metric == 'units' else '元')}（{change}）")
    warning = ""
    if row.opposite:
        observed = [LABEL[m] + _amount(getattr(ch.current, m) - getattr(ch.previous, m),
                                      "台" if m == "units" else "元") for m in row.opposite]
        warning = "观察净变化为" + "、".join(observed) + "，与同款方向相反，先查缺报和两期覆盖。"
    return f"{g.matched_skus} 款逐周可比，" + "，".join(parts) + "。" + warning


def _bands(b):
    missing = b.unassigned
    lines = []
    if not b.available:
        lines.append("缺少同版可用分界，不能判断主力价带。")
    elif not b.leading:
        lines.append("有分界但没有可判的正成交价带。")
    else:
        labels = "、".join(c.label for c in b.leading[:3])
        tie = f"等 {len(b.leading)} 档并列，各" if len(b.leading) > 1 else ""
        lines.append(f"已分档销额最高为{labels}{tie}{_amount(b.leading[0].revenue, '元')}。")
        if b.second:
            lines.append(f"下一档为{b.second.label}，{_amount(b.second.revenue, '元')}。")
    if missing:
        lines.append(f"未分档 {missing.members} 款，销额{_amount(missing.revenue, '元')}。")
    if b.sensitive:
        lines.append("未分档金额足以打平或改变领先次序。")
    return "".join(lines)


def _example(item):
    point = item.solution
    label = f"{point.name}（{SCOPE[point.evidence_scope]}）" if point else "价值有据、方案待核"
    quote = f"「{item.quote}」" if len(item.quote) <= 100 else "见原文栏"
    return f"{item.model}，{label}，厂家原文{quote}。"


def _detail(group, row):
    msg = (f"{group.title}涉及 {len(group.skus)} 款，{_sales(row.channel.current)}。"
           + _change(row) + _bands(row.detail.bands))
    if group.solution_unknown:
        msg += f"含 {len(group.solution_unknown)} 款有价值证据但方案待核的机型。"
    if row.detail.example:
        msg += "成交例款为" + _example(row.detail.example)
    if row.detail.exception:
        msg += "另核" + _example(row.detail.exception)
        if not row.detail.exception.sales_evidence:
            msg += "未核到相同范围的正成交。"
    if row.rank is not None:
        extra = row.added
        msg += f"剔除排位更高的各组并集后新增覆盖 {len(extra.skus)} 款"
        if extra.skus:
            msg += f"，对应{_sales(extra.current)}"
        msg += "。"
    return msg


def _pair(pair, lookup):
    left, right = lookup[pair.left].title, lookup[pair.right].title
    shared, both = pair.intersection, pair.union
    msg = f"甲「{left}」和乙「{right}」共有 {len(shared.skus)} 款，去重合并 {len(both.skus)} 款。"
    for j, ch in enumerate(both.channels):
        msg += f"{ch.channel}合并后{_sales(ch.current)}。"
        for label, scope in (("两者共有", shared), ("在甲上加乙", pair.right_only), ("在乙上加甲", pair.left_only)):
            msg += f"{label} {len(scope.skus)} 款"
            if scope.skus:
                msg += f"，{_sales(scope.channels[j].current)}"
            msg += "。"
    return msg


def _literals(obj, prefix=""):
    # A material or an upstream graph attribute can contain a float such as
    # 1.0. JSON.parse loses its spelling, which is part of Writer.finish.
    if type(obj) is float:
        yield prefix, json.dumps(obj)
    elif isinstance(obj, (dict, list)):
        for key, value in (obj.items() if isinstance(obj, dict) else enumerate(obj)):
            field = str(key).replace("~", "~0").replace("/", "~1")
            yield from _literals(value, f"{prefix}/{field}")


def describe_values(page, query):
    a = page.analysis
    lookup = {g.key: g for g in a.groups}
    w = Writer()
    now = "至".join(dict.fromkeys((page.windows.current[0], page.windows.current[-1])))
    previous = page.windows.previous
    window = now + (" 对 " + "至".join(dict.fromkeys((previous[0], previous[-1]))) if previous else "，缺完整前窗")
    note = ("同款在同周同渠道只计一次。组间重叠回到机型并集，渠道分开看。"
            "各组新增覆盖只扣除严格排在前面的组，并列用相同基准，不能相加或解释成新增销售。")
    coverage = (page.summary + f"品类共 {page.multiple_values} 款跨价值，缺审阅 {page.claim_review_missing} 款，"
                f"已审阅未核出价值 {page.no_confirmed_value} 款。")
    if page.selected:
        coverage += f"该价值有 {page.selected.solution_unknown} 款方案待核，保留在价值成交中。"
    scope = w.add("覆盖与期间", window + "。" + coverage, "/analysis/parent_skus", "同版 MR-04 名单与价值覆盖",
                  "coverage")
    lead_refs, examples, warnings, leaders = [], [], [], []
    for i, ranking in enumerate(a.rankings):
        rows, channel = ranking.rows, ranking.channel
        base = f"/analysis/rankings/{i}"
        line = f"{'该价值' if page.selected else '品类'}{_sales(page.retail[i].channel.current)}。"
        for name, group in (("缺审阅", a.review_missing), ("未核出价值", a.no_value),
                            ("方案待核", a.solution_unknown)):
            if group and group.skus and (bool(page.selected) == (name == "方案待核")):
                line += f"{name}部分{_sales(group.channels[i].current)}。"
        first = rows[0] if rows else None
        if not first or first.rank is None:
            leader = f"{channel}暂无可按{LABEL[a.rank_by]}排序的{'方案' if page.selected else '价值'}。"
        else:
            tied = sum(r.rank == 1 for r in rows)
            title = lookup[first.key].title
            lead = f"并列首位共 {tied} 项，举例" if tied > 1 else "最高的是"
            leader = f"{channel}观察{LABEL[a.rank_by]}{lead}「{title}」。"
        leaders.append(leader)
        extra = []
        if first:
            line += _detail(lookup[first.key], first)
            extra.append(w.cite(line, base + "/rows/0", "全图排序首行"))
            if first.detail.example:
                examples.append(_example(first.detail.example))
            warnings.append(_change(first))
        main = w.cite(line, base, "全图同渠道排序与证据")
        parent = w.cite(line, f"/retail/{i}", "原范围渠道分母")
        w.findings.append(Finding(label=channel + "重点", detail=line, confidence="conditional",
                                  evidence_refs=[main, parent, *extra]))
        lead_refs.append(main)
        opp = next((j for j, row in enumerate(rows) if row.opposite), None)
        if opp and rows[opp].key not in query.compare_codes:
            row = rows[opp]
            w.add(channel + "反向变化", _detail(lookup[row.key], row), f"{base}/rows/{opp}",
                  "观察量额与可比同款", "conditional")
        if query.compare_codes:
            for key in query.compare_codes:
                j = next(j for j, row in enumerate(rows) if row.key == key)
                if j:
                    w.add(channel + "指定组", _detail(lookup[key], rows[j]), f"{base}/rows/{j}",
                          "指定组及原文", "conditional")
        if rows:
            listing = []
            for row in rows[:5 if page.selected else 30]:
                g = lookup[row.key]
                t = row.channel.current
                title = g.title if page.selected else f"{g.title}（{g.key}）"
                listing.append(f"{title} {len(g.skus)} 款，{_amount(t.units, '台')}、{_amount(t.revenue, '元')}"
                               f"，量额记录 {t.units_cells}、{t.revenue_cells}/{t.expected_cells}")
            label = "全部方案" if page.selected else "全部价值"
            if len(rows) > len(listing):
                label = f"前 {len(listing)} 项"
            w.add(channel + label, "。".join(listing) + "。", base + "/rows", "授权全图分列，含未知", "observed")
    pair_ref = None
    if a.overlap:
        pair_ref = w.add("交并与双向新增", _pair(a.overlap, lookup), "/analysis/overlap",
                         "MR-04 同组去重事实", "conditional")
    source = "solutions" if page.selected else "values"
    for i, row in enumerate(page.solutions or page.values):
        key = row.solution_id if page.selected else row.definition.code
        for j, ranking in enumerate(a.rankings):
            pos, entry = next((n, item) for n, item in enumerate(ranking.rows) if item.key == key)
            line = _detail(lookup[key], entry)
            refs = (w.cite(line, f"/{source}/{i}/retail/{j}", "当页同组渠道成交"),
                    w.cite(line, f"/analysis/rankings/{j}/rows/{pos}", "同组物证及排名"))
            w.findings.append(Finding(label=ranking.channel + "当页明细", detail=line,
                                      evidence_refs=refs, confidence="conditional"))
    for i, member in enumerate(page.members):
        first = next((p for proofs in member.values.values() for p in proofs), None)
        quote = f"首条原文「{first.quote}」。" if first else "暂无可核的价值原文。"
        w.add(member.market.model, f"本页范围有 {len(member.values)} 项直接关联。{quote}", f"/members/{i}",
              "机型与原始栏目", "conditional")
    w.gaps.append(note)
    w.gaps.append("用当前映射回看两期。同名表述未确认技术等价。厂家描述和关联成交不能说明真实偏好、效果或因果贡献。")
    if not page.band_basis:
        w.gaps.append("本版没有价带分界，量额保留未分档。")
    if page.next_offset is not None or query.offset:
        w.gaps.append(f"全图排序在分页前计算。当前明细从第 {query.offset + 1} 条开始，共 {page.matches} 条。")
    refs = lead_refs or [scope]
    questions = (
        answer("重叠机型的成交如何去重？", note, pair_ref or scope),
        answer("哪款有同栏原文可以复查？", examples[0] if examples else "尚未找到兼有正成交与同栏方案的代表款，可查成员原文。",
               *refs),
        answer("为何同款变化和观察结果可能不同？", "两期每周量额都齐全才算同款。" +
               ("".join(warnings[:2]) or "当期缺少可核对的渠道记录。"), *refs),
    )
    heading = page.summary + " " + ("".join(leaders) or "缺少可观察渠道。")
    if query.compare_codes:
        pair = a.overlap
        heading = (f"指定的「{lookup[pair.left].title}」与「{lookup[pair.right].title}」"
                   f"共覆盖 {len(pair.union.skus)} 款，其中重合 {len(pair.intersection.skus)} 款。" + heading)
    literals = dict(_literals(page.model_dump(mode="json", exclude={"analysis"})))
    result = page.model_copy(update={"summary": heading, "analysis": a.model_copy(update={"number_literals": literals})})
    meta = w.finish(result, "产品价值地图", "全图先按各渠道" + LABEL[a.rank_by] + "排序，原目录按编码翻页。",
                    "建议先复核缺报、反向变化和方案待核机型，再比较同栏证据。", questions, query)
    return result.model_dump() | meta
