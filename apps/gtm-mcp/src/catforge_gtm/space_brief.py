"""MR-06: keep current position separate from the fixed-capacity scenario."""

from decimal import Decimal

from .brief import Finding, Writer, answer
from .catalog import canonical_hash
from .product_space import ChannelSpace, ProductSpace

_EXCLUSIONS = {"missing_week": "缺周", "missing_value": "缺量或额", "nonpositive": "零量或零额",
               "crossed": "跨档", "other_band": "不同档"}


def _fmt(value, suffix=""):
    if value is None:
        return "未知"
    if value and abs(value) < Decimal("0.01"):
        return ("负" if value < 0 else "") + "不足0.01" + suffix
    return f"{value:,.2f}" + suffix


def _order(row, metric):
    group = {"unavailable": 0, "gap": 1, "reached": 2}
    value = row.added_units if metric == "units" else row.added_revenue
    return group[row.assessment.status], -(value or 0), row.channel


def _volumes(row):
    unit = "台等效销量" if row.added_units % 1 else "台"
    return f"{_fmt(row.added_units, unit)}、{_fmt(row.added_revenue, '元销额')}"


def _scenario(row: ChannelSpace, selection):
    audit = row.assessment
    scope = f"筛档前{row.selected_members}款，观察销量{_fmt(row.observed_market_units, '台')}。"
    peers = f"{row.price_band}档有{len(row.comparable_peers)}款有效参考。" if row.price_band else ""
    if row.missing:
        target = (f"指定销量份额{selection.target_share_pct:f}%也需合格基准。"
                  if selection.target_share_pct is not None else "")
        return "基准不足", scope + peers + row.missing + "，不估新增量额。" + target
    basis = "指定目标" if row.reference_basis == "user_target" else "参考款销量份额中位数"
    reference = (f"{selection.target_share_pct:f}%" if row.reference_basis == "user_target"
                 else _fmt(row.reference_share_pct, "%"))
    difference = ("+" if audit.gap_pp > 0 else "") + _fmt(audit.gap_pp, "个百分点")
    detail = (scope + peers + f"含本款的同档容量{_fmt(row.comparable_units, '台')}。"
              f"本款同档销量份额{_fmt(row.current_share_pct, '%')}，{basis}{reference}，目标减当前为{difference}。"
              f"目标对应{_fmt(audit.target_units, '台等效销量')}，按本款成交均价{_fmt(row.price_assumption_cny, '元')}，"
              f"情景增量{_volumes(row)}。")
    return ("有差距" if audit.status == "gap" else "已达到"), detail


def _observed(retail, base):
    own = retail.retail
    detail = (f"本款销量{_fmt(own.units, '台')}、销额{_fmt(own.revenue, '元')}，"
              f"量、额分别报告{own.reported_volume_weeks}、{own.reported_revenue_weeks}周。")
    if base:
        detail += (f"基础市场观察销量{_fmt(base.size.current.units, '台')}，本款观察量份额"
                   f"{_fmt(base.units_share_pct, '%')}，完整销量机型中排名"
                   f"{base.units_rank or '未知'}/{base.ranked_units_skus}。"
                   f"观察销额{_fmt(base.size.current.revenue, '元')}，本款观察额份额"
                   f"{_fmt(base.revenue_share_pct, '%')}，完整销额机型中排名"
                   f"{base.revenue_rank or '未知'}/{base.ranked_revenue_skus}。")
    return detail


