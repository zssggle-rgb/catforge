"""A manager report and a separate, reproducible evidence trail for the workbench."""
import re
from collections import Counter, defaultdict

from .catalog import canonical_hash
from .public_contract import Scope
from .public_report import Document, subject
from .sku_brief import Business, Decision, TOKEN, materials, read_brief
from .sku_competition import study
from .sku_market import market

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
        return TOKEN.sub(name, value).replace("；", "。")

    def emit(kind, title, judgment, action, refs, confidence):
        evidence = []
        for key in dict.fromkeys(refs):
            proof = facts[key]
            ref = canonical_hash(proof.model_dump(mode="json"))[:20]
            index[ref] = proof
            evidence.append(ref)
        return Decision(kind=kind, title=title, judgment=judgment, action=action,
                        evidence=evidence, subjects=sorted({facts[k].sku for k in refs}), confidence=confidence)

    seen = set()
    if brief:
        for row in brief.rows:
            item = emit(row.kind, display(row.title), display(row.judgment), display(row.action),
                        row.refs, "conditional")
            if row.kind == "对手":
                seen.update(item.subjects)
            yield item
    # Where no reading is bound, show a genuine two-sided comparison, never inferred equivalence.
    first = {}
    for k, p in facts.items():
        if p.prominence == "核心":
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
    brief = read_brief(key, facts)
    index = dict(x.evidence_index)
    decisions = list(_decisions(x, names, brief, facts, index))
    observations, price, detail = market(x.price_volume_analysis)
    status = _assessment(decisions, observations, len(x.competitor_roles))
    business = Business(identity=key, model=brief.model if brief else None,
                        instructions=brief.instructions if brief else None, review=brief.review if brief else None,
                        assessment=status, decisions=decisions, market=observations,
                        price_action=price, trading=detail)
    risks = [d.judgment for d in decisions if d.kind == "风险"]
    risks.extend(names[o.sku] + " " + o.finding for o in observations if o.priority <= 2)
    alerts = [names[o.sku] + " " + o.escalation for o in observations if o.escalation]
    actions = [price, *(d.action for d in decisions if d.kind in ("风险", "主推", "补强"))]
    return x.model_copy(update=dict(evidence_index=index, business=business, risks=tuple(risks),
                                    alerts=tuple(alerts or [detail]), recommendations=tuple(dict.fromkeys(actions))))


def _chapters(doc, x, names, groups):
    biz = x.business
    own = x.products[0].sku
    roles = {s: d for d in groups["对手"] for s in d.subjects if s != own}
    rows = []
    for o in biz.market:
        role = roles.get(o.sku)
        rows.append((names[o.sku], o.role, role.judgment if role else o.finding, role.action if role else o.response))
    doc.section("一、竞争态势与跟踪对象", "本期产品对照依据各款公开承诺。按成交变化确定跟踪顺序，产品路线另作比较。",
                ["G", "T"], ["对手", "成交观察", "为什么值得研究", "研究什么"], rows)

    def section(title, preface, kinds, headings):
        entries = [d for k in kinds for d in groups[k]]
        rows = [(("【" + d.kind + "】" if len(kinds) > 1 else "") + d.title, d.judgment, d.action)
                for d in entries]
        doc.section(title, preface if rows else "本组材料不足以判断这一问题。", ["G"], headings, rows)

    critical = [(names[o.sku] + " · " + o.role, o.finding, o.response)
                for o in biz.market if o.priority in (0, 1)]
    product_risks = [(d.title, d.judgment, d.action) for d in groups["风险"]]
    doc.section("二、产品对比与重点风险", "哪些购买理由容易被对手替代？" if product_risks else
                "本次仅列有据可查的成交压力。", ["G", "T"],
                ["竞争风险", "对选择的影响", "优先应对"], product_risks + critical)
    section("三、核心用户需求与购买依据", "选购时，哪些问题需要给出更具体的回答？", ["需求"],
            ["选购问题", "各家如何回应", "我品应当怎么讲"])
    if groups["体验"]:
        first = groups["体验"][0]
        anchor = next(x.evidence_index[r] for r in first.evidence if x.evidence_index[r].sku == own)
        doc.section("四、使用过程与维护负担", "我品强调" + anchor.statement.rstrip("。") + "。"
                    + "建议这样对比双方的实际使用体验。" + first.action,
                    ["G"], ["对手与方案", "对手承诺解决什么问题"],
                    [(d.title, d.judgment) for d in groups["体验"]])
    else:
        doc.section("四、使用过程与维护负担", "现有资料不足以复原双方的操作差异。", ["G"])
    section("五、用户价值与卖点称重", "首屏先讲什么，哪些价值需要守住，哪些值得进一步投入？", VALUE,
            ["传播或产品优先级", "竞争依据", "落实方式"])
    section("六、组合优势与卖点协同", "哪些技术和效果应该合在一起讲，才能回应同一个购买顾虑？", ["组合"],
            ["购买理由", "为什么要放在一起", "建议演示"])
    doc.section("七、量价对比与竞争变化", biz.trading + biz.price_action, ["T"],
                ["竞品", "本期表现", "经营判断"],
                [(names[o.sku], o.finding, o.response) for o in biz.market])
    actions = [("渠道", names[o.sku], o.escalation) for o in biz.market if o.escalation]
    for kind, team in (("主推", "营销"), ("风险", "产品"), ("补强", "产品与研发")):
        actions += [(team, d.title, d.action) for d in groups[kind]]
    if not actions:
        actions = [("渠道", names[o.sku], o.response) for o in biz.market[:1]]
    doc.section("八、观察预警与行动建议", "近期先做什么，哪些变化出现后再调整策略？", ["G", "T"],
                ["建议负责人", "关注事项", "行动或触发条件"], actions)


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
    key = biz.market[0]
    summary = (names[key.sku] + " " + key.finding if key.priority < 9 else "") + biz.price_action
    if groups["主推"]:
        lead = groups["主推"][0]
        summary = "主推“" + lead.title + "”。" + lead.judgment + summary
    doc = Document(f"{x.products[0].name} 竞品洞察分析 · {q.channel}", summary, scope,
                   dict(related_competitors=peers, related_competitors_count=len(peers)), dict(sku_report=x))
    doc.cite("G", "所选产品的购买理由、厂家承诺与对照依据", [biz.identity, biz.review, biz.decisions, x.evidence_index])
    doc.cite("T", "同渠道成交与固定样本", [snap.weekly_edition.version, b])
    if groups["风险"]:
        doc.add("重点风险", groups["风险"][0].judgment, "G", confidence="conditional")
    if groups["主推"]:
        doc.add("传播取舍", groups["主推"][0].action, "G", confidence="conditional")
    watch = next((o for o in biz.market if o.sku != key.sku and o.priority <= 2), None)
    doc.add("观察预警", names[watch.sku] + " " + watch.finding if watch else x.alerts[0], "T", confidence="conditional")
    if groups["风险"]:
        doc.add("建议先做", groups["风险"][0].action, "G", confidence="conditional")
    _chapters(doc, x, names, groups)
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
    return doc
