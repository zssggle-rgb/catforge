"""Evidence-bound explanations for the competitor strategy study."""

from .brief import Writer, answer

LIMITS = ("仅凭成交、登记或行情不能确认策略转向。首见和登记均不等于首销，同源文案变化不能证明改款。",
          "采价与文案按品牌授权竞品核对，未映射到成交渠道。报价不等于成交价，促销权益、库存、可售及配置历史待核。")


def conclusion(profile, periods, checks):
    scope = profile.market or "全品类"
    lead = f"{profile.brand}·{scope}，{len(profile.members)}款。暂不能确认产品或价格策略转向。"
    if len(periods) < 3:
        return lead + f"仅有{len(periods)}个完整观察窗，缺连续三窗依据。"
    if profile.market:
        return lead + "指定单一市场，只能核对范围内的成交和动作，无法比较跨市场转移。"
    if not checks.comparable:
        return lead + "缺少可判断的三窗同款市场构成，不能据此认定没有变化。"
    return (lead + f"同渠道同款有{checks.comparable}个可比市场与渠道组合，"
            f"{checks.sustained}个连续同向且首末差至少五个百分点。")


def _numbers(values, suffix=""):
    return "→".join(f"{v:.2f}{suffix}" if v is not None else "未知" for v in values)


def _price(step):
    period = f"第{step.start + 1}到第{step.start + 2}窗"
    if not step.skus:
        return period + "无共同正销量样本，不能分解。"
    text = (f"{period}，{len(step.skus)}款均价{step.before:.2f}→{step.after:.2f}元，"
            f"按前窗销量权重计算，同款价格项{step.price:+.2f}元，销量结构项{step.mix:+.2f}元。"
            f"其中{len(step.rising)}款升、{len(step.falling)}款降。")
    if step.opposite:
        text += "均价和同款价格项方向相反。"
    return text


def _market(m):
    d = m.fixed
    status = {"toward": "持续上移", "away": "持续下移", "no_sustained_shift": "未达到连续同向且累计五点",
              "unavailable": "缺可比依据"}[d.shift]
    text = f"{d.market}占品牌同款销额{_numbers(d.shares, '%')}，{status}。"
    if m.sample_conflict:
        text += f"全样本占比{_numbers(m.observed.shares, '%')}，有反向变化，不能推广。"
    if m.market_in_step:
        text += "同范围大盘同向，不能认定品牌独有。"
    if m.sensitive_skus:
        text += "移除主力款会影响判断。"
    if m.action_skus:
        text += f"此市场另有{len(m.action_skus)}款品牌动作线索，未按渠道归因。"
    return text


def _examples(ch):
    candidates = [m for m in ch.markets if m.fixed.delta_pp is not None]
    key = lambda m: (not m.sample_conflict, not bool(m.sensitive_skus), not bool(m.action_skus),
                     -abs(m.fixed.delta_pp), m.fixed.market)
    moves = [m for m in candidates if m.fixed.shift in ("toward", "away")]
    missed = [m for m in candidates if m.fixed.shift == "no_sustained_shift"]
    if not candidates or len(ch.markets) < 2:
        return "缺可比的跨市场轨迹。"
    examples = sorted(moves, key=key)[:2]
    if missed:
        examples.append(min(missed, key=lambda m: (-abs(m.fixed.delta_pp), m.fixed.market)))
    return "".join(_market(m) for m in examples)


def _channel(ch, cohort):
    windows = ch.windows
    text = (f"每周量额均齐{len(cohort.cohort_skus)}款，另{cohort.cohort_exclusions}款缺报。"
            f"量额同报的全样本均价{_numbers(w.observed_price for w in windows)}元，"
            f"固定款均价{_numbers(w.fixed_price for w in windows)}元。")
    if ch.opposite_samples:
        text += "全样本与固定款方向相反，先查样本变化。"
    for common, adjacent in zip(ch.common, ch.adjacent, strict=True):
        text += _price(common)
        if common.skus != adjacent.skus:
            text += f"仅按相邻两窗可比时有{len(adjacent.skus)}款，样本有变。"
    if ch.price_sensitive_skus:
        text += "去主力款后量价分解方向或可比资格变化。"
    return text + _examples(ch)


