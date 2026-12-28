"""A manager report and a separate, reproducible evidence trail for the workbench."""
import re
from collections import Counter, defaultdict

from .catalog import canonical_hash
from .public_contract import Scope
from .public_report import Document, price, qty, subject
from .sku_brief import Business, Decision, TOKEN, materials, product_context, read_brief
from .sku_competition import study
from .sku_desk import apply_desk, validate_desk
from .sku_brief import UNSAFE_DEMO, inputs
from .sku_scope_guard import conflict_scope, grounded_copy, supported_text
from .sku_market import market
from .sku_trading import roles, standing

VALUE = ("主推", "守住", "加分", "门槛", "激活", "补强")


def _names(snap, products):
    short = {}
    for item in products:
        p = snap.catalog.products[item.sku]
        model = re.sub(r"^[A-Z]{2,6}-\d+-", "", p.model)
        short[item.sku] = f"{p.brand or ''} {model}".strip()
    counts = Counter(short.values())
    return {p.sku: short[p.sku] if counts[short[p.sku]] == 1 else p.name for p in products}


def _decisions(x, names, brief, facts, index):
    own, *peers = x.products
    keys = {"P0": own.sku, **{f"P{i}": sku for i, sku in enumerate(sorted(p.sku for p in peers), 1)}}

    def display(value):
        def name(m):
            if m[0] == "P0":
                return "我品"
            suffix = value[m.end():m.end()+1]
            return names[keys[m[0]]] + (" " if suffix.isalnum() else "")
        return TOKEN.sub(name, value).replace("；", "。").replace("我品", "本款")

    def emit(kind, title, judgment, action, refs, confidence, quotes=()):
        evidence = []
        for key in dict.fromkeys(refs):
            proof = facts[key]
            ref = canonical_hash(proof.model_dump(mode="json"))[:20]
            index[ref] = proof
            evidence.append(ref)
        return Decision(kind=kind, title=title, judgment=judgment, action=action,
                        evidence=evidence, quotes=quotes, subjects=sorted({facts[k].sku for k in refs}), confidence=confidence)

    seen = set()
    blocked, _ = conflict_scope(inputs(facts), product_context(x))
    if brief:
        for row in brief.rows:
            if row.kind != "范围" and blocked.intersection(row.refs):
                continue
            row = grounded_copy(row, facts)
            item = emit(row.kind, display(row.title), display(row.judgment), display(row.action),
                        row.refs, "conditional", row.quotes)
            if row.kind == "对手":
                seen.update(item.subjects)
            yield item
    # Where no reading is bound, show a genuine two-sided comparison, never inferred equivalence.
    first = {}
    for k, p in facts.items():
        if p.prominence == "核心" and k not in blocked:
            first.setdefault(p.sku, k)
    if own.sku in first:
        left = first[own.sku]
        for p in peers:
            if p.sku not in seen and p.sku in first:
                right = first[p.sku]
                yield emit("对手", "选购对照", f"我品侧重{facts[left].statement}。"
                           f"{names[p.sku]}强调{facts[right].statement}。",
                           "核对双方承诺适用的场景和完成操作的条件。", (left, right), "coverage")


def _assessment(decisions, observations, count):
    roles = sum(d.kind == "对手" and d.confidence == "conditional" for d in decisions)
    kinds = {d.kind for d in decisions}
    result = {"跟踪对象": "有依据" if roles == count else "局部" if "对手" in kinds else "缺依据"}
    for kind in ("风险", "需求", "体验", *VALUE, "组合"):
        result[kind] = "有依据" if kind in kinds else "缺依据"
    valid = sum(o.complete for o in observations)
    result["量价"] = "有依据" if valid == count else "局部" if valid or any(o.priority < 9 for o in observations) else "缺依据"
    return result


