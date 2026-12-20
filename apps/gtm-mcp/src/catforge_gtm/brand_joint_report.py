"""One repeatable brand brief. Keep the underlying MCP requests and analysis identities."""

from .brand_joint import BrandJoint, LeadingValue, Original, decide, link_questions, verify_roster
from .brand_value import project_brand_product_value
from .brand_value_report import describe_brand_value
from .brief import Writer, answer
from .catalog import known, normalized, require
from .categories import RoutingError
from .competitor_profile import competitor_profile_report, read_competitor_profile
from .market_size import MarketSlice, SizingFilter, market_members, read_market_study, sizing_available
from .market_size_report import OperatingInput, SizingRequest, _brand_report, _opportunity_report
from .product_value import ValueRetailIndex, read_indexed_values, value_map_available
from .product_value_report import ValueMapInput


def _peer(snapshot, index, source, window, params, sources):
    study = index.study
    peer = params["brand"]
    if not any(known(m.brand) == peer and m.sku in snapshot.catalog.grant.competitors
               for m in market_members(study)):
        return "unconfirmed", {}, None
    if not any(known(m.brand) == peer for m in market_members(study, MarketSlice(market=params["market"]))):
        return "unconfirmed", {}, None
    if not source:
        return "missing_data", {}, None
    data = read_competitor_profile(snapshot, study, window, brand=peer, market=params["market"],
                                   channel=params["channel"], value_map=source)
    args = dict(params, view="competitor_profile")
    report = competitor_profile_report(data, OperatingInput(**args), study)
    sources.append(Original(question="CR-01", tool="get_market_size", arguments=args,
                            analysis_id=report.analysis_id, path="/layout_comparison"))
    args = dict(params, brand_landscape=True, brand_comparison=True)
    position = _brand_report(study, SizingRequest(**args))
    sources.append(Original(question="MR-01", tool="get_market_size", arguments=args,
                            analysis_id=position.analysis_id, path="/landscape/lines"))
    rows = {(p.channel, p.market, p.field): p for line in position.landscape.lines
            if (p := line.row).market and not p.band}
    return "available", rows, report.layout_comparison


def assemble(snapshot, profile, comparison, query, original):
    base = dict(category_code=query.category_code, brand=profile.brand, version=profile.version)
    sources = [Original(question="CI-01", tool="get_brand_profile", analysis_id=original.analysis_id,
                        arguments=dict(base, offset=query.offset, limit=query.limit), path="/coverage_comparison")]
    rival = query.compare_brand
    if rival and normalized(rival.strip()) == normalized(profile.brand.strip()):
        raise RoutingError("对手与焦点主品牌相同，请指定另一个授权竞品主品牌。")
    params = dict(brand=profile.brand, version=profile.version, market=query.market, channel=query.channel,
                  compare_brand=rival)
    status = "missing_data" if rival else "unspecified"
    if not sizing_available(snapshot):
        return BrandJoint(**params, sources=sources, weekly_edition=None, windows=None, channels=(),
                          peer_status=status, mapped=None, top_codes=())
    window = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    timed = dict(base, **window.model_dump())
    source, values, breadth, links = None, None, None, {}
    if value_map_available(snapshot):
        source, index = read_indexed_values(snapshot, window, version=profile.version)
        values = project_brand_product_value(snapshot, source, profile.brand)
        verify_roster(profile, values, index.study)
        links = link_questions(profile, comparison, values)
        args = dict(timed, view="solutions")
        report = describe_brand_value(values, ValueMapInput(**args))
        breadth = report.value_breadth
        sources.append(Original(question="PR-01", tool="get_product_value_map", arguments=args,
                                analysis_id=report.analysis_id, path="/value_breadth"))
    else:
        index = ValueRetailIndex(read_market_study(snapshot, window, version=profile.version))
        require(set(profile.members) == {m.sku for m in market_members(index.study) if known(m.brand) == profile.brand},
                "品牌与成交成员不一致")
    study = index.study
    if query.channel and query.channel not in study.channels:
        raise RoutingError("周表未发布指定渠道。")
    common = dict(timed, channel=query.channel, market=query.market)
    results = []
    if study.channels:
        args = dict(common, brand_landscape=True, brand_comparison=True)
        position = _brand_report(study, SizingRequest(**args))
        sources.append(Original(question="MR-01", tool="get_market_size", arguments=args,
                                analysis_id=position.analysis_id, path="/landscape/lines"))
        args = dict(common, view="opportunity", opportunity_review=True)
        opportunity = _opportunity_report(study, SizingRequest(**args))
        sources.append(Original(question="MR-02", tool="get_market_size", arguments=args,
                                analysis_id=opportunity.analysis_id, path="/review/entries"))
        peer_rows, layout = {}, None
        if rival:
            status, peer_rows, layout = _peer(snapshot, index, source, window, dict(common, brand=rival), sources)
        for group in opportunity.review.channels:
            results.append(decide(index, profile, values, links, position.landscape, opportunity.review,
                                  group, peer_rows, layout))
    snapshot.check_current()
    leaders = [LeadingValue(code=r.value.definition.code, title=r.value.definition.title, skus=r.value.skus)
               for r in breadth.rows if r.value.definition.code in breadth.top_codes] if breadth else []
    return BrandJoint(**params, weekly_edition=study.weekly_edition, windows=study.windows, sources=sources,
                      price_period=study.market_map.price_period, leaders=leaders,
                      channels=results, peer_status=status, mapped=breadth.mapped if breadth else None,
                      top_codes=breadth.top_codes if breadth else ())


