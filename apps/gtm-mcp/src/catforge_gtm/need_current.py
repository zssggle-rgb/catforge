"""Wave 6: one immutable SKU, one consumer task. Do not compare local Q numbers."""

from .catalog import ProductScope, Selector, normalized, require
from .conditions import Dimension, check_condition
from .consumer_map import _basis
from .demand import read_consumer_demands
from .knowledge import read_products
from .market_size_report import SizingRequest, get_market_size
from .message_strategy import selected_claim
from .need_choice import Briefing, ChoiceData, CopyAudit, Current, Decision, EvidenceStep, Identity, report
from .products import PairRequest, compare
from .profile import ProfileRequest, get_sku_profile


def identity(product):
    return Identity(sku=product.sku, node=product.node, model=product.model, brand=product.brand)


def tasks(route):
    return tuple(sorted({"task:" + tag.code for t in route.tasks for tag in t.tags}))


def check_copy(snap, sku, quotes, conditions):
    """Last observed copy per source. A mention is not proof of current publication."""
    history = snap.observations
    if not history or not history.revisions:
        return ()
    require(history.scope == ProductScope(**snap.scope.model_dump(include=set(ProductScope.model_fields))),
            "历史文案与本款快照不一致")
    latest = {}
    for row in history.revisions:
        if row.sku != sku:
            continue
        require("revisions" in history.windows, "文案缺少授权时间范围")
        history.windows["revisions"].contains(row.period)
        prior = latest.get(row.source)
        require(not prior or prior.period != row.period or prior == row, "同日同源的文案记录冲突")
        if not prior or prior.period < row.period:
            latest[row.source] = row
    result = []
    for source, row in sorted(latest.items()):
        titles = [normalized(t) for t in row.titles]
        found = [i for i, title in enumerate(titles) if any(normalized(q) in title for q in quotes)]
        complete = [i for i in found if conditions and all(normalized(p) in titles[i] for p in conditions)]
        result.append(CopyAudit(revision=row, quoted=found, qualified=complete))
    return tuple(result)


def _published(copies, claim):
    if not copies:
        return "没有已发布稿的同款记录，不能断言原文案有误。"
    first = copies[0]
    index = first.quoted[0] if first.quoted else 0
    text = first.revision.titles[index]
    if not claim:
        status = "缺可核主张，暂不判稿。"
    elif index in first.qualified:
        status = "同条提到所列前提，仍需核对语义。"
    elif first.quoted:
        status = "可见原句片段，需核对语义及使用条件。"
    else:
        status = "未逐字匹配，不能断言漏讲。"
    return (f"{first.revision.source}在{first.revision.period}记录「{text}」。"
            + status + "历史记录不能证明当前仍在投。")


def _includes(need, key, response=None):
    # CI-03 only uses concern codes when no task was mapped. A concern
    # from another response to the same question must not qualify this one.
    kind, tags = _basis(need)
    prefix, _, code = key.partition(":")
    return kind == prefix and code in tags and (kind == "task" or response is None or
                                               any(tag.code == code for tag in response.common))


def _focus(demand, query):
    matching = [n for n in demand.needs if (not query.focus_need or n.number == query.focus_need)
                and _includes(n, query.need_choice.need)]
    require(matching, "请核对本款题号与同一通用需求键，不能用另一款的题号")
    require(len(matching) == 1, "该需求对应多个选购问题，请选本款的" + "、".join(n.number for n in matching))
    return matching[0]


def _peer_questions(demand, key, route):
    return tuple(sorted(n.node for n in demand.needs if any(
        c.standard == route.standard and any(
            r.point and r.quotes and r.prerequisites == route.prerequisites and _includes(n, key, r)
            for r in c.responses) for c in n.criteria)))


def _measure(check):
    if isinstance(check.condition, Dimension):
        c = check.condition
        target = f"机身{'宽' if c.metric == 'body_width' else '深'}上限{c.maximum:f}{c.unit}"
        if check.excess is not None and check.excess > 0:
            return f"{target}，超出{check.excess:f}{c.unit}。"
    else:
        target = "开门90°完整取出抽屉"
    state = {"pass": "本项资料符合", "fail": "本项资料不符合", "unknown": "缺少一致原文，待测"}
    return f"{target}，{state[check.status]}。"


