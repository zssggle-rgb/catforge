"""Independent acceptance. Rebuild cited metrics from the graph and weekly file only."""

from collections import defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import re

from check_value_comparison import compatible_units, quote_axes


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value):
    return None if value is None else Decimal(str(value))


def ratio(a, b, factor=100):
    return factor * a / b if b else None


def _changes(weeks, fn):
    """Full periods and every one-week omission, including cross-period pairs."""
    def samples(period):
        return [fn(period)] + [fn([x for x in period if x != w]) for w in period]
    a, b = samples(weeks[:4]), samples(weeks[4:])
    if None in a + b:
        return None
    return [min(b) - max(a), max(b) - min(a)]


def close(text, expected):
    if expected is None:
        require(text == "未知", "缺失被改写为确定数值")
    else:
        require(text != "未知" and abs(number(text) - number(expected)) <= Decimal("0.0051"), "引用数字与原始周表不一致")


def verify_path(text, label, expected):
    match = re.search(re.escape(label) + r"([\d.未知→、\-]+)", text)
    require(match, "未找到引用路径 " + label)
    actual = re.split("[→、]", match[1])
    require(len(actual) == len(expected), "比较窗口缺失")
    for part, value in zip(actual, expected):
        close(part, value)


def trend(a, b):
    if a is None or b is None:
        return "未知"
    return "持平" if a == b else "下降" if b < a else "上升"


def check_stages(calls, *, sequential=False):
    phases = [call["phase"] for call in calls]
    for expected in ("diagnose", "challenge", "decide"):
        require(1 <= phases.count(expected) <= 2, "审查阶段不完整")
    require(set(phases) == {"diagnose", "challenge", "decide"} and
            all(p == "decide" for p in phases[phases.index("decide"):]), "裁决早于反查")
    if sequential:
        require(phases == sorted(phases, key=("diagnose", "challenge", "decide").index), "反方未等初判")


ACTION_METHODS = {"action-review-v3", "action-review-v4"}


def check_business_language(decision):
    """Check the interpretation separately from the verbatim evidence."""
    for stage in ("diagnosis", "challenge", "final"):
        for field in ("reason", "issue", "premise", "response", "whyFirst", "ifYes", "ifNo"):
            sentence = decision[stage].get(field, "")
            for clause in re.split(r"[，。；！？]", sentence):
                assertion = re.search(r"独有|独占|专属优势|不具备|不支持|缺少该|没有这项|(?<!不)足以支撑|(?:已经|导致|造成)转单|必然", clause)
                if assertion:
                    require(re.search(r"(?:不能|无法|不可|不应|不足以|不等于|不代表|不写成|未能|并非|撤回|缺乏证据)[^但却而]*$",
                                      clause[:assertion.start()]), "产品排他性、因果或支付意愿未获证实")
            if stage == "final" and field in {"ifYes", "ifNo", "whyFirst", "issue", "reason"}:
                require(not re.search(r"(?:若|如果|确认|核查|复核|验证|核实|检查).{0,22}(?:剔除.{0,6}周|去周|逐周复算|剔除对照后)",
                                      sentence), "已知的历史反查仍作为待办")


def check_disposition(decision, report):
    """The objection must survive a change of action or of comparison partner."""
    current = decision["method"] in ACTION_METHODS
    require(current or decision["method"] in {"premise-review-v1","premise-review-v2"}, "未知经营审查版本")
    first, objection, final = (decision[k] for k in ("diagnosis", "challenge", "final"))
    expected_fields = {"ref", "reason", "outcome"}
    if decision["method"] == "action-review-v4":
        expected_fields.add("test")
        check_business_language(decision)
    require(first.get("premise") and (current or first.get("alternative")) and
            set(objection) == expected_fields, "缺少前提或反方越权")
    outcomes = {"keep": "维持", "limit": "收窄", "change": "改判", "pending": "待核"}
    require(objection["outcome"] in outcomes and final.get("ref") == objection["ref"] and
            final["outcome"] in outcomes and decision["disposition"] == outcomes[final["outcome"]],
            "未处理原异议")
    changed = any(first[k] != final[k] for k in ("priority", "pick" if current else "action"))
    require(not (final["outcome"] == "change" and not changed or final["outcome"] == "keep" and changed),
            "处置与决定矛盾")
    if final["outcome"] == "pending":
        require(final["priority"] == "verify" and final["action"] not in {"message", "price"}, "待核仍试验")
    limits = {row["id"]: row for row in decision["limits"]}
    require(len(limits) == len(decision["limits"]) and objection["ref"] in limits and
            all(row["text"] and row["text"] in report for row in limits.values()), "遗漏反查依据")
    require(all(x and x in report for x in (objection["reason"], final["response"], decision["disposition"])),
            "未展示异议或回应")
    require(all(item["id"] in limits and
                all(item[k] == limits[item["id"]][k] for k in ("sku", "channel"))
                for item in decision["market"]), "缺少渠道反查")
    for item in decision["cited"]:
        if item["id"] in limits:
            require(all(item[k] == limits[item["id"]][k] for k in ("sku", "channel")), "混用反查对象")