def _n(value, unit="元"):
    if value is None:
        return "待核"
    if 0 < abs(value) < 0.005:
        return ("不足" if value > 0 else "负值，绝对值不足") + "0.005" + unit
    return f"{value:,.2f}".rstrip("0").rstrip(".") + unit


def _name(p):
    return p.market + (" · " + (p.field_name or p.field) if p.field else "")


def _position(d):
    if not d.entry:
        return "暂无可核市场。"
    entry = d.entry
    p = entry.row.position
    status = {"growth_candidate": "增长候选", "strong_low_growth": "强势低增",
              "unknown": "资料待补", "other": "未入选"}[entry.row.status]
    detail = f"先核{_name(p)}（{status}）。"
    if p.brand and p.brand.revenue_share_pct is not None:
        detail += (f"品牌销额{_n(p.brand.revenue)}，市场{_n(p.denominator.revenue)}，"
                   f"份额{_n(p.brand.revenue_share_pct, '%')}，第{p.revenue_rank}/{p.brands_with_revenue}，"
                   f"同渠道品类基线{_n(p.baseline_revenue_share_pct, '%')}。")
    else:
        detail += "品牌量额或市场分母不足，不能判断份额。"
    detail += (f"同款覆盖{_n(entry.row.comparable_members_pct, '%')}，市场销额增速"
               f"{_n(p.market_growth.revenue_pct, '%')}，品牌份额变化{_n(entry.bridge.share_delta_pp, '个百分点')}。")
    if (entry.bridge.market_delta or 0) > 0 and (entry.bridge.share_delta_pp or 0) < 0:
        detail += "市场扩大却失份，先核主销款。"
    if entry.cautions or entry.row.missing:
        detail += "、".join((*entry.cautions, *entry.row.missing)) + "。"
    return detail


def _related(scope, audience):
    if not scope or not scope.values:
        return "该范围暂无品牌价值原文可与成交相核。"
    row = scope.values[0]
    rel, linked = row.related, row.same_question
    detail = (f"{row.title}有{len(rel.skus)}款，{rel.reported}款报额，{rel.positive}款为正"
              f"（报额{rel.totals.revenue_cells}/{rel.totals.expected_cells}格），"
              f"观察销额{_n(rel.totals.revenue)}，占本品牌在此范围销额{_n(row.structure_pct, '%')}。")
    if len(rel.skus) < 2 or rel.positive < 2:
        detail += "缺多款正销额支撑。"
    if row.example:
        ex = row.example
        task = f"解决「{ex.task[:35]}」时" if ex.task else ""
        detail += (f"其中{len(linked.skus)}款与{audience}有同题依据，{linked.reported}款报额，"
                   f"合计{_n(linked.totals.revenue)}。如{ex.model}，{task}厂家列出「{ex.solution[:45]}」。")
    else:
        detail += "此价值缺与首组客群同题的方案依据。"
    if not linked.positive:
        other = next((v for v in scope.values if v.same_question.positive), None)
        if other:
            ex = other.example
            detail += (f"另有{other.title}，{other.same_question.positive}款与{audience}同题且报正销额，"
                       f"合计{_n(other.same_question.totals.revenue)}，如{ex.model}的「{ex.solution[:36]}」。")
    if scope.revenue_leaders and row.code not in scope.revenue_leaders:
        top = next(v for v in scope.values if v.code in scope.revenue_leaders)
        detail += f"销额居首的是{top.title}（{top.related.positive}款正销额），与覆盖排序不同。"
    return detail


def _sensitivity(d):
    scope = d.scope
    detail = f"按80%覆盖门槛有{d.candidates}个候选，降至60%才增加的{len(d.relaxed_only)}个仅待核。"
    if d.counter:
        p = d.counter.row.position
        if d.counter.row.status == "strong_low_growth":
            detail += f"反看{_name(p)}，品牌份额高于基线，同款市场未增长。"
        elif (d.counter.bridge.market_delta or 0) > 0 and (d.counter.bridge.share_delta_pp or 0) < 0:
            detail += f"{_name(p)}同款市场增长，品牌却失份。"
        else:
            detail += f"{_name(p)}资料不足，先核覆盖。"
    if not scope or not scope.trials:
        return detail + "缺主力款正销额或价值原文，无法试删。"
    trial = next((t for t in scope.trials if t.unstable), scope.trials[0])
    if len(scope.trials) > 1:
        detail += f"{len(scope.trials)}款销额并列最高，已逐一试删。"
    detail += (f"去掉{trial.model}后，{scope.values[0].title}余{trial.remaining}款，"
               f"{trial.reported}款报额，{trial.positive}款为正，销额{_n(trial.revenue)}，品牌内占比{_n(trial.structure_pct, '%')}。")
    return detail + ("支持变弱或首位改变，先补证。" if trial.unstable else "仍有多款且首位不变。")


