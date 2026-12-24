"""Wave 5. Join the brand ledger to the actual group, never to a page leader."""

from typing import Literal

from .brand_drivers import Source
from .brand_exposure import risk_priority
from .brand_performance import BrandPerformance
from .brand_risk import BrandRisk
from .catalog import Digest, Record, Text, canonical_hash, require
from .market_environment import Environment
from .market_environment_report import select_changes

Goal = Literal["units", "revenue"]


class FirstCheck(Record):
    channel: Text
    reason: Literal["coverage", "conflict", "persistent", "sensitive", "product", "observe"]
    risk_index: int | None
    scope_index: int
    group_index: int | None
    tied_risks: tuple[int, ...]
    group_skus: tuple[Text, ...]
    # The brand and the group leaders can be different. Keep both populations.
    losses: tuple[Source, ...]
    offsets: tuple[Source, ...]
    group_losses: tuple[Source, ...]
    brand_sha256: Digest
    environment_sha256: Digest
    detail: Text


class OperatingReview(Record):
    method_version: Literal["1.0"] = "1.0"
    goal: Goal
    checks: tuple[FirstCheck, ...]


def _leaders(rows, goal, sign):
    ranked = [(sign * getattr(r.change, goal + "_delta"), r) for r in rows if r.change is not None]
    best = max((v for v, _ in ranked), default=0)
    return tuple(sorted((r for v, r in ranked if best > 0 and v == best), key=lambda r: r.sku))


def _names(rows, goal):
    if not rows:
        return ""
    r = rows[0]
    amount = getattr(r.change, goal + "_delta")
    unit = "台" if goal == "units" else "元"
    names = "、".join(x.model for x in rows[:2])
    if len(rows) > 2:
        names += f"等{len(rows)}款"
    tie = "并列，各" if len(rows) > 1 else ""
    own = "（含非本品，只作观察）" if any(not x.own for x in rows) else ""
    return f"{names}{own} {tie}{amount:+,.2f}{unit}"


def _movement(rows):
    if len(rows) != 1:
        return ""
    row, = rows
    c = row.change
    detail = f"{row.model}从{c.previous_units:,}台到{c.current_units:,}台"
    if row.previous_price is None or row.current_price is None:
        return detail + "，缺正销量，均价待核。"
    detail += f"，均价从{row.previous_price:,.2f}元到{row.current_price:,.2f}元。"
    if c.units_delta < 0:
        detail += ("均价已降仍减量，先核供给与覆盖。" if row.current_price < row.previous_price
                   else "先核库存和可售，不能据此认定缺货。")
    else:
        detail += "没有同步减量，先核成交结构。"
    return detail


def _reason(c, driver, group, losses, scope):
    if not driver.reconciled:
        return "coverage"
    if (any(d.opposite_share or d.opposite_amount for d in c.drivers) or scope.reporting.conflicts
            or group and (group.urgency == "check_sample" or group.reporting_conflict)):
        return "conflict"
    if group and group.urgency in ("persistent", "sensitive") and driver.metric == "revenue":
        return group.urgency
    return "product" if losses else "observe"


def _detail(goal, reason, group, ties, losses, offsets, local, driver):
    measure = "保量" if goal == "units" else "保额"
    title = group.label if group else ""
    if group and group.market_name:
        title = group.market_name + "·" + title
    start = {
        "coverage": "缺两期齐报或正市场分母，先核覆盖，不给活动候选。",
        "conflict": "先核报送、固定名单与末周恢复，暂缓价格动作。",
        "persistent": f"先核{title}连续失份额。上期份额折算差只作参照，不与品牌份额项相加。",
        "sensitive": f"先核{title}首款的影响，移去后缺基数或不再持续。",
        "product": "先查全品牌主要减量款。" if goal == "units" else "先查全品牌主要减额款。",
        "observe": "未发现可比款负贡献，先观察。",
    }[reason]
    text = measure + "，" + start
    if len(ties) > 1:
        text += f"按同一优先级、差额、规模及降幅有{len(ties)}组并列，交叠不加总。"
    if driver.reconciled and driver.net < 0:
        if driver.share_effect > 0:
            text += "市场收缩但品牌份额回升，不据此全线降价。"
        elif driver.share_effect < 0:
            text += "品牌与份额同降，需分开核供给和竞争。"
    if group and group.urgency == "persistent":
        text += (f"{title}组内首要拖累为{_names(local, goal)}。" if local else
                 f"{title}组内无该指标负贡献，不能将全品牌减量或减额款归入该组。")
    if losses:
        text += "全品牌负向首位" + _names(losses, goal) + "。"
    if offsets:
        text += "全品牌正向首位" + _names(offsets, goal) + "。"
    target = local if reason == "persistent" else losses
    return text + _movement(target)


