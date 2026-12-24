"""CR-06. Compare only issued product evidence and aligned transaction windows."""
import re
from dataclasses import dataclass
from decimal import Decimal

from .catalog import normalized
from .competitive_comparison import CompetitiveReport
from .conditions import Dimension, check_condition
from .knowledge import Knowledge
from .manager_brief import name, num, period, units
from .market_size import share
from .operating_language import amount, pct, relative
from .research import Draft, follow, part

_PRODUCTS = ("/comparison", "/own/demand", "/competitor/demand")
_SIZE = re.compile(
    r"(?P<object>机身|整机|柜位|柜体|橱柜|预留|开口|空间)?(?:的)?(?P<axis>宽|厚|深)(?:度)?"
    r"(?P<limit>不超过|最多|不能超过|只有|上限为?|最大为?|限制在|不得超过|≤|仅|为)?"
    r"(?P<n>[0-9]{1,5}(?:\.[0-9]{1,3})?)(?P<unit>厘米|毫米|cm|mm)(?P<after>以内|以下)?")
_INSTALL = (r"宽度|机身宽|整机宽|哪款宽|宽(?=\s*(?:\d|不超过|最多|上限|多少|[?？]|$))"
            r"|厚度|深度|机身厚|机身深|嵌|柜|装下|安装|贴墙|散热|占地|开门")
_SALES = r"卖[得的了出]|销量|销售|销额|量价|成交|降幅|增长|经营|份额|走势|趋势|环比|业绩"
_PRICE = r"均价|价差|价格|差价|更贵|便宜|贵多少|贵在哪|为什么贵|降价|涨价"
_BUDGET = r"到手|预算|买到|可购|链接"
_CHOICE = r"怎么选|如何选|选哪|取舍|更适合|区别|差异|优劣|优缺点|产品力|配置|卖点|功能|谁更好"
# Keywords select the topic, never create a new correspondence between two graph questions.
_TOPICS = (_INSTALL, r"净化|杀菌|除菌|净味|除味", r"串味|双系统|独立制冷", r"速冻|冷冻|冻力",
           r"收纳|分区|抽屉|变温", r"保湿|保鲜|锁鲜", r"能效|耗电|节能|省电|能耗", r"容量|容积",
           r"外观|面板|颜值|颜色", r"静音|噪[声音]", r"制冰", r"售后|保修", r"智能|远程")


def _cm(value):
    return format(value.normalize(), "f") + " cm"


def _size_limit(prompt, axis):
    found = []
    for match in _SIZE.finditer(prompt.replace(" ", "")):
        if (match["axis"] == "宽") != (axis == "宽"):
            continue
        opening = match["object"] in ("柜位", "柜体", "橱柜", "预留", "开口", "空间")
        if opening or match["limit"] or match["after"]:
            value = Decimal(match["n"]) / (10 if match["unit"] in ("mm", "毫米") else 1)
            if value > 0:
                found.append((value, opening))
    return found[0] if len(set(found)) == 1 else (None, False)


def _measure(side, axis, maximum):
    # Reuse 8X05. Without a user limit use a probe and only read the verified observation,
    # never infer eligibility from the probe's pass/fail result.
    knowledge = Knowledge(identity=side.identity, questions=tuple(p.question for p in side.questions))
    check = check_condition(knowledge, Dimension(metric="body_width" if axis == "宽" else "body_depth",
                                                  maximum=maximum or 1, unit="cm"))
    if check.excess is None:
        return None
    return check.condition.maximum + check.excess


def _dimension(pair, labels, prompt, axis):
    maximum, opening = _size_limit(prompt, axis)
    a, b = (_measure(side, axis, maximum) for side in (pair.left, pair.right))
    if a is None and b is None and not maximum and not re.search(_INSTALL, prompt):
        return ""
    label = "机身" + axis
    if maximum is not None:
        def fit(brand, size):
            if size is None:
                return brand + "标称尺寸待核"
            gap = maximum - size
            verdict = ("超出" + _cm(-gap) if gap < 0 else
                       "刚好达到上限" if gap == 0 else "余" + _cm(gap))
            return brand + _cm(size) + "，" + verdict

        title = "柜位" + axis if opening else label + "上限"
        return f"{title}{_cm(maximum)}。{fit(labels[0], a)}，{fit(labels[1], b)}。"
    if None in (a, b):
        known = [brand + "标称" + label + _cm(v) for brand, v in zip(labels, (a, b), strict=True) if v is not None]
        return "".join(known) + ("，" if known else "") + f"{label}资料不足，无法按同一方向比较尺寸。"
    if a == b:
        return f"两款标称{label}均为{_cm(a)}。"
    difference = "窄" if axis == "宽" else "浅"
    return (f"{label}度受限时先看{labels[0 if a < b else 1]}，{difference}{_cm(abs(a-b))}。"
            f"{labels[0]}{_cm(a)}，{labels[1]}{_cm(b)}。")