class Auditor:
    def __init__(self, weekly, markets, basis, peers, *, edition, version, drivers=None):
        self.drivers = drivers or {}
        self.weeks = weekly["edition"]["weeks"][-8:]
        self.members = markets["members"]
        self.profiles = basis["profiles"]
        self.peers = peers["tracking"]["main"]
        self.own = {item["model_code"] for item in weekly["roster"] if item["own"]}
        self.edition, self.version = edition, version
        self.rows = defaultdict(dict)
        self.channels = set()
        for node in weekly["nodes"]:
            row = node["data"]
            self.channels.add(row["channel"])
            w = row["period_label"]
            if w not in self.weeks or None in (row["quantity_units"], row["amount_cny"]):
                continue
            group = self.rows[row["model_code"], row["channel"]]
            require(w not in group, "周表重复")
            group[w] = (number(row["quantity_units"]), number(row["amount_cny"]))

    def _check_fact(self, sku, fact, report=""):
        ch, other, kind, text = (fact[k] for k in ("channel", "sku", "kind", "text"))
        require(text.startswith(ch), "渠道与引用不符")
        segment = self.members[sku]["segment"]
        members = {x for x, v in self.members.items() if v["segment"] == segment}
        fixed = {x for x in members if len(self.rows[x, ch]) == 8}
        before, now = self.weeks[:4], self.weeks[4:]
        periods = (before, now)

        def total(s, weeks, k=0):
            return sum(self.rows[s, ch][w][k] for w in weeks)

        def volume(weeks, k=0):
            return sum(total(x, weeks, k) for x in fixed)

        def share(weeks, k=0):
            return ratio(total(sku, weeks, k), volume(weeks, k))

        def price(s, weeks):
            return ratio(total(s, weeks, 1), total(s, weeks), 1)

        if kind == "gap":
            require(sku == other and (sku not in fixed or len(fixed) < 2), "无故降级")
            require(f"固定{len(fixed)}/{len(members)}款" in text, "缺报分母不符")
            return
        if kind in {"market", "sensitivity"}:
            require(sku == other and sku in fixed, "引用错款")
            if kind == "market":
                require(f"固定{len(fixed)}/{len(members)}款" in text, "分母不符")
                verify_path(text, "全组", [volume(w) for w in periods])
                verify_path(text, "本款", [total(sku, w) for w in periods])
                for i, label in enumerate(["量份额", "额份额"]):
                    verify_path(text, label, [share(w, i) for w in periods])
                gap = None if not volume(before) else total(sku, now) - volume(now) * share(before) / 100
                verify_path(text, "相对差", [gap])
                verify_path(text, "本期、末周", [price(sku, w) for w in (*periods, now[-1:])])
                require("本款销量" + trend(total(sku, before), total(sku, now)) +
                        "，量份额" + trend(share(before), share(now)) in text, "销量与份额方向错误")
                for k, label in enumerate(["销量拆分", "销额拆分"]):
                    if ch + label + "　" not in report:
                        continue
                    line = report.split(ch + label + "　", 1)[1].splitlines()[0]
                    if volume(before, k) and volume(now, k):
                        delta = total(sku, now, k) - total(sku, before, k)
                        market = (volume(now, k) - volume(before, k)) * share(before, k) / 100
                        verify_path(line, "实际变化", [delta])
                        verify_path(line, "市场项", [market])
                        verify_path(line, "相对项", [delta - market])
            else:
                verify_path(text, "本款", [ratio(total(sku, now[-1:]), total(sku, now))])
                verify_path(text, "全组", [ratio(volume(now[-1:]), volume(now))])
                drop = [share([w for w in now if w != skip]) for skip in now]
                verify_path(text, "分别变化", [v - share(before) if v is not None and volume(before) else None for v in drop])
            return
        require(other != sku, "不能与自身比较")
        if kind == "sibling" or (kind == "incomplete" and other in self.own):
            require(other in members & self.own and self.profiles[other]["identity"]["brand"] ==
                    self.profiles[sku]["identity"]["brand"] and text.startswith(ch + "同门 "), "同门不属于同市场同品牌")
        else:
            ranks = {p["sku"]: p.get("rank", i) for i, p in enumerate(self.peers[sku], 1)}
            require(kind in {"peer", "incomplete"} and other not in self.own and other in ranks
                    and text.startswith(f"{ch}主榜第{ranks[other]}位 "), "外部关系或名次不在原榜")
        require(self.profiles[other]["identity"]["model"] in text, "引用型号不符")
        if kind == "incomplete":
            count = len(set(now) & self.rows[other, ch].keys())
            require(any(len(self.rows[s, ch]) < 8 for s in (sku, other)) and f"有报{count}周" in text, "错误标注缺报")
            return
        require(all(len(self.rows[s, ch]) == 8 for s in (sku, other)), "用缺报计算")
        verify_path(text, "，对方", [total(other, w) for w in periods])
        require("台（销量" + trend(total(other, before), total(other, now)) + "）" in text, "对方销量方向错误")
        joint = [total(sku, w) + total(other, w) for w in periods]
        verify_path(text, "占双方销量", [ratio(total(sku, w), n) for w, n in zip(periods, joint)])
        if {sku, other} <= fixed:
            verify_path(text, "合计占固定组", [ratio(n, volume(w)) for w, n in zip(periods, joint)])
        else:
            require("合计占固定组" not in text, "跨市场拼接分母")
        gaps = []
        for w in (*periods, now[-2:-1], now[-1:]):
            a, b = price(sku, w), price(other, w)
            gaps.append(None if a is None or b is None else a - b)
        verify_path(text, "前期、本期", gaps[:2])
        verify_path(text, "末两周依次", gaps[2:])
        ordered = ["未知" if x is None else "同价" if abs(x) < Decimal(".005")
                   else "本款较高" if x > 0 else "本款较低" for x in gaps]
        require("依次为" + "、".join(ordered) in text, "相对成交价方向错误")

    def _option(self, sku, goal, option, fact, display, follow=None):
        """Independent calculation over every pair of windows, using unrounded graph rows."""
        ch, other, action = option["channel"], option["sku"], option["action"]
        require((ch, other, option["ref"]) == (fact["channel"], fact["sku"], fact["id"]), "核查对象错位")
        self._check_fact(sku, fact)
        same = {s for s, row in self.members.items() if row["segment"] == self.members[sku]["segment"]}
        group = {s for s in same if len(self.rows[s, ch]) == len(self.weeks)}
        metric = int(goal == "销额")
        left, right = self.weeks[:4], self.weeks[4:]

        def total(items, period, k=metric):
            return sum(self.rows[s, ch][w][k] for s in items for w in period)

        def changes(fn):
            return _changes(self.weeks, fn)

        def verify_range(key, expected):
            actual = option[key]
            if expected is None:
                require(actual is None, "无分母却给出对照")
                return
            require(actual and len(actual) == 2, "缺变化范围")
            for value, number in zip(actual, expected):
                close(str(value), number)
            require("至".join(map(str, actual)) in display, "交付数值与核查不符")

        require(ch in display, "缺核查渠道")
        if sku not in group or len(group) < 2:
            require(action == "sample" and option["trend"] == "缺基线" and sku == other, "缺报扩大结论")
            return
        market = changes(lambda w: ratio(total([sku], w), total(group, w)))
        label = ("缺分母" if not market else "持续弱" if round(market[1], 2) < 0 else
                 "持续强" if round(market[0], 2) > 0 else
                 "持平" if all(round(x, 2) == 0 for x in market) else "方向不稳")
        require(option["trend"] == label and label in display, "市场趋势依据不符")
        if other == sku:
            require(fact["kind"] == "market", "核查分母不符")
            verify_range("shift", market)
            for name, items in (("ownLast", {sku}), ("restLast", group - {sku})):
                actual = option[name]
                close("未知" if actual is None else str(actual), ratio(total(items, right[-1:], 0), total(items, right, 0)))
            stops = [w for w in right if total([sku], [w], 0) == 0 and total(group, [w], 0) > 0]
            require(action == "observe" or (action == "sample" and label in {"方向不稳", "缺分母"}) or
                    (action == "supply" and stops and stops == option.get("breaks") and
                     all(total([sku], [w], 0) > 0 for w in left)), "没有独立核查依据")
            return
        require(self.profiles[other]["identity"]["model"] in display, "未交付选定对象")
        pair = {sku, other}
        if follow:
            joint = changes(lambda w: ratio(total(pair, w), total(group, w))) if other in group else None
            if joint is None:
                require(follow["joint"] is None, "错误合并份额")
            else:
                require(follow["joint"] and len(follow["joint"]) == 2, "双款复算缺失")
                for n, expected in zip(follow["joint"], joint):
                    close(str(n), expected)
                require("至".join(map(str, follow["joint"])) in follow["checked"], "双款复算未交付")
            if "without" in follow:
                without = changes(lambda w: ratio(total([sku], w), total(group - {other}, w))) if other in group else None
                if without is None:
                    require(follow["without"] is None, "不能剔除组外产品")
                else:
                    require(len(follow["without"] or []) == 2, "缺少剔除对照的两期复算")
                    for n, expected in zip(follow["without"], without):
                        close(str(n), expected)
                    require("至".join(map(str, follow["without"])) in follow["checked"], "剔除对照未交付")
        shift = changes(lambda w: ratio(total([sku], w), total(pair, w)))
        require(shift and round(shift[1], 2) < 0, "局部压力不稳")
        verify_range("shift", shift)
        delta = total([sku], right) - total(pair, right)*total([sku], left)/total(pair, left)
        close(str(option["delta"]), delta)
        require("结构差"+str(option["delta"]) in display, "结构差未交付")

        def price_gap(w):
            a, b = [ratio(total([s], w, 1), total([s], w, 0), 1) for s in (sku, other)]
            return None if None in (a, b) else a-b

        spread = changes(price_gap)
        verify_range("spread", spread)
        premium = bool(spread and round(spread[0], 2) > 0 and
                       all(round(price_gap([w for w in right if w != drop]), 2) > 0 for drop in [None]+right))
        opposed = total([sku], right) < total([sku], left) and total([other], right) > total([other], left)
        require(option["premium"] == premium and option["opposed"] == opposed, "价差或交易方向不符")
        require((action == "terms" and fact["kind"] == "sibling") or
                (fact["kind"] == "peer" and (action == "rival" or
                 (label == "持续弱" and opposed and other in group and
                  (action == "message" or (action == "price" and premium))))), "不支持所选对照或试验")

    def check_action(self, decision, report):
        final, opt = decision["final"], decision["selected"]
        sku, goal = decision["scope"]["sku"], decision["scope"]["goal"]
        metric = int(goal == "销额")
        segment = self.members[sku]["segment"]
        for ch in self.channels:
            fixed = [s for s, member in self.members.items() if member["segment"] == segment
                     and len(self.rows[s, ch]) == len(self.weeks)]
            if sku not in fixed:
                continue
            own = [self.rows[sku, ch][w][metric] for w in self.weeks[4:]]
            totals = [sum(self.rows[s, ch][w][metric] for s in fixed) for w in self.weeks[4:]]
            shares = [ratio(a, b) for a, b in zip(own, totals)]
            part = report.partition(ch+"本期本款")[2].partition("。")[0]
            verify_path("本款"+part, "本款", [sum(own)])
            verify_path(part, "固定组", [sum(totals)])
            verify_path(part, "各周份额", shares)
            if None in shares:
                require("部分周无分母" in part, "缺分母仍断言周趋势")
            else:
                shown = [round(v, 2) for v in shares]
                rising = all(x < y for x, y in zip(shown, shown[1:]))
                falling = all(x > y for x, y in zip(shown, shown[1:]))
                expected = "逐周上升" if rising else "逐周下降" if falling else "未呈单向连续变化"
                require(expected in part, "逐周趋势不符")
        facts = {f["id"]: f for f in decision["references"]}
        require(final["action"] == opt["action"] and final["support"] == opt["ref"] and
                facts[opt["ref"]] in decision["cited"], "首项核查与依据不符")
        labels = dict(observe="跟踪下一完整周", sample="确认可比范围", supply="核查成交中断期间的可售条件",
                      terms="核对同门选购分工", rival="核对外部竞争压力", message="评估单项卖点对照", price="评估小范围试价")
        for pick, option, display in ((final["pick"], opt, decision["focus"]),
                                      (final["instead"], decision.get("other"), decision["comparison"])):
            if not option:
                require(pick is None and display is None, "备选缺失")
                continue
            require(pick == option["action"]+"-"+option["ref"] and display in report and
                    labels[option["action"]] in display, "动作与核查编号或交付不符")
            follow = decision.get("follow") if option is opt else None
            if option is opt and option["action"] in {"terms", "rival"}:
                require(follow and follow["checked"] in report and follow["next"] in report and
                        "下一完整周" in follow["next"], "未分开本期复算与后续验证")
            self._option(sku, goal, option, facts[option["ref"]], display, follow)
        trial = opt["action"] in {"message", "price"}
        external = "仅准备受控试验" if trial else "维持价格和页面"
        priority = final["priority"]
        require(priority in {"test","verify","defend","recover"} and (priority == "test") == trial and
                (priority != "recover" or opt["trend"] == "持续弱") and
                (priority != "defend" or opt["trend"] in {"持续强","持平"}), "经营重点缺少支持")
        require(external == decision["external"] and external in report and
                external+"。"+decision["focus"].split("。")[0]+"。" in decision["action"], "实际动作与核查不一致")
        require(final["pick"] != final["instead"] and final["whyFirst"] and final["whyFirst"] in report and
                final["ifYes"] != final["ifNo"] and final["switchIf"] == final["ifYes"]+"。"+final["ifNo"],
                "未说明优先顺序和改判条件")
        if decision.get("method") == "action-review-v4":
            if opt["action"] in {"terms", "rival"}:
                require("without" in decision["follow"], "缺少剔除对照复算")
            review = decision.get("reasoning")
            if opt["sku"] != sku:
                require(review and review["question"] in report and review["text"] in report, "缺少业务问题与选择依据")
            else:
                require(not review and not final["basis"], "观察动作不应虚构产品对照")
        quotes = decision["quotes"]
        require([q["id"] for q in quotes] == final["quotes"] and
                (not quotes and opt["action"] != "message" or
                 [q["sku"] for q in quotes] == [sku, opt["sku"]] and opt["sku"] != sku), "证据不成对")
        axes = []
        for quote in quotes:
            profile = self.profiles[quote["sku"]]
            key, _, ref = quote["evidence_id"].rpartition("/")
            passage = profile["passages"].get(ref, {})
            source = profile["sources"].get(passage.get("slot"), {})
            require(quote["kind"] == "claim" and key and key == passage.get("evidence_id") == source.get("evidence_id")
                    and source.get("kind") == "selling_point" and quote["value"] == passage["text"]
                    and any(quote["value"] in (source.get(k) or "") for k in ("description","title"))
                    and "「"+quote["value"]+"」" in report, "双方原文不匹配")
            axes.append(quote_axes(profile, ref, self.drivers))
        require(not axes or axes[0] & axes[1], "双方不是共同价值方向")
        require(not quotes or compatible_units(quotes[0]["value"],quotes[1]["value"]), "测量标记不一致")

    def review_pressure(self, decision, stress):
        """Compare verified peers of the same role. Flag stronger pressure, never switch the target."""
        selected, scope = decision["selected"], decision["scope"]
        sku, channel, target = scope["sku"], selected["channel"], selected["sku"]
        if target == sku:
            return []
        row = next(r for r in stress["rows"] if r["channel"] == channel)
        roles = {p["sku"]: p["role"] for p in row["pairs"]}
        if target not in roles:
            return []
        metric = int(scope["goal"] == "销额")

        def total(item, window):
            return sum(self.rows[item, channel][w][metric] for w in window)

        flags = []
        for other, role in sorted(roles.items()):
            if other == target or role != roles[target]:
                continue

            def share(window, partner=other):
                own = total(sku, window)
                return ratio(own, own + total(partner, window))

            interval = _changes(self.weeks, share)
            if not interval or round(interval[1], 2) >= number(selected["shift"][0]):
                continue
            now = self.weeks[4:]
            actual = total(sku, now)
            delta = actual - (actual + total(other, now)) * share(self.weeks[:4]) / 100
            if round(delta, 2) < number(selected["delta"]):
                flags.append(dict(kind="stronger_pair", channel=channel, selected=target, other=other,
                                  shift=[float(round(v, 2)) for v in interval], delta=float(round(delta, 2))))
        return flags

    def review_priorities(self, decision):
        """Surface decision-changing omissions once per SKU. Do not infer causes or edit the answer."""
        sku = decision["scope"]["sku"]
        cited = {(f["kind"], f["channel"], f["sku"]) for f in decision["cited"]}
        same = {s for s, v in self.members.items() if v["segment"] == self.members[sku]["segment"]}
        before, current = self.weeks[:4], self.weeks[4:]
        flags = []
        for channel in sorted(self.channels):
            fixed = {s for s in same if len(self.rows[s, channel]) == len(self.weeks)}
            if sku not in fixed or len(fixed) < 2:
                continue

            def qty(item, weeks):
                return sum(self.rows[item, channel][w][0] for w in weeks)

            def price(item, weeks):
                revenue = sum(self.rows[item, channel][w][1] for w in weeks)
                return ratio(revenue, qty(item, weeks), 1)

            def group(weeks):
                return sum(qty(s, weeks) for s in sorted(fixed))

            # Use cross products so an exactly unchanged share cannot flip due to rounding.
            def direction(weeks):
                return qty(sku, weeks) * group(before) - qty(sku, before) * group(weeks)

            if group(before) and group(current) and ("sensitivity", channel, sku) not in cited:
                flips = [w for w in current if direction(current) * direction([x for x in current if x != w]) < 0]
                if flips:
                    flags.append(dict(kind="week_reversal", channel=channel, weeks=flips))
            # A reversal with one comparison partner need not hold for another.
            # Report the contrast, not a verdict on the model's wording.
            reversed_pairs, unchanged_pairs = [], []
            for kind, ch, other in sorted(cited):
                if ch != channel or kind not in {"sibling", "peer"}:
                    continue
                prices = [price(s, w) for w in (before, current) for s in (sku, other)]
                if None in prices:
                    continue
                product = (prices[0] - prices[1]) * (prices[2] - prices[3])
                if product < 0:
                    reversed_pairs.append(other)
                elif product > 0:
                    unchanged_pairs.append(other)
            if reversed_pairs and unchanged_pairs:
                flags.append(dict(kind="mixed_order", channel=channel, reversed=reversed_pairs,
                                  unchanged=unchanged_pairs))
            for other in sorted({s for kind, _, s in cited if kind == "sibling"} & fixed):
                if ("sibling", channel, other) in cited:
                    continue
                prices = [price(s, w) for w in (current, current[-1:]) for s in (sku, other)]
                if None in prices:
                    continue
                mean, last = prices[0] - prices[1], prices[2] - prices[3]
                if mean * last < 0:
                    flags.append(dict(kind="price_reversal", channel=channel, other=other,
                                      period_gap=str(round(mean, 2)), last_gap=str(round(last, 2))))
        return flags

    def check_stress(self, sku, goal, stress, *, limits=None):
        """Recompute the numeric counterchecks before interpreting any recommendation."""
        require(stress["sku"] == sku and sku in self.own, "反查主体不符")
        rows = stress["rows"]
        require(len(rows) == len(self.channels) and {r["channel"] for r in rows} == self.channels,
                "反查渠道不完整")
        before, now = self.weeks[:4], self.weeks[4:]
        periods = [before, now] + [[w for w in now if w != drop] for drop in now]
        field = int(goal == "销额")
        market = {s for s, m in self.members.items() if m["segment"] == self.members[sku]["segment"]}
        brand = self.profiles[sku]["identity"].get("brand")
        siblings = {s for s in (market & self.own) - {sku} if brand and
                    self.profiles[s]["identity"].get("brand") == brand}
        peers = {item["sku"] for item in self.peers[sku]} - self.own
        signs = set()
        pairs = 0

        def verify(values, expected):
            require(len(values) == len(expected), "反查窗口数量有误")
            for x, y in zip(values, expected):
                close("未知" if x is None else str(x), y)

        for row in rows:
            ch = row["channel"]
            fixed = {s for s in market if len(self.rows[s, ch]) == len(self.weeks)}
            missing = [w for w in self.weeks if w not in self.rows[sku, ch]]
            require(row["comparable"] == len(fixed) and row["missing"] == missing and
                    row["metric"] == ("额" if field else "量"), "反查基线错误")

            def total(items, window, index=field):
                return sum(self.rows[s, ch][w][index] for s in items for w in window)

            def shares(items):
                return [ratio(total([sku], w), total(items, w)) for w in periods]

            def without(items):
                rest = fixed - items - {sku}
                return shares(rest | {sku})[:2] if items and all(total(rest, w) for w in periods[:2]) else None

            if missing or len(fixed) < 2 or not all(total(fixed, w) for w in periods[:2]):
                require(row["status"] == "limited" and "relative" not in row and "pairs" not in row, "缺报推断")
                continue
            require(row["status"] == "comparable" and row["weeks"] == now, "时间错误")
            verify(row["weekly"], [total([sku], [w]) for w in now])
            verify(row["observed"], [total([sku], w) for w in periods[:2]])
            verify(row["shares"], shares(fixed)[:2])
            verify(row["relative"], [total([sku], w) - total(fixed, w) * shares(fixed)[0] / 100
                                     if total(fixed, w) else None for w in periods[1:]])
            first, *others = row["relative"]
            signs.add((first > 0) - (first < 0))
            require(row["turns"] == [w for w, n in zip(now, others) if n is not None and first*n < 0],
                    "去周转向错误")
            omit = siblings & fixed
            require(row["excluded"] == sorted(omit), "同门分母错误")
            verify(row["excluding"] or [], without(omit) or [])
            expected = {s for s in siblings | peers if len(self.rows[s, ch]) == len(self.weeks)}
            require(len(row["pairs"]) == len(expected) and {p["sku"] for p in row["pairs"]} == expected,
                    "反查对象不符")
            for pair in row["pairs"]:
                other = pair["sku"]
                require(pair["role"] == ("sibling" if other in siblings else "peer") and
                        self.profiles[other]["identity"]["model"] in pair["model"], "反查身份错误")
                verify(pair["other"], [total([other], w) for w in periods[:2]])
                verify(pair["share"], shares({sku, other}))
                verify(pair["without"] or [], (without({other}) or []) if other in omit else [])
                verify(pair["joint"] or [], [ratio(total([sku, other], w), total(fixed, w))
                                            for w in periods[:2]] if other in fixed else [])
                gaps = []
                for window in periods + [[w] for w in now]:
                    a, b = [ratio(total([s], window, 1), total([s], window, 0), 1) for s in (sku, other)]
                    gaps.append(a - b if a is not None and b is not None else None)
                require(len(pair["gaps"]) == len(periods), "缺少配对价差窗口")
                verify(pair["gaps"] + pair["byWeek"], gaps)
                prior, current, *omitted = pair["gaps"]

                def flipped(n):
                    return current is not None and n is not None and current*n < 0

                require(pair["reversed"] == flipped(prior) and pair["lastOpposes"] == flipped(pair["byWeek"][-1])
                        and pair["fragile"] == [w for w, n in zip(now, omitted) if flipped(n)], "价序反查有误")
                pairs += 1
            if limits is not None:
                self._check_limits(sku, row, [x for x in limits if x["channel"] == ch])
        require(stress["split"] == ({1, -1} <= signs), "渠道方向错误")
        return pairs

    def _check_limits(self, sku, row, limits):
        """Check what the manager actually sees against the recomputed paths."""
        items = {item["sku"]: item for item in limits}
        require(sku in items and len(items) == len(limits), "缺少或重复渠道反查")
        text = items.pop(sku)["text"]
        verify_path(text, row["metric"]+"份额", row["shares"])
        verify_path(text, "相对差", row["relative"][:1])
        for week in row["turns"]:
            verify_path(text, "去"+week+"后", [row["relative"][1+row["weeks"].index(week)]])
        if row["excluding"]:
            verify_path(text, "剔除其余可比同门后的本款占比", row["excluding"])
        pairs = {p["sku"]: p for p in row["pairs"]}
        for other, entry in items.items():
            if other not in pairs:
                require(entry["kind"] == "missing", "未授权或不可比对象")
                self._check_fact(sku, dict(entry, kind="incomplete"))
                continue
            p = pairs[other]
            text = entry["text"]
            require(text.startswith(row["channel"]+"对"+p["model"]+"，"), "配对证据串用")
            verify_path(text, "占双方销"+row["metric"]+"比重", p["share"][:2])
            if p["joint"]:
                verify_path(text, "在同一固定组中，本款占比", row["shares"])
                verify_path(text, "两款合计占比", p["joint"])
            if p["without"]:
                verify_path(text, "固定组仅剔除该款后本款占比", p["without"])
            verify_path(text, "本款减该款成交均价", p["gaps"][:2])
            split = text.split("本款减该款成交均价", 1)
            for week in set(row["turns"]) | {row["weeks"][-1]}:
                verify_path(split[0], "去"+week+"后", [p["share"][2+row["weeks"].index(week)]])
            for week in p["fragile"]:
                verify_path(split[1], "去"+week+"后", [p["gaps"][2+row["weeks"].index(week)]])
            if p["lastOpposes"]:
                verify_path(split[1], "末周", p["byWeek"][-1:])

    def _check_price(self, sku, prompt, report):
        discount = re.search(r"(?:降价|下调)\s*(\d+(?:\.\d+)?)\s*%", prompt)
        channels = [ch for ch in self.channels if ch in prompt]
        if not discount or len(channels) != 1:
            return False
        rows = self.rows[sku, channels[0]]
        require(all(w in rows for w in self.weeks[-4:]), "价格基线缺周")
        units, revenue = (sum(rows[w][i] for w in self.weeks[-4:]) for i in range(2))
        require(units > 0 and revenue > 0, "缺少成交基线")
        target = (revenue / units * (1 - number(discount[1]) / 100)).quantize(Decimal(".01"), ROUND_HALF_UP)
        require(target > 0, "情景价格无效")
        minimum = (revenue / target).to_integral_value(rounding=ROUND_CEILING)
        clean = report.replace(",", "")
        require(f"至 {target:.2f} 元" in clean and f"至少卖 {minimum} 台" in clean
                and f"多卖 {minimum - units:.0f} 台" in clean, "保销额试算不符")
        last = rows[self.weeks[-1]]
        if last[0]:
            verify_path(report, "同渠道末周成交均价", [last[1] / last[0]])
            require(("下调情景的价格仍不低于末周均价" in report) == (target * last[0] >= last[1]), "末周方向不符")
        else:
            require("末周缺可比成交" in report, "无成交被当作成交价")
        return True

    def check(self, prompts, answers):
        require(set(prompts) == set(answers) and answers, "原题未完整覆盖")
        decisions, checked, prices, market_rows, quotes = {}, 0, 0, 0, 0
        review = {}
        for key, prompt in prompts.items():
            a = answers[key]
            d = a.get("decision") or {}
            require(a.get("id") == key and a.get("question") == prompt["question"] and a.get("cardOK") and
                    d.get("status") == "reviewed", f"{key} 缺少审查或路由错误")
            scope, final = d["scope"], d["final"]
            sku = scope["sku"]
            require(sku in self.own and self.profiles[sku]["identity"]["model"] in prompt["prompt"]
                    and self.version == scope["version"] == a["version"] and scope["edition"] == self.edition
                    and scope["weeks"] == self.weeks, "原题、主体或版本不符")
            check_stages(d["calls"], sequential="method" in d)
            if "method" in d:
                check_disposition(d, a["report"])
                if d["method"] in ACTION_METHODS:
                    self.check_action(d, a["report"])
            require(d["diagnosis"] and d["challenge"] and d["key"], "缺少独立提案")
            fields = ("issue", "reason", "ifYes", "ifNo") if d.get("method") in ACTION_METHODS else (
                "issue", "reason", "switchIf")
            require(all(final[k] and final[k] in a["report"] for k in fields)
                    and a["action"] and a["action"] == d["action"], "没有交付裁决")
            sig = (d["key"], scope, final, a["action"], d.get("challenge"), d.get("limits"))
            require(decisions.setdefault((sku, scope["goal"]), sig) == sig, "同一经营范围给出冲突动作")
            require(len(d["market"]) == len(self.channels) and {x["channel"] for x in d["market"]} == self.channels,
                    "渠道缺失或重复")
            for fact in d["market"]:
                require(fact["kind"] in {"market", "gap"} and fact["text"] in a["report"], "缺少市场对照")
                self._check_fact(sku, fact, a["report"])
                market_rows += 1
            if prompt["question"] == "PS-01":
                prices += self._check_price(sku, prompt["prompt"], a["report"])
            ids = {final["support"], final["counter"], final["peer"]} - {None}
            require(final["support"] != final["counter"] and len(ids) == len(d["cited"])
                    and ids == {row["id"] for row in d["cited"]}, "引用不全")
            for fact in d["cited"]:
                require(fact["text"] in a["report"], "证据未展示")
                self._check_fact(sku, fact)
                checked += 1
            if final["value"]:
                evidence = d["evidence"]
                profile = self.profiles[sku]
                snippets = []
                for ref, v in profile["passages"].items():
                    src = profile["sources"].get(v["slot"], {})
                    if (v.get("evidence_id") and v["evidence_id"] + "/" + ref == evidence
                            and v["evidence_id"] == src.get("evidence_id") and src.get("kind") == "selling_point"
                            and any(v["text"] in (src.get(k) or "") for k in ("description", "title"))):
                        snippets.append(v["text"])
                snippets += [str(v["raw"]) for v in profile["parameters"].values() if v["evidence_id"] == evidence]
                require(any("「" + x + "」" in a["report"] for x in snippets), "引文超出本品原文")
                quotes += 1
            if d["key"] not in review:
                review[d["key"]] = self.review_priorities(d)
        return dict(questions=len(answers), decisions=len(decisions), checked=checked,
                    channel_rows=market_rows, prices=prices, quotes=quotes,
                    review={key: flags for key, flags in review.items() if flags})