def _key(row):
    return row.channel, row.kind, row.market_name, row.key


def operating_review(brand: BrandPerformance, environment: Environment, risks: BrandRisk, goal: Goal):
    require(brand.version == environment.version == risks.version
            and brand.market_edition == environment.market_edition == risks.market_edition
            and brand.scope == environment.scope == risks.scope
            and brand.windows == environment.windows == risks.windows
            and brand.weekly_edition == environment.weekly_edition == risks.weekly_edition
            and brand.brand_name == risks.brand_name and brand.market_name == environment.selection.market == risks.market_name,
            "复盘的主体、窗口或版本不一致")
    changes, _ = select_changes(environment)
    index = {_key(row): i for i, row in enumerate(changes)}
    require(len(index) == len(changes), "经营环境分组重复")
    roster = {(g.kind, g.market_name, g.key): set(g.members) for g in environment.shifts}
    checks = []
    for c, review in zip(brand.channels, risks.reviews, strict=True):
        scope_index = index[c.channel, "scope", None, "scope"]
        scope = changes[scope_index]
        fixed = scope.reporting.groups[0]
        require(c.market == scope.observed and c.market_members_sha256 == scope.members_sha256
                and c.market_week_sha256 == environment.market_week_sha256[c.channel],
                "市场全名单、观察账或末周成交不符")
        for d in c.drivers:
            require((d.matched_market_sha256, d.market_evidence_sha256, d.market_before, d.market_after) ==
                    (fixed.members_sha256, fixed.evidence_sha256, getattr(scope.market, "previous_" + d.metric),
                     getattr(scope.market, "current_" + d.metric)), "经营分解与环境分母不符")
        require(c.channel == review.channel, "风险与主品牌渠道不符")
        driver = next(d for d in c.drivers if d.metric == goal)
        rows = c.mix.products
        losses, offsets = _leaders(rows, goal, -1), _leaders(rows, goal, 1)
        group = risks.decisions[review.risk] if review.risk is not None else None
        group_index, local, ties, selected = None, (), (), []
        if group:
            group_index = index[_key(group)]
            change = changes[group_index]
            members = roster[group.kind, group.market_name, group.key]
            selected = [r for r in rows if r.sku in members and r.change]
            require(change.channel == c.channel and change.reporting.groups[0].members_sha256 == group.matched.members_sha256
                    and canonical_hash(sorted(r.sku for r in selected)) == group.matched.brand_sha256,
                    "风险组与品牌齐报名单不符")
            local = _leaders(selected, goal, -1)
            ties = tuple(i for i, other in enumerate(risks.decisions)
                         if other.channel == c.channel and risk_priority(other)[:4] == risk_priority(group)[:4])
        reason = _reason(c, driver, group, losses, scope)
        checks.append(FirstCheck(
            channel=c.channel, reason=reason, risk_index=review.risk, group_index=group_index, scope_index=scope_index,
            tied_risks=ties, group_skus=sorted(r.sku for r in selected), losses=losses, offsets=offsets, group_losses=local,
            brand_sha256=canonical_hash(c.model_dump(mode="json", exclude={"products"})),
            environment_sha256=canonical_hash([r.model_dump(mode="json") for r in changes if r.channel == c.channel]),
            detail=_detail(goal, reason, group, ties, losses, offsets, local, driver)))
    return OperatingReview(goal=goal, checks=checks)