@dataclass(frozen=True)
class _Topic:
    label: str
    description: str
    standards: str
    role: int
    aligned: bool
    requested: bool


def aligned_responses(need, axes):
    return [r for c in need.criteria for r in c.responses if r.point and r.quotes
            and (not axes or set(axes).intersection(r.common_codes))]


def aligned_claim(brand, need, axes):
    responses = aligned_responses(need, axes)
    if not responses:
        return brand + "未见直接回应"
    text = brand + "主打" + "、".join(dict.fromkeys(r.point.name for r in responses))
    # Preserve the manufacturer's qualifier. A gap value is never an installation guarantee.
    if re.search(_INSTALL, need.factor):
        limits = dict.fromkeys(m[0] for r in responses for q in r.quotes
                               if (m := re.search(r"缝隙低至\s*\d+(?:\.\d+)?\s*(?:mm|毫米)", q.excerpt)))
        if limits:
            text += "（标称" + "、".join(limits) + "）"
    if any(r.prerequisites for r in responses):
        text += "（另有前置条件待核）"
    return text


def _topics(full, labels, requested):
    tables = [{n.number: n for n in side.demand.needs} for side in (full.own, full.competitor)]
    for row in full.comparison.rows:
        left, right = tables[0].get(row.left), tables[1].get(row.right)
        aligned = row.basis == "shared_axis" and bool(left and right)
        needs = [n for n in (left, right) if n]
        if not needs:
            continue
        factors = "、".join(dict.fromkeys(n.factor for n in needs))
        claims = [aligned_claim(brand, need, row.axes if aligned else ())
                  for brand, need in zip(labels, (left, right), strict=True) if need]
        standards = []
        for brand, need in zip(labels, (left, right), strict=True):
            if aligned:
                criteria = dict.fromkeys(c.standard for c in need.criteria
                                         if any(set(row.axes).intersection(r.common_codes) for r in c.responses))
                if criteria:
                    standards.append(brand + "关注" + "、".join(criteria))
        title = any(re.search(p, factors) for p in requested)
        role = min({"核心选购因素": 0, "重点比较因素": 1}.get(n.role, 2) for n in needs)
        description = "，".join(claims) + "。"
        if not aligned:
            description += "另一款未能对应到相同选购标准，不能据此认定它缺少功能。"
        elif re.search(_INSTALL, factors):
            description += "单看机身尺寸不能保证装得下。"
        else:
            description += "厂家主张缺少同条件实测，不能据此判断效果高下。"
        detail = "，".join(standards) + "。" if len(standards) == 2 else ""
        yield _Topic(factors, description, detail, role, aligned, title)


def _product(full, prompt, labels, requested):
    # Explicit topics outrank graph roles. Within a topic prefer uniquely aligned rows.
    topics = sorted(_topics(full, labels, requested), key=lambda t: (not t.requested, not t.aligned, t.role))
    sections, more, questions = [], [], []
    size = []
    if _INSTALL in requested or (not requested and not re.search(_BUDGET, prompt)):
        depth = re.search("深度|厚度|柜深|机身深|机身厚", prompt)
        if not depth or "宽" in prompt:
            size.append(_dimension(full.comparison, labels, prompt, "宽"))
        if depth:
            size.append(_dimension(full.comparison, labels, prompt, "深"))
    if re.search(_BUDGET, prompt):
        sections.append(part("到手预算", "本次缺双方同日同平台、指定链接及权益条件下的可购报价。"
                              "历史成交均价不能保证今天能买到。", "/channels"))
    if any(size):
        sections.append(part("尺寸初筛", "".join(size) + "安装前还要核对预留、散热和开门条件。", "/comparison"))
    if any(not any(re.search(p, t.label) for t in topics) for p in requested if p != _INSTALL):
        sections.append(part("指定条件", "未见可核对的同题回应，不能据此判断产品缺少这项功能。", *_PRODUCTS))
    for index, t in enumerate(topics):
        if t.requested or (not requested and not re.search(_BUDGET, prompt) and t.aligned and index < 2):
            sections.append(part(t.label, t.description, *_PRODUCTS))
            if t.standards and len(t.standards) < 1050 and len(t.label) < 440:
                if re.search(_INSTALL, t.label):
                    q = "除了机身尺寸，两款的安装还要看什么？"
                    detail = "现场要按两份安装图分别核对留缝、散热位置和开门余量。"
                else:
                    q = f"比较「{t.label}」要核对哪些指标？"
                    detail = "需把测试条件、单位和测量方法对齐，再比指标。"
                if all(a.question != q for a in questions):
                    questions.append(follow(q, t.standards + detail, *_PRODUCTS))
        else:
            more.append(t)
    if not sections:
        sections.append(part("选择依据", "未见可以唯一配对的共同选购标准，暂不判断哪款更合适。", *_PRODUCTS))
    return sections, more, questions