def _actions(checks):
    a = checks.actions
    if not a.events:
        return "当前窗口未见可核的竞品登记、同条件报价或同源文案变化。不能据此认定没有动作。"
    parts = []
    for k, label in (("registration", "登记上线周"), ("quote", "同链接同条件相邻日报价变化"),
                     ("wording", "同源文案变化")):
        if a.counts[k]:
            parts.append(f"{label}{a.counts[k]}条，涉及{len(a.by_kind[k])}款")
        else:
            parts.append("未见可核的" + label)
    return ("。".join(parts) + f"。多类重叠{len(a.multiple)}款，合计去重{len(a.any_skus)}款。"
            f"{sum(e.crosses_start for e in a.events)}条的前值早于所在窗口。")


def _follow(data, checks, models):
    up, removed = [], []
    for ch in checks.channels:
        if not ch.adjacent:
            up.append(f"{ch.channel}仅一窗，不能比较。")
        for step in ch.adjacent:
            names = "、".join(models[s] for s in step.rising[:3])
            result = f"有{len(step.rising)}款上升" + (f"，例如{names}" if names else "")
            if not step.skus:
                result = "无可比成交"
            up.append(f"{ch.channel}第{step.start + 1}到第{step.start + 2}窗，{result}。")
        if not ch.without_leader or not ch.common:
            removed.append(f"{ch.channel}缺少可比较的主力款或期间。")
            continue
        sensitive = set(ch.price_sensitive_skus).union(*(m.sensitive_skus for m in ch.markets))
        leader = next((x for x in ch.without_leader if x.sku in sensitive), ch.without_leader[0])
        change = ("方向、门槛或可比资格改变" if sensitive else "可核的方向与门槛保持")
        removed.append(f"{ch.channel}按各窗累计销额逐一移除{len(ch.without_leader)}款首位机型，"
                       f"{len(sensitive)}款影响判断。移除{models[leader.sku]}后，{change}。" + _price(leader.steps[-1]))
    registrations = checks.actions.by_kind["registration"]
    names = "、".join(models[s] for s in registrations[:3])
    launch = f"有{len(registrations)}款登记上线周落入观察期，例如{names}。" if names else "未见可核的窗内上线登记。"
    return "".join(up), launch + "要确认新品仍需核实首次可售、首销和实际配置变化。", "".join(removed)


def describe_strategy(data, query):
    w = Writer()
    c = data.strategy_checks
    models = {m.market.sku: m.market.model for m in data.profile.members}
    refs = []
    for i, (ch, movement) in enumerate(zip(c.channels, data.channels, strict=True)):
        ref = w.add(ch.channel + " · 产品与量价", _channel(ch, movement), f"/strategy_checks/channels/{i}",
                    "同版品牌逐款机型周及大盘同款销额", "conditional")
        refs.append(ref)
    action = w.add("品牌动作", _actions(c), "/strategy_checks/actions", "竞品角色动作去重和期间归属", "coverage")
    raw = w.cite(_actions(c), "/observed_actions", "登记原栏、同条件链接、同源修订")
    w.findings[-1] = w.findings[-1].model_copy(update={"evidence_refs": (action, raw)})
    for i, ch in enumerate(c.channels):
        windows = "、".join(f"{x.observed.revenue_cells}/{x.observed.expected_cells}" for x in ch.windows)
        w.add(ch.channel + " · 覆盖", f"各窗实报销额机型周依次为{windows}。均价只取量额均已报的记录。"
              f"同范围大盘固定{ch.category_fixed_count}款，含目标品牌。", f"/strategy_checks/channels/{i}/windows",
              "实报与应报机型周", "coverage")
    up, launch, removed = _follow(data, c, models)
    questions = (answer("涨的是哪几款？", up, *refs), answer("是不是新品？", launch, action, raw),
                 answer("剔除主销款呢？", removed, *refs))
    w.gaps.extend(LIMITS)
    context = "观察窗 " + " / ".join("、".join(p) for p in data.periods)
    return w.finish(data, data.brand + "竞争动作与策略研判", context,
                    "建议先核对缺报和主力款，再查同期活动权益、实际可售与配置记录。", questions, query)