def _comparison(snap, query, own, checks, route, claim, keys):
    version = snap.version
    peer, peer_checks, peer_nodes = None, (), ()
    label = "".join(map(_measure, checks))
    opening = query.need_choice.opening
    if opening:
        label += f"柜位净{opening.axis}{opening.value:f}{opening.unit}，需扣除两侧或背部预留，不能作为机身上限。"
    source = period = None
    refs = {k for c in checks for o in c.observations for k in o.evidence_ids}
    boundary = "未给对标或成交渠道，先核本款，不判断相对优劣。"
    if query.competitor:
        target = Selector(role="competitor", lookup=query.lookup, value=query.competitor)
        sku = snap.catalog.resolve_sku(target)
        require(sku != own.sku, "不能将现款作为自己的对标")
        peer = identity(snap.catalog.products[sku])
        if query.channel:
            args = PairRequest(own=own.sku, competitor=sku, view="iteration_plan", channel=query.channel,
                               conditions=query.conditions, version=version)
            receipt = compare(snap, args)
            p = receipt.iteration_plan
            source, period = receipt.analysis_id, p.benchmark_week
            pair = p.comparison
            require(p.version == version and p.channel == query.channel and identity(pair.own.definition.product) == own
                    and identity(pair.competitor.definition.product) == peer and
                    tuple(o.target for o in p.obstacles) == checks, "对照的机型、条件或版本不一致")
            # A criterion and its prerequisites must travel with each side.
            if claim and len(keys) == 1:
                peer_nodes = _peer_questions(pair.competitor.demand, keys[0], route)
            matched = [a for a in p.alignments if claim and a.question_nodes[0] == claim.need_node
                       and a.question_nodes[1] in peer_nodes and a.status == "trial"]
            comparable = bool(matched and p.in_group)
            boundary = ("同档同题，仍须复测。" if comparable else
                        "缺同档或同任务同标准对照，不判断相对强弱。")
            peer_checks = tuple(o.competitor for o in p.obstacles if o.competitor is not None)
            refs.update(k for c in peer_checks for o in c.observations for k in o.evidence_ids)
            label += f"对标{peer.model}按相同量法核对。" + "".join(map(_measure, peer_checks))
            if period:
                label += f"同档参照取{query.channel}的{period}，不替代全线经营窗口。"
            if comparable and any(o.verdict == "alternative" for o in p.obstacles):
                label += "有本款未通过而对照款通过的硬限制，优先做同条件改款试验。"
    hard = any(c.status == "fail" for c in checks)
    if not label:
        label = "尚未给出同口径可核的硬限制。"
    advice = ("先试改铰链和抽屉行程，保住可用空间。" if any(
        c.status == "fail" and c.condition.metric == "drawer_removal_90" for c in checks) else
        "先试缩减超限的机身尺寸，并复核有效容积。" if hard else
        "核同款安装图、散热预留、开门与取屉实测，不能把机身尺寸当成装好后的效果。" if
        opening or checks or set(query.message_focus.topics) & {"小厨房", "嵌入"} else
        "补同场景、同标准实测。仅在现款不达标时试改，原任务也须保住。")
    return peer, peer_checks, peer_nodes, EvidenceStep(
        question_id="PI-02", analysis_id=source, version=version, channel=query.channel, period=period,
        fact=label, limitation=boundary, reconsider=advice, evidence_ids=sorted(refs))


