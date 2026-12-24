"""Intersect PI-03 supply and PI-01 matched responses, preserving their distinct windows."""

from .catalog import require
from .market_size import market_members
from .need_choice import Briefing, Decision, EvidenceStep, LineData, NeedChoice, Supply, Trial, report
from .portfolio_plan_report import describe_portfolio_plan
from .product_value_report import ValueMapRequest, get_product_value_map


def common_trial(d, gap, roster):
    """Require two independent, observed models in the same field after joining the two studies."""
    cell = d.cell
    if (d.action != "prototype" or gap.direction != "test_new" or not gap.comparable or not gap.standards
            or (cell.market, cell.band, cell.need, cell.value) != (gap.market, gap.band, gap.need_key, gap.value_code)
            or gap.partial or gap.unresolved or gap.other_own or cell.unresolved or cell.own or not cell.own_scope):
        return None
    for field in gap.fields:
        matched = set(field.reference_skus) & set(d.fields.get(field.code, ())) & set(d.supported)
        peers = {p.sku: p for p in gap.competitors if p.sku in matched and p.sku in cell.market_reference
                 and p.revenue > 0 and p.sku in roster and (roster[p.sku].model, roster[p.sku].role,
                     roster[p.sku].band, roster[p.sku].revenue, roster[p.sku].evidence_id)
                 == (p.model, "competitor", cell.band, p.revenue, p.evidence_id)}
        if len({p.model for p in peers.values()}) < 2 or len({p.evidence_id for p in peers.values()}) < 2:
            continue
        standard = gap.standards[0]
        order = sorted(peers, key=lambda k: (-peers[k].revenue, k))
        return Trial(band=cell.band, value=cell.value, field=field.code, standard=standard.standard,
                     prerequisites=standard.prerequisites, skus=order, models=[peers[k].model for k in order],
                     evidence_ids=[*standard.evidence_ids, *(peers[k].evidence_id for k in order)],
                     proof_sha256=d.proof_sha256)
    return None


def reconcile(plan, review, new, need, authorized):
    base, rows = plan.business, new.review
    members = {m.sku: m for m in base.members}
    require((new.version, new.scope, new.channel, new.weekly_edition, new.market, new.week, new.price_period,
             new.selected_need) == (plan.version, plan.scope, plan.channel, base.weekly_edition, base.selection.market,
                                    base.windows.current[-1], plan.price_period, need)
            and plan.layout_week == new.week and review.windows == base.windows
            and review.version == new.version and review.channel == new.channel
            and review.weekly_version == new.weekly_edition.version and not review.remove_skus,
            "全线经营窗口、同题末周或授权版本不一致")
    own = {m.identity.sku: m for m in plan.roles}
    expected = {m.sku for m in authorized if m.brand == base.brand}
    require(len(own) == len(plan.roles) == len(members) == len(base.members) and members.keys() == own.keys() == expected
            and review.own_count == len(authorized)
            and all(row.identity == members[s] and s in rows.roster and rows.roster[s].role == "own"
                    and row.identity.brand == base.brand and row.identity.model == rows.roster[s].model
                    and row.market_position.band == rows.roster[s].band for s, row in own.items()),
            "品牌成员、身份或同周价格不一致")
    links = {link.sku for link in review.links if link.sku in members and link.need == need and link.nodes
             and link.fields and link.evidence_ids and (not new.selected_band or
                                                        rows.roster[link.sku].band == new.selected_band)}
    pending = {s for s in own if not rows.roster[s].band or not own[s].market_position.pairs}
    pending.update(review.unknown_brand)
    pending.update(m.sku for m in authorized if not m.brand)
    pending.update(rows.unknown_own_market)
    eligible = {(gap.band, gap.value_code): gap for gap in review.opportunities if gap.need_key == need}
    tests = []
    comparable = bool(rows.rules and review.comparable_bands and review.band_basis == rows.band_basis)
    if comparable and not pending and not links:
        for d in rows.directions:
            c = d.cell
            gap = eligible.get((c.band, c.value))
            if gap and (trial := common_trial(d, gap, rows.roster)):
                tests.append(trial)
    return Supply(
        need=need, label=next((e.need for e in rows.examples), need), brand=base.brand,
        market=new.market, channel=new.channel, weekly_version=review.weekly_version, current=base.windows.current,
        previous=base.windows.previous, price_period=new.price_period, members=sorted(members), pending=sorted(pending),
        alternatives=sorted(links), union=rows.combined_skus, value_tests=tests, comparable=comparable,
        revenue=None if rows.combined.revenue is None else str(rows.combined.revenue),
        units=None if rows.combined.units is None else str(rows.combined.units))