def analyze(snap, x, names):
    key, facts = materials(snap, x.products)
    brief = read_brief(key, facts, product_context(x))
    index = dict(x.evidence_index)
    decisions = list(_decisions(x, names, brief, facts, index))
    observations, price, detail = market(x.price_volume_analysis)
    status = _assessment(decisions, observations, len(x.competitor_roles))
    enriched = brief and brief.method == "choice-brief-v3"
    if enriched:
        for kind in ("定位", "专题", "行动"):
            status[kind] = "有依据" if any(d.kind == kind for d in decisions) else "缺依据"
    business = Business(method="sku-business-v3" if enriched else "sku-business-v2",
                        rivals=tuple(roles(x, observations, decisions)), identity=key, model=brief.model if brief else None,
                        instructions=brief.instructions if brief else None, review=brief.review if brief else None,
                        assessment=status, decisions=decisions, market=observations,
                        price_action=price, trading=detail)
    if enriched and brief.desk and not any(d.kind == "范围" for d in decisions):
        for proof in facts.values():
            index[canonical_hash(proof.model_dump(mode="json"))[:20]] = proof
        # Recompute the channel-dependent sections on a new ledger. Do not reuse a stale review.
        try:
            refs = validate_desk(brief.desk, x, key, facts, UNSAFE_DEMO)
        except ValueError:
            refs = None
        if refs:
            business = business.model_copy(update=dict(desk=brief.desk, desk_references=refs))
    if enriched:
        groups = defaultdict(list)
        for d in decisions:
            groups[d.kind].append(d)
        chosen = _topic(x.model_copy(update={"business": business}), groups)
        if chosen:
            # One focal decision drives the structured recommendations, brief and chapters.
            primary = [r for r in decisions if r.kind == "行动" and _same_case(r, chosen)]
            if primary:
                decisions = primary + [r for r in decisions if r not in primary]
                business = business.model_copy(update={"decisions": tuple(decisions)})
    risks = [d.title + "。" + d.judgment for d in decisions if d.kind == "范围"]
    risks += [d.judgment for d in decisions if d.kind == "风险"]
    risks.extend(names[o.sku] + " " + o.finding for o in observations if o.priority <= 2)
    alerts = [names[o.sku] + " " + o.escalation for o in observations if o.escalation]
    action_types = ("行动", "定位") if enriched else ("风险", "主推", "补强")
    actions = [price, *(_action_text(d) for d in decisions if d.kind in action_types)]
    return x.model_copy(update=dict(evidence_index=index, business=business, risks=tuple(risks),
                                    alerts=tuple(alerts or [detail]), recommendations=tuple(dict.fromkeys(actions))))


def _same_case(action, topic):
    return action.evidence == topic.evidence and action.quotes == topic.quotes


def _action_text(d):
    if d.kind != "行动" or d.judgment in d.action:
        return d.action
    return d.judgment.rstrip("，。") + "，" + d.action


def _topic(x, groups):
    """Choose among reviewed product disputes. Refresh against the requested channel at read time."""
    biz = x.business
    trades = {t.sku: t for t in x.price_volume_analysis.trades[1:]}
    product = {r.sku for r in biz.rivals if r.product == "核心产品对手"}
    deep = {d.evidence[0] for d in groups["体验"]}
    lead = {d.evidence[0] for d in groups["主推"]}

    def score(d):
        t = next(trades[s] for s in d.subjects if s in trades)
        paired = any(_same_case(a, d) for a in groups["行动"])
        return (not paired, d.evidence[0] not in deep, t.sku not in product,
                not (t.gap and t.gap > 0 and not t.missing), d.evidence[0] not in lead,
                -(t.current or 0), t.sku)

    return min(groups["专题"], key=score, default=None)


def _comparison(x, names, d):
    own = x.products[0].sku
    claims = [x.evidence_index[k] for k in d.evidence]
    left = next((p for p in claims if p.sku == own), None)
    if not left:
        return d.judgment
    right = [names[p.sku] + "强调" + supported_text(p, p.statement).rstrip("。") for p in claims if p.sku != own]
    lefts = [supported_text(p, p.statement).rstrip("。") for p in claims if p.sku == own]
    return "。".join([*dict.fromkeys(lefts), *dict.fromkeys(right)]) + "。"