def _standing(window, labels):
    gap = window.units_difference
    if gap is None:
        missing = [label for label, t in zip(labels, (window.own, window.competitor), strict=True)
                   if t.current.units is None]
        return "、".join(missing) + "缺完整销量对照，无法比较销量。"
    if not gap:
        return "两款销量持平。"
    first, second = ((window.own, window.competitor) if gap > 0 else (window.competitor, window.own))
    text = labels[0 if gap > 0 else 1] + "卖得更多"
    if None not in (first.units_growth_pct, second.units_growth_pct):
        if first.units_growth_pct < second.units_growth_pct:
            text += "，但降幅更大" if second.units_growth_pct < 0 else "，但销量增速更低"
    return text + "。"


def _sales(window, labels, *, include_price=True):
    text = _standing(window, labels)
    if window.revenue_difference is not None and window.units_difference is not None:
        if window.revenue_difference * window.units_difference < 0:
            text += f"销售额却是{labels[0 if window.revenue_difference > 0 else 1]}更高。"
    for label, t in zip(labels, (window.own, window.competitor), strict=True):
        cur = t.current
        if cur.units is None and cur.revenue is None:
            continue
        growth = ("环比" + pct(t.units_growth_pct) if t.units_growth_pct is not None else
                  "基期销量为零，未算增幅" if t.previous.units == 0 else "缺周，未算增幅")
        text += f"{label}销量{units(cur.units)}（{growth}），销售额{amount(cur.revenue)}。"
    if include_price and window.price_difference_cny is not None:
        text += f"成交均价{labels[0]}比{labels[1]}{relative(window.price_difference_cny)}。"
    return text


def _prices(window, labels):
    now = window.price_difference_cny
    if now is None:
        return "缺可比成交均价，不能判断价差。"
    a, b = window.own, window.competitor
    if None in (a.previous.average_cny, b.previous.average_cny):
        return (f"{labels[0]}均价{num(a.current.average_cny, '元')}，{labels[1]}均价{num(b.current.average_cny, '元')}。"
                f"本期{labels[0]}比{labels[1]}{relative(now)}，缺上期可比均价。")
    before = a.previous.average_cny - b.previous.average_cny
    return (f"{labels[0]}比{labels[1]}，从{relative(before)}到{relative(now)}。"
            f"{labels[0]}成交均价{num(a.previous.average_cny)}→{num(a.current.average_cny)}元，"
            f"{labels[1]}{num(b.previous.average_cny)}→{num(b.current.average_cny)}元。"
            "成交变化不能证实主动调价或顾客愿意为某项功能多付钱。")


def _shares(row, labels):
    current = row.recent_shares
    if not current:
        return "缺同一市场的可比份额分母。"
    values = current.size.current
    parts = []
    for metric, field, coverage in (("销量", "units", values.units_cells), ("销售额", "revenue", values.revenue_cells)):
        a, b = (getattr(current, f"{side}_{field}_share_pct") for side in ("own", "competitor"))
        if None not in (a, b):
            parts.append(f"{metric}份额为{labels[0]}{pct(a)}、{labels[1]}{pct(b)}"
                         f"（有报{coverage}/{values.expected_cells}条周记录）")
    if not parts:
        return "缺少完整的双品当期记录或有效分母，无法比较份额。"
    text = f"{current.market}当期观察范围共{current.members}款，" + "，".join(parts) + "。"
    g = current.size.growth
    trends = row.recent.own, row.recent.competitor
    if g.matched_skus < 2 or any(p.units is None or p.revenue is None
                                 for t in trends for p in (t.previous, t.current)):
        return text + "缺完整固定样本对照，不据此计算份额变化。"
    changes = []
    for metric, field in (("销量", "units"), ("销售额", "revenue")):
        old, new = getattr(g, "previous_" + field), getattr(g, "current_" + field)
        if old and new:
            lines = [f"{label}{pct(share(getattr(t.previous, field), old))}→{pct(share(getattr(t.current, field), new))}"
                     for label, t in zip(labels, trends, strict=True)]
            changes.append(metric + "份额" + "、".join(lines))
    if changes:
        text += f"跨期另取两期量额完整的固定{g.matched_skus}款，" + "，".join(changes) + "。"
    return text


def _aligned(window):
    return all((a.first_week, a.last_week, a.expected_weeks) == (b.first_week, b.last_week, b.expected_weeks)
               for a, b in ((window.own.previous, window.competitor.previous),
                            (window.own.current, window.competitor.current)))