def consider_line(snapshot, query, study, sources, coverage):
    plan = sources.plan
    ordinary = query.model_copy(update={"line_need": None, "line_band": None})
    original = describe_portfolio_plan(plan, ordinary, coverage)
    key = query.line_need
    require(key in sources.layout.needs, "请核对本版的通用需求键，不使用单款题号替代")
    request = ValueMapRequest(view="new_product", category_code=query.category_code, market=query.market,
                              channel=query.channel, week=plan.layout_week, weeks=1, version=plan.version,
                              need=key, band=query.line_band)
    candidate = get_product_value_map({query.category_code: snapshot}, request)
    authorized = [m for m in market_members(study, plan.business.selection) if m.sku in snapshot.catalog.grant.own]
    s = reconcile(plan, coverage, candidate.new_product_plan, key, authorized)
    s = s.model_copy(update={"label": sources.layout.needs[key]})
    names = {r.identity.sku: r.identity.model for r in plan.roles}
    other = "、".join(names[k] for k in s.alternatives[:3])
    prior = f"对照期{s.previous[0]}至{s.previous[-1]}" if s.previous else "对照期待核"
    people = (f"{s.brand} · {s.market} · {s.channel}，本期{s.current[0]}至{s.current[-1]}，{prior}。"
              f"核对全线{len(s.members)}款的「{s.label}」。"
              + (f"有同题回应的包括{other}。" if other else "暂未核到同题同场回应。"))
    scope = dict(version=plan.version, channel=s.channel)
    line = EvidenceStep(question_id="PI-03", analysis_id=original.analysis_id, **scope,
                        period=f"{s.current[0]}–{s.current[-1]}", fact=people,
                        limitation=f"另有{len(s.pending)}款的归属、分档或回应待核。不能据此判断缺货或缺功能。",
                        reconsider="若现款同条件达标且渠道有货，先用现款，不新增。",
                        evidence_ids=[coverage.contribution_analysis_id])
    observed = (f"{plan.layout_week}按机型去重，同题组合并集{len(s.union)}款，"
                f"销量{s.units}台、销额{s.revenue}元。" if s.union else "没有可核算的同题分档成交。")
    if not s.comparable:
        observed = "本版无可比价带，不能确认同档空缺。"
    trial = s.value_tests
    direction = "尚无同时通过两项研究的补位方向。"
    if trial:
        lead = trial[0]
        direction = (f"优先验证{lead.band}档的「{sources.layout.values[lead.value]}」。"
                     f"对照{'、'.join(lead.models[:2])}，按「{lead.standard}」复测。"
                     + ("须满足" + "、".join(lead.prerequisites) + "。" if lead.prerequisites else ""))
    proof = EvidenceStep(question_id="PI-01", analysis_id=candidate.analysis_id, **scope, period=plan.layout_week,
                         fact=observed + direction, limitation="销量不是需求人数，工程、成本和真实需求仍待核。",
                         reconsider="撤去主对标后若只余单款，先补样本。改款能解决就停止新增。",
                         evidence_ids=[candidate.new_product_plan.review.combined_sha256,
                                       *(trial[0].evidence_ids if trial else ())])
    outcome, summary = ("supply", "先查同题现款的条件和供给，不急于另开新品。") if other else (
        ("prototype", "先排除缺货和改款可行性，再试新品。") if trial else
        ("verify", "先补本品与同档证据，暂不建议立新品。"))
    goal = NeedChoice(market=query.market, brand=query.brand, need=key, band=query.line_band,
                      week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    decision = Decision(request=Briefing(choice=goal, channel=s.channel), supply=s, outcome=outcome,
                        sources=(line, proof), gaps=("全线研究不自动选择机型或改稿。请给出具体款及使用条件再核卖点与改款。",))
    snapshot.check_current()
    return report(LineData(scope=plan.scope, version=plan.version, summary=summary,
                           portfolio_plan=plan, coverage_review=coverage, decision=decision))