def _media(snap, common, choice, claim, blocked):
    stages = []
    if not choice.campaign:
        return stages, None, None
    binding = script_binding = None
    if blocked or not claim:
        for section in (["CS-02", "CS-03"] if choice.script else ["CS-02"]):
            stages.append(EvidenceStep(question_id=section, version=snap.version, analysis_id=None,
                                       fact="暂不使用原卖点制作。", limitation="同题主张或使用条件未过关。",
                                       reconsider="先撤下相关口播、字幕和画面。"))
        return stages, None, None
    prepared = dict(**common, campaign_brief=choice.campaign)
    result = get_sku_profile({snap.scope.category_code: snap}, ProfileRequest(profile_type="campaign_plan", **prepared))
    plan = result.campaign
    delivery = plan.delivery
    require(result.version == snap.version and delivery and delivery.claim == claim and delivery.binding,
            "宣传方案未沿用本款同题主张")
    binding = delivery.binding
    instructions = "".join(p.task.instruction for p in plan.channels if p.task) or delivery.preparation
    stages.append(EvidenceStep(question_id="CS-02", analysis_id=result.analysis_id, version=snap.version,
                               fact=delivery.objective + instructions, limitation=delivery.release,
                               reconsider=delivery.stop, evidence_ids=claim.source_ids))
    if choice.script:
        task = ProfileRequest(profile_type="content_script", script_brief=choice.script, **prepared)
        result = get_sku_profile({snap.scope.category_code: snap}, task)
        script = result.content_script
        audit = script.review
        require(result.version == snap.version and audit and audit.lead == claim and audit.campaign_binding == binding,
                "脚本主张、场景或素材与方案不一致")
        script_binding = audit.campaign_binding
        text = " ".join(f"{s.label}　{s.wording} {s.editorial}" for s in script.sections or script.preview_sections)
        if text and audit.mode == "preview":
            text = "仅作文字核对，不拍摄、制作或发布。" + text
        stages.append(EvidenceStep(question_id="CS-03", analysis_id=result.analysis_id, version=snap.version,
                                   fact=text or "暂不出镜，先选定客群、使用场景与行动目标。",
                                   limitation=audit.limits, reconsider="素材或许可撤回即停用相应画面和台词。",
                                   evidence_ids=claim.source_ids))
    return stages, binding, script_binding


def _line(snap, query, own, keys):
    choice = query.need_choice
    if choice.brand:
        require(own.brand == choice.brand, "品牌与所给机型不一致")
    if not (choice.market and own.brand and query.channel and len(keys) == 1):
        return None, [EvidenceStep(
            question_id="PI-03", version=snap.version, channel=query.channel, analysis_id=None,
            fact="未核清同品牌全线的其他现款及价带。", limitation="需一个同题任务键、品牌、基础市场和成交渠道。",
            reconsider="先排除其他现款可承接、资料未齐及缺货，再考虑新品。")]
    q = SizingRequest(category_code=snap.scope.category_code, brand=own.brand, channel=query.channel,
                      market=choice.market, view="portfolio_plan", week=choice.week, weeks=choice.weeks,
                      compare_week=choice.compare_week, line_need=keys[0], line_band=choice.band, version=snap.version)
    decision = get_market_size({q.category_code: snap}, q).decision
    require(own.sku in decision.supply.members, "本款不属于所选基础市场和品牌")
    return decision.supply, list(decision.sources)