def space_findings(data: ProductSpace, metric):
    w = Writer()
    position = data.position
    model = position.product
    scope = model.market or "市场归属待核"
    weeks = position.windows.current
    when = weeks[0] if len(weeks) == 1 else f"{weeks[0]}至{weeks[-1]}"
    fields = data.selection.reference_fields
    region = "、".join(fields) + ("并集去重" if len(fields) == 2 else "") if fields else "基础市场"
    basis = f"{scope}，{when}（{len(weeks)}周），按{region}筛选本款与参考机型。"
    if not data.scenarios:
        basis = f"{scope}，{when}（{len(weeks)}周），缺少市场归属或渠道，不估新增量额。"
    bound = f"分界周{data.price_period}，仅使用该版已覆盖的渠道和市场。" if data.band_basis else "未绑定同版价带。"
    if data.band_basis and data.price_period not in position.weekly_edition.weeks:
        bound = "周表未覆盖价带分界周。"
    subject = w.cite(basis, "/position", "MR-05 授权机型、市场和周窗")
    chosen = w.cite(region, "/selection", "指定战场和销量份额目标")
    channels = {r.channel: (i, r) for i, r in enumerate(position.retail)}
    base = {p.size.channel: (i, p) for i, p in enumerate(position.places) if p.field is None}
    order = sorted(enumerate(data.scenarios), key=lambda pair: _order(pair[1], metric))
    leads = []

    def observed(channel):
        index, row = channels[channel]
        place, current = base.get(channel, (None, None))
        detail = _observed(row, current)
        source = "BA-05 本款成交 " + canonical_hash(row.retail.model_dump(mode="json"))
        refs = [w.cite(detail, f"/position/retail/{index}/retail", source)]
        if current:
            refs.append(w.cite(detail, f"/position/places/{place}", "MR-05 观察位置 " + current.size.evidence_sha256))
        w.findings.append(Finding(label=f"{channel} · 市场现状", detail=detail, evidence_refs=refs,
                                  confidence="observed" if current and row.retail.units is not None else "coverage"))
        return refs[0]

    for i, row in order:
        status, detail = _scenario(row, data.selection)
        lead = row.missing if row.missing else "可比组已达目标" if row.assessment.status == "reached" else (
            "达到目标还差" + _volumes(row))
        leads.append(f"{row.channel}{lead}。")
        own = observed(row.channel)
        path = f"/scenarios/{i}"
        ref = w.cite(detail, path, "逐周同档与成交 " + row.assessment.evidence_sha256)
        w.findings.append(Finding(label=f"{row.channel} · {status}", detail=detail,
                                  evidence_refs=(ref, subject, chosen, own),
                                  confidence="coverage" if row.missing else "conditional"))
        counts = row.assessment.excluded_peers
        reasons = [f"{label}{getattr(counts, key)}款" for key, label in _EXCLUSIONS.items() if getattr(counts, key)]
        if reasons:
            w.add(f"{row.channel} · 参考排除", "、".join(reasons) + "。每款只计首个不合格原因。",
                  path + "/assessment/excluded_peers", "筛档前成员 " + row.assessment.member_sha256, "coverage")
    if not data.scenarios:
        for channel in channels:
            observed(channel)
        if not channels:
            w.add("市场归属", basis, "/position", "MR-05 授权机型、市场和周窗", "coverage")
        w.gaps.append("缺少基础市场归属或授权渠道，只保留可核实的本款资料，不能估算同档空间。")
    summary = f"{model.model} · {basis}" + "".join(leads)
    context = (bound + "同一渠道每周量额均为正、全期留在本款同一档，至少两款参考。观察份额与同档份额分母不同。"
               "按同档总销量和本款成交均价不变试算，渠道分列不相加。等效销量未按整台进位，不预测实际需求或利润。")
    questions = (
        answer("参考份额如何选？", "在同渠道选全期逐周有效且与本款同档的其他机型，至少两款。"
               "默认取它们的销量份额中位数，指定销量份额也须满足相同门槛。", subject, chosen),
        answer("目标低于当前份额时怎么算？", "有合格同档基准且本款已达到目标时，新增量额为零。"
               "缺基准时保留未知，不能据此判断已经达到。", chosen),
        answer("两个战场如何统计？", "先对本款直接参与的两个战场取成员并集去重，再按渠道逐周筛同档机型。", subject, chosen),
    )
    return w, summary, context, questions