def _chapters(doc, x, names, groups):
    biz, book = x.business, x.price_volume_analysis
    own = x.products[0].sku
    cards = {s: d for d in groups["对手"] for s in d.subjects if s != own}
    cases = {x.evidence_index[d.evidence[1]].sku: d for d in groups["取舍"]}
    trades = {t.sku: t for t in book.trades}
    links = {r.sku: r for r in x.competitor_roles}
    signals = {o.sku: o for o in biz.market}
    rivals = biz.rivals
    rows = []
    for r in rivals:
        card = cards.get(r.sku)
        basis = "、".join(links[r.sku].shared[:2])
        case = cases.get(r.sku)
        t = trades[r.sku]
        terms = ""
        if t.gap is not None and t.current is not None:
            gap = ("比本款便宜" if t.gap > 0 else "比本款贵") + price(abs(t.gap)) if t.gap else "与本款同价"
            terms = f"本期售出{qty(t.current)}，{gap}。"
        rows.append((names[r.sku], " · ".join((r.product, r.commercial, *r.signals)),
                     terms + (case.judgment if case else card.judgment if card else
                              "共同主打" + basis if basis else signals[r.sku].finding),
                     case.action if case else card.action if card else signals[r.sku].response))
    main = next((r for r in rivals if r.product == "核心产品对手"), None)
    opening = "产品重点对照" + names[main.sku] + "。" if main else ""
    if main:
        common = links[main.sku].shared
        if common:
            opening += "双方都主打" + "、".join(common[:2]) + "。"
    if rivals:
        opening += names[rivals[0].sku] + " " + rivals[0].comparison
        same_budget = next((r for r in rivals if "成交价最接近" in r.signals), None)
        if same_budget and same_budget != rivals[0]:
            opening += "本组与本款均价最接近的是" + names[same_budget.sku] + "。" + same_budget.comparison
    doc.section("第一章 竞争态势与跟踪对象", opening, ["G", "T", "C"],
                ["主要竞品", "竞争角色", "对本款的主要影响", "重点研究方向"], rows)

    risk = [(d.title, d.judgment, d.action) for d in groups["范围"] + groups["风险"]]
    limits = groups["条件核对"]
    if limits:
        risk.extend(("选购前核对 · " + d.title, d.judgment,
                     "先按完整型号核实登记规格和原厂配置。下列内容不作为标配或加价依据。" + d.action)
                    for d in limits[:3])
    risk.extend((names[o.sku] + " · " + o.role, o.finding, o.response)
                for o in biz.market if o.priority <= 2)
    if x.context:
        for p in x.context.alternatives:
            shared = "，共同主打" + "、".join(p.shared_topics[:2]) if p.shared_topics else ""
            rest = p.current - max(p.weekly)
            risk.append(("补充观察 · " + p.name, "、".join(p.reasons) + shared + "。均价" + price(p.price)
                         + "，销量由" + qty(p.previous) + "变为" + qty(p.current) + "。",
                         "最高一周以外合计" + qty(rest) + "。"
                         + ("核对宣传承诺的适用条件及实际安装要求。" if shared else "先查供货和活动是否集中在单周。")))
    doc.section("第二章 产品对比与重点风险", groups["定位"][0].action if groups["定位"] else biz.price_action,
                ["G", "T", "C"], ["风险与观察对象", "对购买选择的影响", "应对措施"], risk)

    needs = [(d.title, supported_text(proof, proof.statement), d.judgment, d.action)
             for d in groups["需求"] if (proof := x.evidence_index[d.evidence[0]]).sku == own]
    pitches = list(dict.fromkeys(d.title for k in ("主推", "守住", "加分") for d in groups[k]))
    needs.extend((d.title, "本款宣传涉及" + "、".join(x.evidence_index[d.evidence[0]].features),
                  d.judgment, d.action) for d in limits)
    if not needs:
        for p in sorted(x.products, key=lambda product: (product.sku != own, product.sku)):
            facts = x.context.specifications.get(p.sku, ()) if x.context else ()
            known = [f.label + " " + f.display() for f in facts if "上市" not in f.label][:5]
            if known:
                needs.append((names[p.sku], "、".join(known), "按登记配置比较",
                              "按具体型号核对交付内容，不推断实际效果。"))
    doc.section("第三章 核心用户需求与购买依据",
                "本款的主要购买理由是" + "、".join(pitches) + "。" if pitches else "本组先比较已登记的配置，不据此指定本款主推功能。",
                ["G"], ["用户选购问题", "本款回应", "对手如何回应", "应讲清的差异"], needs)

    topic = _topic(x, groups)
    deep = groups["体验"]
    focus = topic or next(iter(deep), None)
    body, paths = "本组尚缺同一场景下的双边承诺。", []
    if not focus and needs:
        body = "先确认实际交付范围。仅凭登记配置，不足以认定某项体验值得额外付费。"
        paths.extend((d.title, d.action) for d in groups["范围"])
        paths.extend((case.title, case.judgment + " " + case.action) for case in groups["取舍"][:2])
        paths.extend((d.title, d.judgment + " " + d.action) for d in limits[:2])
        if not paths:
            paths.extend((n[0], n[1]) for n in needs[:3])
    if focus:
        anchor = focus.evidence[0]
        left = x.evidence_index[anchor]
        question = next((d.title for d in groups["需求"] if d.evidence[0] == anchor), "")
        body = (topic.title + " " + topic.judgment if topic else question) + " 本款承诺" + supported_text(left, left.statement).rstrip("。") + "。"
        for d in deep:
            if d.evidence[0] == anchor and not (topic and set(d.subjects) == set(topic.subjects) and topic.quotes):
                paths.append((d.title, d.judgment))
        if topic and not paths:
            paths.append(("两款产品的选择条件", _comparison(x, names, topic)))
        if x.context:
            subjects = {s for d in [focus, *deep] if d.evidence[0] == anchor for s in d.subjects}
            for c in x.context.contrasts:
                if c.sku in subjects and c.own.label in (body + question + "".join(left.passages)):
                    paths.append((c.own.label, "本款 " + c.own.display() + "，" + names[c.sku] + " " +
                                  c.peer.display() + ("。" + c.own.boundary if c.own.boundary else "")))
        paths.append(("现款竞争重点" if topic else "建议核实的使用差异", focus.action))
    if topic:
        for other in [topic, *(d for d in groups["专题"] if d != topic)]:
            peer = x.evidence_index[other.evidence[1]].sku
            if other != topic:
                paths.append((other.title, other.judgment))
                paths.append(("现款取舍", other.action))
            gap = trades[peer].gap
            if other.quotes:
                statement = "" if gap is None else "本款和对手均价相同。" if not gap else (
                    "本款比对手贵" if gap > 0 else "本款比对手便宜") + price(abs(gap)) + "。"
                paths.append((names[peer] + " · 选择条件", statement + "双方宣传的适用范围分别为“"
                              + other.quotes[0].text + "”和“" + other.quotes[1].text + "”。"))
            for d in groups["行动"]:
                if _same_case(d, other):
                    paths.append(("下一代产品取舍", _action_text(d)))
    doc.section("第四章 核心卖点竞争力分析", body, ["G", "C", "T"], ["竞争焦点", "方案差异与产品取舍"], paths)

    sections = {"主推": "5.1 优先投入", "守住": "5.1 重点防守", "加分": "5.1 场景加分",
                "门槛": "5.2 门槛卖点", "激活": "5.3 待激活卖点", "补强": "5.4 竞品优势与补强顺序"}
    values = []
    for kind, title in sections.items():
        for d in groups[kind]:
            rationale = _comparison(x, names, d) if kind in ("主推", "守住", "加分") else d.judgment
            values.append((title, d.title, rationale, d.action))
    if pitches:
        values.append(("5.5 详情页首屏", "购买理由顺序", "、".join(pitches[:3]),
                       groups["主推"][0].action if groups["主推"] else "突出对应的实际使用场景。"))
    doc.section("第五章 用户价值分析与卖点称重", groups["定位"][0].judgment if groups["定位"] else
                "本款优先突出" + pitches[0] + "。" if pitches else "暂无足够依据确定传播优先级。",
                ["G"], ["投入顺序", "卖点", "竞争依据", "业务建议"], values)
    bundles = [(d.title, _comparison(x, names, d), d.judgment, d.action) for d in groups["组合"]]
    verified = bool(bundles)
    if not bundles:
        for d in limits:
            p = x.evidence_index[d.evidence[0]]
            if len(p.features) > 1:
                bundles.append((d.title, "、".join(p.features), d.judgment,
                                "分别核实各项条件能否在同一配置下同时满足。" + d.action))
    doc.section("第六章 组合优势与卖点协同", "围绕“" + bundles[0][0] + "”优先说明连续使用时的便利。"
                if verified else "现有承诺适合按单项功能比较，暂不主张组合领先。",
                ["G"], ["使用场景与组合", "双方承诺", "对手的替代方案", "建议展示方式"], bundles)
    doc.section("第七章 量价对比与竞争变化", standing(book) + biz.trading + biz.price_action, ["T"],
                ["主要竞品", "成交与价差变化", "竞争判断及销售额情景"],
                [(names[r.sku], r.comparison, r.implication) for r in rivals])
    actions = [("先核交付范围", d.title, d.action) for d in groups["范围"]]
    actions.extend(("本期渠道", names[o.sku], o.response) for o in biz.market if o.priority <= 2)
    if not any(s.complete for s in biz.market):
        actions.append(("本期渠道", "核对成交记录", "先查本款与主要竞品的上报周次和在售情况，补齐两期成交后再评估价差。"))
    elif not actions and rivals:
        actions.append(("本期渠道", names[rivals[0].sku], signals[rivals[0].sku].response))
    if limits:
        actions.append(("核对版本", "登记参数与宣传适用范围",
                        "先核对原始规格表、说明书和商品主图。不同规格、套装或使用模式分开判断。"))
    actions.extend((d.title, "对照" + "、".join(names[s] for s in d.subjects if s != own) + "。" + d.judgment, d.action)
                   for d in groups["行动"])
    if groups["定位"]:
        actions.append(("本期商品页", groups["定位"][0].title, groups["定位"][0].action))
    actions.extend(("持续观察", names[o.sku], o.escalation) for o in biz.market if o.escalation)
    doc.section("第八章 观察预警与行动建议", biz.price_action, ["G", "T"],
                ["处理顺序", "对象与条件", "行动与预警"], actions)