def _trade(full, prompt, labels):
    sections, answers = [], []
    price = bool(re.search(_PRICE, prompt))
    shares = "份额" in prompt
    long = bool(re.search("十三周|13周|长期|季度", prompt))
    sales = bool(re.search(_SALES, re.sub("成交均价|成交价|销量份额|销售额份额|份额", "", prompt))) or not (price or shares)
    explicit = list(dict.fromkeys(re.findall("专业电商|平台电商", prompt)))
    requested = explicit or [c for c in full.channels if c in prompt]
    channels = requested or list(full.channels)
    if not channels:
        sections.append(part("成交范围", "本次没有所需渠道的可比成交记录。", "/channels"))
        return sections, answers
    for channel in channels:
        if channel not in full.channels:
            sections.append(part(channel, "本次没有该渠道的可比成交记录。", "/channels"))
            continue
        row = full.channels[channel]
        path = "/channels/" + channel.replace("~", "~0").replace("/", "~1")
        window = row.long_term if long else row.recent
        if not _aligned(window):
            sections.append(part(channel, "两款统计窗口不一致，暂不比较此渠道。", path))
            continue
        label = "近十三周" if long else "近四周"
        heading = f"{channel} · {label}（{period(window.own)}）"
        lines = []
        if sales:
            lines.append(_sales(window, labels, include_price=not price))
        if price:
            lines.append(_prices(window, labels))
        if shares:
            lines.append("本次只提供近四周观察份额，不能代替十三周份额。" if long else _shares(row, labels))
        sections.append(part(heading, "".join(lines), path, importance="核查"))
        if window.price_difference_cny is not None and not price:
            answers.append(follow(f"{channel}两款成交均价各变了多少？", heading + "。" + _prices(window, labels), path))
        if not shares and not long and row.recent_shares and window.units_difference is not None:
            answers.append(follow(f"{channel}两款的份额变化如何？", heading + "。" + _shares(row, labels), path))
        if not sales and window.units_difference is not None:
            answers.append(follow(f"{channel}谁卖得更多？", heading + "。" + _sales(window, labels), path))
    return sections, answers


def requested_topics(prompt):
    return [p for p in _TOPICS if re.search(p, normalized(prompt))]


def build(full: CompetitiveReport, prompt: str) -> Draft:
    left, right = full.comparison.left.identity, full.comparison.right.identity
    labels = (left.brand, right.brand) if left.brand and right.brand and left.brand != right.brand else (
        name(left), name(right))
    prompt = normalized(prompt)
    requested = requested_topics(prompt)
    business = bool(re.search(_SALES + "|" + _PRICE, prompt))
    choice = bool(requested or re.search(_CHOICE + "|" + _BUDGET, re.sub("价格差异|销量差异|销售额差异", "", prompt)))
    if not choice and not business:
        choice = business = True
    products, more, questions = _product(full, prompt, labels, requested) if choice else ([], [], [])
    trade, answers = _trade(full, prompt, labels)
    answers = answers[:1] + questions + answers[1:] if business else questions + answers
    # The chosen difference and transaction verdict must both survive on the first screen.
    sections = products[:1] + (trade if business else []) + products[1:]
    focus = "comparison" if choice and business else "selection" if choice else "transactions"
    checks = []
    if choice:
        if re.search(_BUDGET, prompt):
            checks.append("建议先核实同日、同平台双方链接的可购价格和优惠条件。")
        if _INSTALL in requested or (not requested and any(re.search(_INSTALL, s.label) for s in products)):
            checks.append("建议按安装图逐项核对预留尺寸、散热和开门空间。")
        elif not checks:
            checks.append("建议核对同一选购条件下双方的厂家依据和实测口径。")
    if business:
        checks.append("建议按同一渠道和可比周核对销量、成交价和渠道权益。")
    options = []
    if not choice:
        more = sorted(_topics(full, labels, ()), key=lambda t: (not t.aligned, t.role))
    for topic in more:
        if len(answers) < 3 and len(topic.description) <= 1200 and len(topic.label) <= 440:
            question = (f"两款在「{topic.label}」上怎么取舍？" if topic.aligned else
                        f"「{topic.label}」为什么还无法直接对比？")
            answers.append(follow(question, topic.description, *_PRODUCTS))
        elif len(options) < 3:
            options.append(part(topic.label, topic.description, *_PRODUCTS))
    return Draft(headline=f"{name(left)} 与 {name(right)}", subjects=(left.model, right.model), focus=focus,
                 sections=tuple(sections), options=tuple(options), checks=tuple(checks), answers=tuple(answers[:3]))