def _comparison(d, peer):
    if d.advantage_pp is None:
        return f"与{peer}缺同场可比销额，暂不比高低。"
    p, other = d.focus_position, d.peer_position
    return (f"在{_name(p)}同一分母下，品牌份额{_n(p.brand.revenue_share_pct, '%')}，"
            f"{peer}份额{_n(other.brand.revenue_share_pct, '%')}，相差{_n(d.advantage_pp, '个百分点')}。"
            f"{peer}在所查渠道范围有{d.peer_positive}款正销额。")


def describe_joint(joint, original):
    w = Writer()
    summary = original.summary
    comparison = original.coverage_comparison
    audience = comparison.groups[0].name if comparison.groups else ""
    w.add("品牌覆盖", original.summary, "/coverage_comparison", "CI-01 授权名单与客群覆盖", "coverage")
    if joint.leaders:
        first = joint.leaders[0]
        tie = "并列" if len(joint.leaders) > 1 else ""
        detail = (f"全品牌{joint.mapped}款有价值依据，{first.title}{tie}覆盖最多"
                  f"（{len(first.skus)}/{joint.mapped}，全部款中{len(first.skus)}/{comparison.total}）。")
        for d in joint.channels:
            if d.category:
                row = next(v for v in d.category.values if v.code == first.code)
                sale = row.related
                detail += f"{d.channel}有{sale.reported}款报额，{sale.positive}款为正，销额{_n(sale.totals.revenue)}。"
        summary += detail
        w.add("价值覆盖", detail, "/joint", "PR-01 直接价值支持与分渠道报额", "conditional")
    elif joint.mapped == 0:
        summary += "尚无直接价值证据。"
    if comparison.lead_at_risk:
        w.gaps.append("未归类款可能改变客群排序。")
    if joint.mapped is None:
        w.gaps.append("同版卖点、产品定义或周表未齐，暂不连接价值和成交。")
    if not joint.channels:
        w.gaps.append("无可核对的同版成交渠道，保留产品客群判断。")
    if joint.channels and not joint.price_period:
        w.gaps.append("缺同版价带依据，只报市场与战场位置。")
    if joint.peer_status == "unspecified":
        w.gaps.append("未指定对手。可回复“对手是”加登记主品牌全名，继续核对同场差距。")
    elif joint.peer_status != "available":
        w.gaps.append("请核对对手主品牌名、竞品授权与市场覆盖，暂不作比较。")
    for i, d in enumerate(joint.channels):
        info = _position(d)
        if joint.mapped is not None:
            info += _related(d.scope, audience)
            if d.category and (not d.scope or not d.scope.values) and d.category.values:
                info += "另看全品类，" + _related(d.category, audience)
        if joint.peer_status == "available":
            info += _comparison(d, joint.compare_brand)
        if d.scope and d.scope.trials and any(t.unstable for t in d.scope.trials):
            info += "试删销额首款会削弱支持或改变首位，暂列待核。"
        w.add(d.channel, info, f"/joint/channels/{i}", "MR-01/02 同场位置、价值关联款与同题款", "conditional")
    for i, d in enumerate(joint.channels):
        w.add(d.channel + "反查", _sensitivity(d), f"/joint/channels/{i}", "完整候选和逐款移除", "conditional")
    w.gaps.append("厂家表述和相关机型成交不能证明实际买家构成、购买原因、同档领先或对手意图。")
    reasons = "各渠道按市场规模中位数、同款覆盖至少80%、同款销额增长且品牌份额低于品类基线筛查。"
    reasons += "".join(d.channel + _position(d) for d in joint.channels) or "周表资料不足。"
    check = "".join(d.channel + _sensitivity(d) for d in joint.channels) or "成交资料不足，先核同版周表。"
    proof = ("只把同一款、同一选购问题、客群来源和厂家价值原栏均可核的方案相连。"
             "价值相关款占比以品牌在该范围的观察销额为分母。市场份额以该范围全部授权观察销额为分母。")
    proof += "".join(d.channel + _related(d.scope, audience) for d in joint.channels)
    questions = [answer(label, body, w.cite(body, "/joint/channels", title)) for label, body, title in (
        ("为什么先核这些市场？", reasons, "同款增速、覆盖和品类基线"),
        ("哪些款同时支持客群、价值和成交？", proof, "客群和方案的同款同题交集"),
        ("去掉主力款或放宽覆盖会改判吗？", check, "原门槛与敏感性检验"))]
    ctx = "客群与产品价值按全品牌授权款，明细分页。"
    if joint.windows:
        before = "、".join(joint.windows.previous) or "缺完整对比期"
        ctx += f"成交本期{'、'.join(joint.windows.current)}，对照{before}。各渠道分列，价值和战场重叠不相加。"
    return summary, w, ctx, "建议先核主销款缺报、在售与供货，再判断是否扩大投入。", questions