def _range_comparison(doc, x):
    # Generated from the authorised ledger after the editorial stage. No derived numbers from a model.
    if not x.context or not x.context.growing_range:
        return
    near, lower = x.context.growing_range
    own = x.price_volume_analysis.trades[0]
    section = doc.sections[6]
    if not section.table or len(section.table.columns) != 3:
        return
    rows = list(section.table.rows)
    for offer in (near, lower):
        t = offer.trade
        claim = "厂家标注“" + "”“".join(v for _, v in offer.passages) + "”。" if offer.passages else ""
        values = (f"本期均价{price(t.price)}，比本款低{price(own.price - t.price)}。"
                  f"销量从{qty(t.previous)}增至{qty(t.current)}。" + claim)
        action = ("优先核对这款的到手总价和常用模式。满足相同使用条件时，先解释多花这笔钱能减少哪些操作。"
                  if offer is near else "观察预算较低的家庭在哪些使用条件下仍愿意升级，不把另一档的成交价当作本款目标。")
        rows.append(("组外增长 · " + t.name, values, action))
    refs = tuple(dict.fromkeys([*section.evidence_refs, "C", "T"]))
    doc.sections[6] = section.model_copy(update=dict(evidence_refs=refs,
                                                     table=section.table.model_copy(update={"rows": tuple(rows)})))