def decide_current(snap, selector, query):
    choice = query.need_choice
    sku = snap.catalog.resolve_sku(selector)
    require(sku in snap.catalog.grant.own, "请指定一款已授权本品，不能用竞品代替现款")
    current = read_products(snap, [selector], version=snap.version).products[sku]
    own = identity(current.identity)
    by_category = {snap.scope.category_code: snap}
    base = dict(sku=sku, category_code=snap.scope.category_code, version=snap.version)
    focus = query.focus_need
    if choice.need:
        demand, = read_consumer_demands(snap, [selector], version=snap.version).values()
        selected = _focus(demand, query)
        focus = selected.number
    common = dict(**base, focus_need=focus, message_focus=query.message_focus)
    original = get_sku_profile(by_category, ProfileRequest(**common, profile_type="message_strategy"))
    strategy = original.strategy
    require(identity(strategy.product) == own and strategy.version == snap.version, "现款身份或版本不一致")
    # A width-only question is not a request for the best general-purpose
    # slogan. Keep the measured facts without borrowing another task.
    scoped = focus or query.message_focus.topics or query.message_focus.audience
    claim = selected_claim(strategy) if scoped else None
    message = strategy.messages[0] if claim else None
    route = message.routes[0] if message else None
    keys = (choice.need,) if choice.need else tasks(route) if route else ()
    if claim and choice.need:
        require(selected.node == claim.need_node and any(
            c.node == claim.criterion_node and any(r.point and r.point.node == claim.point_node
                and _includes(selected, choice.need, r) for r in c.responses) for c in selected.criteria),
            "首位主张不属于当前需求的直接回应，请核对选购标准")
    quotes = tuple(q.excerpt for q in message.point.quotes) if message else ()
    checks = tuple(check_condition(current, c) for c in query.conditions)
    hard = any(c.status == "fail" for c in checks)
    uncertain = choice.opening is not None or any(c.status == "unknown" for c in checks)
    peer, peer_checks, peer_nodes, iteration = _comparison(snap, query, own, checks, route, claim, keys)
    fact = (f"本款厂家原话「{quotes[0]}」，对应「{route.question}」的标准「{route.standard}」。"
            if message else strategy.gaps[0] if scoped else "仅核实所给尺寸条件，不借其他任务的卖点。")
    if route:
        people = tuple(route.local_audiences.values()) or tuple(a.name for a in route.audiences)
        fact += f"面向{'、'.join(people)}，使用场景为{'、'.join(x.name for x in route.scenes)}。"
        if route.prerequisites:
            fact += "前提为" + "、".join(route.prerequisites) + "。"
        fact += "".join(limit for limit in claim.limits if limit not in route.prerequisites)
    proposal = ("撤下冲突的适配承诺，先核条件。" if hard or uncertain else
                f"拟议表达：{claim.suggestion}" if claim and claim.suggestion else "先补同题原文和使用条件。")
    copies = check_copy(snap, sku, quotes, route.prerequisites if route else ())
    first = EvidenceStep(question_id="CS-01", version=snap.version, analysis_id=original.analysis_id,
                         fact=fact, limitation=_published(copies, claim), reconsider=proposal,
                         evidence_ids=(*(claim.source_ids if claim else ()), *(x.revision.evidence_id for x in copies)))
    supply, line = _line(snap, query, own, keys)
    media, campaign, script = _media(snap, common, choice, claim, hard or uncertain)
    alternatives = set(supply.alternatives) - {sku} if supply else set()
    if hard and alternatives:
        outcome, action = "supply", "本款超出限制，停用对应承诺。改款前先查其他现款的条件和供给。"
    elif hard:
        outcome, action = "iterate", "所给硬限制不通过，先停用对应承诺，安排改款验证。"
    elif alternatives and (uncertain or not claim):
        outcome, action = "supply", "先核其他现款的同题条件和在售情况，暂不新增。"
    elif uncertain or not claim:
        outcome, action = "verify", "先补同题证据，不据此判定产品缺陷。"
    else:
        outcome, action = "copy", "先核现款能否兑现，优先把适用条件讲清楚。"
    goal = Briefing(choice=choice, focus=query.message_focus, focus_need=query.focus_need,
                    channel=query.channel, conditions=query.conditions)
    audit = Decision(request=goal, supply=supply, outcome=outcome, sources=[first, iteration, *line, *media],
                     gaps=("单周销售不证明持续在售。改后仍需验证原任务、成本、工程及供给。",))
    evidence = Current(version=snap.version, scope=strategy.scope, product=own, competitor=peer, claim=claim,
                       question=route.question if route else None, standard=route.standard if route else None,
                       prerequisites=route.prerequisites if route else (), task_keys=keys, quotes=quotes,
                       copies=copies, checks=checks, peer_checks=peer_checks, peer_nodes=peer_nodes,
                       campaign_binding=campaign, script_binding=script)
    snap.check_current()
    return report(ChoiceData(scope=strategy.scope, version=snap.version, summary=f"{own.model}。{action}",
                             strategy=evidence, decision=audit))