def document(snap, q):
    raw = study(snap, q.own, q.peer_skus, q.channel, top_n=q.top_n)
    names = _names(snap, raw.products)
    x = analyze(snap, raw, names)
    b, biz = x.price_volume_analysis, x.business
    groups = defaultdict(list)
    for d in biz.decisions:
        groups[d.kind].append(d)
    scope = Scope(category_code=q.category_code, channels=[q.channel], previous=(b.weeks[0], b.weeks[3]),
                  current=(b.weeks[4], b.weeks[-1]), last_week=b.weeks[-1], signal=b.weeks[-3:])
    peers = [subject(snap.catalog.products[p.sku], "competitor") for p in x.products[1:]]
    key = next(o for o in biz.market if o.sku == biz.rivals[0].sku)
    summary = (names[key.sku] + " " + key.finding if key.priority < 9 else "") + biz.price_action
    focal = next((r for r in biz.rivals if r.product == "核心产品对手"), None)
    if focal and focal.sku != key.sku:
        summary = "产品重点对照" + names[focal.sku] + "。" + summary
    if groups["定位"]:
        summary = groups["定位"][0].judgment + " " + summary
    elif groups["主推"]:
        lead = groups["主推"][0]
        summary = "主推“" + lead.title + "”。" + lead.judgment + summary
    own_trade = b.trades[0]
    if own_trade.price is not None and own_trade.current is not None:
        summary = f"本期均价{price(own_trade.price)}，售出{qty(own_trade.current)}。" + summary
    doc = Document(f"{x.products[0].name} 竞品分析报告 · {q.channel}", summary, scope,
                   dict(related_competitors=peers, related_competitors_count=len(peers)), dict(sku_report=x))
    doc.cite("G", "所选产品的购买理由、厂家承诺与对照依据", [biz.identity, biz.review, biz.decisions, x.evidence_index])
    doc.cite("C", "授权参数及补充观察机型", [x.context, biz.rivals])
    doc.cite("T", "同渠道成交与固定样本", [snap.weekly_edition.version, b])
    if groups["范围"]:
        doc.gap("部分销售配置与登记规格不一致，涉及的功能不作选购推荐。")
        row = groups["范围"][0]
        doc.add("交付范围", row.title + "。" + row.judgment + row.action, "G", "C", confidence="conditional")
    if groups["风险"]:
        doc.add("重点风险", groups["风险"][0].judgment, "G", confidence="conditional")
    if groups["主推"]:
        doc.add("传播取舍", groups["主推"][0].action, "G", confidence="conditional")
    watch = next((o for o in biz.market if o.sku != key.sku and o.priority <= 2), None)
    doc.add("观察预警", names[watch.sku] + " " + watch.finding if watch else x.alerts[0], "T", confidence="conditional")
    topic = _topic(x, groups)
    immediate = [d for d in groups["行动"] if topic and _same_case(d, topic)] or groups["风险"]
    if immediate:
        doc.add("建议先做", _action_text(immediate[0]), "G", confidence="conditional")
    _chapters(doc, x, names, groups)
    if biz.method == "sku-business-v3":
        if not groups["定位"] or not topic or not any(_same_case(d, topic) for d in groups["行动"]):
            doc.gap("当前专题缺少可相互核对的产品定位或投入建议。")
    if not biz.review:
        doc.gap("本组产品尚无匹配的专家复核结果，仅提供可核实的购买理由和成交观察。")
    elif biz.assessment["跟踪对象"] != "有依据":
        doc.gap("部分对手仅列已有选购依据，保留其成交观察。")
    if biz.review:
        for kind in ("主推", "风险", "需求", "体验", "组合"):
            if not groups[kind]:
                doc.gap(f"本次缺少足以支持“{kind}”的产品对照。")
    for t in b.trades:
        if t.missing:
            doc.gap(names[t.sku] + " 缺少" + "、".join(t.missing) + "成交记录，相关跨期比较受限。")
    doc.ask("本期要不要跟价？", biz.price_action + key.response, "T")
    doc.ask("应当跟踪哪些变化？", " ".join(x.alerts[:2]), "T")
    if groups["主推"]:
        doc.ask("首屏先演示什么？", groups["主推"][0].action, "G")
    if biz.desk:
        apply_desk(doc, x, biz.desk, biz.desk_references)
    _range_comparison(doc, x)
    return doc
