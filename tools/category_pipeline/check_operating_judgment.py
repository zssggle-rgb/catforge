"""Audit business choices independently from the Node reader and purchase studies."""
import argparse
from hashlib import sha256
from collections import Counter
from decimal import Decimal
from pathlib import Path
import json
import re

from check_operating_decisions import require
from check_operating_trends import audit_trends, column, validate, verify_recent
from check_purchase_study import records, verify_market

TRIAL = {"price", "message"}


def require_close(value, expected):
    if expected is None:
        require(value is None, "缺记录不能补零")
    else:
        require(value is not None and abs(Decimal(str(value)) - expected) <= Decimal(".00501"), "近周数据错位")


def audit_series(row, panel, own, field):
    def price(x):
        return Decimal(x["revenue"]) / Decimal(x["units"]) if Decimal(x["units"]) else None

    a, b = (panel["series"][s] for s in (own, row["sku"]))
    for i, cell in enumerate(row["series"], 4):
        x, y = price(a[i]), price(b[i])
        require_close(cell["gap"], x-y if None not in (x, y) else None)
        u, v, t = Decimal(a[i][field]), Decimal(b[i][field]), Decimal(panel["totals"][i][field])
        require_close(cell["mix"], 100*u/(u+v) if u+v else None)
        require_close(cell["share"], 100*u/t if t else None)
    for left,right in zip(row["series"],row["series"][1:]):
        start,end=left["gap"],right["gap"]
        if None in (start,end,left["share"],right["share"]) or start==end:
            continue
        def exception(metric):
            if None in (left[metric],right[metric]):
                return False
            return (end-start)*(right[metric]-left[metric]) >= 0
        dates=left["week"]+"→"+right["week"]
        require((dates in row["text"]) == (exception("share") or exception("mix")), "异常周反查遗漏或误报")


def total(rows, field):
    if any(row is None for row in rows):
        return None
    return sum(Decimal(row[field]) for row in rows)


def percent(x, y):
    return x * 100 / y if y and x is not None else None


def audit_pair(item, left, right, field):
    def price(rows):
        units = total(rows, "units")
        return total(rows, "revenue") / units if units else None

    require(len(item["halves"]) == 2, "缺近期比较")
    parts = (item["before"], item["now"], item["omitLast"], item["last"], *item["halves"])
    for actual, (a, b) in zip(parts, [(0, 4), (4, 8), (4, 7), (7, 8), (4, 6), (6, 8)], strict=True):
        x, y = left[a:b], right[a:b]
        own, peer = total(x, field), total(y, field)
        l, r = price(x), price(y)
        require_close(actual["own"], own)
        require_close(actual["peer"], peer)
        require_close(actual["mix"], percent(own, own + peer))
        require_close(actual["gap"], l - r if None not in (l, r) else None)


def channel_totals(data, panel, field, sku):
    own = panel["series"][sku]
    periods = [slice(0, 4), slice(4, 8)]
    a, b = [total(own[p], field) for p in periods]
    x, y = [total(panel["totals"][p], field) for p in periods]
    sizes = [p["size"] for p in (data.get("position") or {}).get("places", [])
             if p["field"] is None and p["market"] == data["decision_inputs"]["market"]
             and p["size"]["channel"] == panel["channel"]]
    reported = []
    if len(sizes) == 1 and (sizes[0].get("growth") or {}).get("matched_skus") == panel["comparable"]:
        size = sizes[0]
        for key, n in zip(["previous", "current"], (x, y)):
            obs = size[key].get(field)
            fixed = size["growth"].get(key + "_" + field)
            if (None not in (obs, fixed, n) and Decimal(obs) >= n and Decimal(obs) > 0
                    and Decimal(fixed) == n):
                reported.append(Decimal(obs))
    return (a, b), (x, y), reported


def audit_channel(item, data, panel, field, sku):
    (a, b), (x, y), reported = channel_totals(data, panel, field, sku)
    for actual, expected in zip(item["own"], (a, b), strict=True):
        require_close(actual, expected)
    require_close(item["lastWeight"], percent(total(panel["series"][sku][-1:], field), b))
    ok = sku in panel["included"] and panel["comparable"] >= 2 and x and y and None not in (a, b)
    require_close(item["relative"], b - y * a / x if ok else None)
    expected = [percent(n, obs) for n, obs in zip((x, y), reported)]
    if len(expected) != 2:
        require(item["coverage"] is None, "缺报不可推算覆盖")
    else:
        require(item["coverage"] is not None, "遗漏销量覆盖")
        for actual, value in zip(item["coverage"], expected, strict=True):
            require_close(actual, value)


def audit_sensitivity(item, panel, sku, field):
    subject, market = panel["series"][sku], panel["totals"]
    usable = (sku in panel["included"] and panel["comparable"] >= 2 and all(subject)
              and all((total(p, field) or 0) > 0 for p in (market[:4], market[4:]))
              and total(subject, field) is not None)
    expected = dict.fromkeys(["groupLastPct", "restLastPct", "omitLastShare", "byEarly", "byPrevious"])
    if usable:
        last, group = total(market[7:], field), total(market[4:], field)
        n, period = total(subject[7:], field), total(subject[4:], field)
        expected.update(groupLastPct=percent(last, group),
                        restLastPct=percent(last-n, group-period) if last >= n and group > period else None,
                        omitLastShare=percent(period-n, group-last))
        for label, window in [("byEarly", slice(4, 6)), ("byPrevious", slice(6, 7))]:
            base = total(market[window], field)
            if last > 0 and base > 0:
                expected[label] = last * total(subject[window], field) / base
    values = item.get("sensitivity") or {}
    require(values.keys() == expected.keys(), "末周参照缺失")
    for key, value in expected.items():
        require_close(values[key], value)


LINK_LABELS = {"decision": "决定前核实", "timing": "核实时机", "context": "补充解释",
               "parallel": "并行排障", "none": "无需前置核查"}


def digest(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def verify_link(board, d, raw, contrast=None):
    """Reconstruct exactly what the reviewer could see and recompute the release boundary."""
    f, audit = d["final"], d["audit"]
    relation = f["relation"]
    require(relation in LINK_LABELS, "未定义核查关系")
    active = relation != "none"
    scopes = {o["id"]: [o["channel"], "本品" if g["sku"] == board["scope"]["sku"] else g["relation"],
                         board["products"][g["sku"]]]
              for g in board["issues"]["groups"] for o in g["observations"]}
    pair = sorted([f["yes"], f["no"]], key=digest) if active else []
    payload = dict(method=d["method"], phase="audit", scopes=scopes, decision=f["issue"],
                   defaultPlan=f["defaultPlan"], question=f["condition"],
                   branches=[pair] if active else [], triggers=[f["switchWhen"]])
    if f.get("watch"):
        payload["window"] = review_window(board, f["watch"])
    if "reasons" in board:
        owners = {}
        for reasons in board["reasons"].values():
            for entry in reasons.values():
                benefits = owners.setdefault(entry["sku"], {})
                if entry.get("benefit"):
                    benefits[entry["benefit"]] = True
        payload["owners"] = [[board["products"][sku], "本款" if sku == board["scope"]["sku"] else "对照", list(items)]
                             for sku, items in owners.items()]
    require(d["calls"][-2 if contrast else -1]["input"] == digest(payload), "盲审输入与本次安排或分支不匹配")
    flags = []
    signal = raw["triggers"]
    require(len(signal) == 1 and (signal[0] is None or isinstance(signal[0], bool))
            and isinstance(raw["usable"], bool) and len(raw["branches"]) == int(active)
            and (raw["scope"] is None or raw["scope"] in scopes), "盲审材料不完整")
    if signal[0] is not True:
        flags.append("unrelated-trigger" if signal[0] is False else "unclear-trigger")
    if not raw["usable"]:
        flags.append("default-unconfirmed")
    role, note = "none", raw["reason"]
    if active:
        if raw["scope"] != f["source"]:
            flags.append("scope-unconfirmed" if raw["scope"] is None else "scope-mismatch")
        b, = raw["branches"]
        role, note = b["role"], b["note"]
        sides = dict(zip(pair, b["sides"], strict=True))
        require(set(sides.values()) <= {"yes", "no", "either", "unknown"}
                and isinstance(b["unsupported"], bool) and role in (LINK_LABELS.keys()-{"none"}) | {"same", "unknown"},
                "审查方向无效")
        pos, neg = sides[f["yes"]], sides[f["no"]]
        if pos == "no" or neg == "yes":
            flags.append("reversed")
        elif (pos, neg) != ("yes", "no"):
            flags.append("direction-unconfirmed")
        if b["unsupported"]:
            flags.append("unsupported")
        if role == "same":
            flags.append("same-action")
        if role == "unknown":
            flags.append("link-unconfirmed")
    if role != relation:
        flags.append("role-mismatch")
    review = dict(role=role, flags=flags, note=note, scope=raw["scope"], reason=raw["reason"])
    eligible = not flags and role in {"decision", "timing"}
    require(eligible == (contrast is not None), "改判关联漏审或无须复审")
    if eligible:
        probe = dict(method=d["method"], phase="contrast", decision=f["issue"], outcomes=pair)
        require(d["calls"][-1]["input"] == digest(probe), "改变了对照的经营问题")
        review["contrast"] = {k: contrast[k] for k in ("choice", "effect", "why")}
        require(contrast["choice"] and contrast["why"] and
                contrast["effect"] in {"decision","timing","unknown","unchanged"}, "未交代实际动作差异")
        if contrast["effect"] != role:
            flags.append("role-mismatch")
    require(audit == dict(review, prerequisite=eligible and not flags), "盲审结论与原答不符")
    require(d["plan"] == (f["defaultPlan"] if raw["usable"] else "经营建议待核，维持现状"), "缺证安排被覆盖")
    expected = LINK_LABELS[relation] + (" · " + d["selected"]["label"] if active else "")
    require(d["next"] == ("核查关系待核，不据此改变安排" if flags else expected), "核查用途或风险未披露")
    return flags


def audit_comparisons(item, data, panel, field, sku):
    (a, b), (x, y), reported = channel_totals(data, panel, field, sku)
    usable = sku in panel["included"] and panel["comparable"] >= 2 and x and y and None not in (a, b)
    for name, base in (("fixedShare", (x, y)), ("reportedShare", reported)):
        if usable and len(base) == 2:
            require(item[name] is not None, "缺少市场比较")
            for n, d, value in zip((a, b), base, item[name], strict=True):
                require_close(value, percent(n, d))
        else:
            require(item[name] is None, "无基线时不能推算份额")
    residual = reported[1] - y if len(reported) == 2 else None
    for week, row in zip((6, 7), item["recent"], strict=True):
        n = total([panel["series"][sku][week]], field)
        base = Decimal(panel["totals"][week][field])
        require_close(row["own"], n)
        require_close(row["total"], base)
        require_close(row["share"], percent(n, base) if usable else None)
        require_close(row["lower"], percent(n, base + residual)
                      if usable and base and residual is not None else None)


def verify_priorities(board, inputs, plan, panels, field):
    """Rebuild the required scopes from the ledger, not the model's shortlist."""
    own = board["scope"]["sku"]
    expected = {}
    for ch, panel in panels.items():
        usable = own in panel["included"] and panel["comparable"] >= 2
        actions = {"observe", "conditions"} if usable else {"sample"}
        if panel["comparable"] < panel["members"]:
            actions.add("sample")
        expected[own, ch] = ("本款与市场", actions)
    for p in plan["index"]:
        for m in p["markets"]:
            same_group = "choices" in board and p["sku"] in panels[m["channel"]]["included"]
            if not same_group and not p["focus"] and not m["weak"]:
                continue
            actions = {"conditions"}
            if m["weak"]:
                actions.add("terms" if p["role"] == "sibling" else "rival")
            if p["sku"] in plan["pairs"]:
                actions.add("value")
            expected[p["sku"], m["channel"]] = ("同门" if p["role"] == "sibling" else "外部", actions)

    groups, links = board["issues"]["groups"], board["issues"]["links"]
    require(len(groups) == len({g["sku"] for g in groups}) == len({k[0] for k in expected}), "重复或遗漏问题")
    refs = {}
    for group in groups:
        target = group["sku"]
        for item in group["observations"]:
            key = target, item["channel"]
            require(key in expected and key not in refs and expected[key][0] == group["relation"], "问题归属错误")
            ref = item["id"]
            fact = board["evidence"].get(ref, {})
            require((fact.get("sku"), fact.get("channel")) == key and
                    fact.get("kind") == ("market" if own == target else "pair"), "问题依据错配")
            refs[key] = ref
            panel = panels[key[1]]
            if target == own:
                audit_channel(item, inputs, panel, field, own)
                audit_sensitivity(item, panel, own, field)
                audit_comparisons(item, inputs, panel, field, own)
            else:
                require(item["inGroup"] == (target in panel["included"]), "对照分母错误")
                audit_pair(item, panel["series"][own], panel["series"][target], field)
    pairs = [o for g in groups for o in g["observations"] if "halves" in o]
    for o in pairs:
        expected_ids = [flag.split(":")[-1] for flag in stable_alternatives(board["evidence"], o["id"], pairs)]
        require(sorted(o.get("stronger", [])) == sorted(expected_ids), "稳定备选缺失或错配")
    for group in groups:
        targets = recent_alternatives(groups, group["sku"])
        require(sorted(group.get("alternatives", [])) == sorted(targets), "近期备选缺失或错配")
    require(refs.keys() == expected.keys(), "漏掉经营问题或渠道")
    require(links.keys() == board["work"].keys(), "工作关联遗漏")
    actual = {k: set() for k in expected}
    for number, w in board["work"].items():
        key = w["sku"], w["channel"]
        require(key in refs and links[number] == refs[key] and w["action"] not in actual[key], "串题或重复工作")
        actual[key].add(w["action"])
    for key, (_, required) in expected.items():
        require(required <= actual[key], "缺少渠道或对照的核查工作")


def audit_choices(board, inputs, field):
    """Aggregate the authorised own roster directly from raw cells, never from pair sums."""
    own = board["scope"]["sku"]
    roster = [own] + sorted(p["sku"] for p in inputs["products"] if p["role"] == "sibling")
    groups = board["issues"]["groups"]
    expected = []
    for panel in inputs["panels"]:
        ch = panel["channel"]
        ids = {g["sku"]: o["id"] for g in groups for o in g["observations"] if o["channel"] == ch}
        fixed = set(panel["included"]) if panel["comparable"] >= 2 else set()
        members = [s for s in roster if s in fixed]
        recent = None
        if own in members:
            totals = column(panel["totals"], field)
            values = [sum(row) for row in zip(*(column(panel["series"][k], field) for k in members), strict=True)]
            require(all(a <= b for a, b in zip(values, totals)), "品牌组合超出市场")
            recent = verify_recent(values[-4:], totals[-4:], inputs["weeks"][-4:])
            if sum(totals[:4]) and sum(totals[4:]):
                require(fixed <= ids.keys(), "缺少同组对照")
        internal, external, references = [], [], []
        for sku in sorted(ids.keys() - {own}):
            bucket = references if not {sku, own} <= fixed else internal if sku in roster else external
            bucket.append(ids[sku])
        expected.append(dict(channel=ch, market=ids[own], internal=internal, external=external,
                             references=references, portfolio=dict(roster=roster, members=members, recent=recent)))
    validate(board.get("choices"), expected, "choices")


def verify_board(board, inputs, plan, studies):
    if "trends" in board:  # The earlier frozen v8 boards predate this separate ledger.
        audit_trends(board, inputs)
    scope = board["scope"]
    sku = scope["sku"]
    require(scope == plan["scope"] and sku == inputs["own"]["identity"]["sku"], "范围错配")
    facts = inputs["decision_inputs"]
    panels = {p["channel"]: p for p in facts["panels"]}
    field = "revenue" if scope["goal"] == "销额" else "units"
    require(board["studies"] == {k: v["key"] for k,v in plan["pairs"].items()}, "未使用同版购买理由")
    require(board["products"] == {r["sku"]:r["model"] for r in facts["products"]}, "身份错配")
    evidence = list(board["evidence"].values())
    markets = {e["channel"]:e for e in evidence if e["kind"] == "market"}
    require(markets.keys() == panels.keys(), "渠道遗漏")
    verify_priorities(board, inputs, plan, panels, field)
    if board["method"] == "action-review-v9":
        require("trends" in board, "缺少趋势事实")
        audit_choices(board, facts, field)
    index = {r["sku"]:r for r in plan["index"]}
    available = {}
    for p in index.values():
        for m in p["markets"]:
            key = (p["sku"], m["channel"])
            available[key] = m
            panel = panels[m["channel"]]
            selected = p["focus"] or m["weak"] or ("choices" in board and p["sku"] in panel["included"])
            if not (selected or m["channel"] in p["priceReference"]):
                continue
            panel = panels[m["channel"]]
            verify_market(m, panel, panel["series"][sku], panel["series"][p["sku"]], field)
            found = [e for e in evidence if (e["sku"],e.get("channel")) == key and e["kind"]=="pair"]
            require(len(found) == 1 and all(found[0][k] == m[k] for k in
                ("shift","delta","gap","higher","share","joint","without")), "配对复算不符")
            pressure = dict(kind="pressure",channel=key[1]) in p["focus"]
            require(found[0]["focus"] == pressure and found[0]["priceRef"] ==
                    (key[1] in p["priceReference"]), "比较对象用途错误")
            if selected:
                rows = [e for e in evidence if (e["sku"],e.get("channel")) == key and e["kind"]=="period"]
                require(len(rows)==1 and [v["week"] for v in rows[0]["series"]] == scope["weeks"][-4:],
                        "遗漏近周反查")
                audit_series(rows[0],panel,sku,field)
    for peer, pair in plan["pairs"].items():
        r = studies[pair["key"]]
        require((sku,peer)==(r["subject"],r["partner"]), "比较方向错位")
        reasons = board["reasons"][peer]
        require(reasons.keys()==pair["a"]["uses"].keys() | pair["b"]["uses"].keys(), "遗漏购买理由")
        for key, value in reasons.items():
            origin=pair[key[0].lower()]["uses"][key]
            require(value["sku"] == origin["sku"] and value["benefit"] == origin["benefit"] and
                    value["role"] == origin["role"] and set(value["refs"]) ==
                    {v for path in origin["paths"] for v in path["evidence"]}, "原文路径或角色错误")
        rows = [e for e in evidence if e["sku"]==peer]
        require([e["text"] for e in rows if e["kind"]=="doubt"] == ["撤回假设 · "+r["doubt"]], "遗失撤回条件")
        for kind in ("entry","choice","premium"):
            items=[e for e in rows if e["kind"]==kind]
            for row, item in zip(items,r[kind],strict=True):
                counter = item["counter"]
                checks = [c["label"]+"均登记"+c["a"] for c in counter["equalFields"]]
                checks += [c["text"] for c in counter["commonTitles"]]
                require(row["keys"]==item["left"]+item["right"] and row["text"].endswith(item["hypothesis"])
                        and row["status"]==item["status"] and row["verify"]==item["verify"]
                        and row["common"]==checks and row.get("applicable")==item.get("applicable"), "研究结论错配")
    for work in board["work"].values():
        target,ch,action=work["sku"],work["channel"],work["action"]
        require(work["trend"]==markets[ch]["trend"], "跨渠道判断")
        if target==sku:
            require(action in {"observe","supply","sample","conditions"} and (action != "conditions" or
                    target in panels[ch]["included"] and panels[ch]["comparable"] >= 2), "主体动作错配")
            continue
        m=available[target,ch]
        role=index[target]["role"]
        if action=="value":
            require(target in board["studies"], "未授权价值判断")
        elif action == "conditions":
            require(m["weak"] or index[target]["focus"] or
                    ("choices" in board and target in panels[ch]["included"]), "无配对的交易条件核查")
        else:
            require(m["weak"] and (action==("rival" if role=="peer" else "terms")
                    or action in TRIAL), "经营对照错配")
        if action in TRIAL:
            require(role=="peer" and target in panels[ch]["included"] and m["own"][0]>m["own"][1]
                    and m["other"][0]<m["other"][1] and work["trend"]=="持续弱"
                    and (action!="price" or m["premium"]), "试验权限越界")


def latest_answers(attempts):
    chosen={}
    for item in attempts:
        phase=item["phase"]
        chosen[phase]=item["answer"]
    return {k:json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())) for k,text in chosen.items()}


def tokens(text):
    return {text[i:i+2] for i in range(len(text)-1) if re.fullmatch("[一-龥]{2}",text[i:i+2])}


def weekly_figures(evidence, statements):
    """Highlight reused point observations for review, without interpreting prose."""
    series = [{abs(Decimal(str(r[k]))) for r in e["series"] if r[k] is not None}
              for e in evidence.values() if e["kind"] == "period" for k in ("share", "mix", "gap")]
    for text in statements:
        numbers = {Decimal(s) for s in re.findall(r"(?<![\d.])\d+\.\d+(?![\d.])", text)}
        if len(numbers) >= 2 and any(len(values & numbers) >= 2 for values in series):
            return True
    return False


def audit_references(board, channels, report):
    """A sign change is a sensitivity warning, never a cause."""
    for group in board["issues"]["groups"]:
        if group["sku"] != board["scope"]["sku"]:
            continue
        for row in group["observations"]:
            channel = row["channel"]
            if channel not in channels:
                continue
            ref = row["sensitivity"]
            a, b, n = ref["byEarly"], ref["byPrevious"], row["recent"][-1]["own"]
            require("末周参照　"+channel+"。" in report, "遗漏末周参照")
            flips = None not in (a,b,n) and min(a,b) < n < max(a,b)
            require(("基准敏感　"+channel+"。" in report) == flips, "与不同基准的方向不符")


def audit_windows(board, references, report):
    """Check the visible aggregates even when the selected task is market-wide."""
    peers = {board["evidence"][k]["sku"] for k in references if k}

    def number(n):
        if n is None:
            return "未知"
        return format(Decimal(str(n)).normalize(), "f") if n else "0"

    for g in board["issues"]["groups"]:
        if g["sku"] not in peers:
            continue
        for row in g["observations"]:
            if "halves" not in row:
                continue
            a, b = row["halves"]
            short = row["omitLast"]
            title = row["channel"] + " · " + board["products"][g["sku"]]
            prev, now, early, late = [part["peer"] for part in (row["before"],row["now"],a,b)]
            if None not in (prev,now,early,late) and (now-prev)*(late-early)<0:
                caption = "对照时段　"+title+"。对照款前期至本期 "+number(prev)+"→"+number(now)
                require(caption+"，本期前半至后半 "+number(early)+"→"+number(late) in report,
                        "对照款跨期与近期反向，必须标明时段")
            line = (title + "。本款在双款内部占比（%）" + number(a["mix"]) + "→" + number(b["mix"]) +
                    "，本款减对照成交均价（元）" + number(a["gap"]) + "→" + number(b["gap"]) +
                    "。去末周后本款内部占比（%）" + number(short["mix"]) + "，价差（元）" + number(short["gap"]) +
                    ("。" if row["inGroup"] else "。对照不在固定组内。"))
            require(line in report, "展示的比较时段、价差或对照范围错配")


def stable_alternatives(facts, lead, peers):
    """Same channel and direction. Ask for justification, never promote by size alone."""
    main = facts[lead]
    shift, delta = main.get("shift"), main.get("delta")
    if not shift or not delta or not shift[0] <= 0 <= shift[1]:
        return []
    flags = []
    for item in peers:
        alternative = facts[item["id"]]
        interval = alternative.get("shift")
        change = alternative.get("delta")
        if not interval or not change or alternative["channel"] != main["channel"]:
            continue
        if (delta < 0 and interval[1] < 0 and change < delta or
                delta > 0 and interval[0] > 0 and change > delta):
            flags.append("stronger-stable-alternative:" + item["id"])
    return flags


def sample_priority(data, decision):
    """Can switching to all reported records reverse the observed share movement?"""
    work = decision["selected"]
    if not work or work["action"] != "sample":
        return []
    sku, channel = decision["scope"]["sku"], work["channel"]
    field = "revenue" if decision["scope"]["goal"] == "销额" else "units"
    inputs = data["decision_inputs"]
    panel = next(p for p in inputs["panels"] if p["channel"] == channel)
    if sku not in panel["included"] or panel["comparable"] < 2:
        return []
    (a, b), (x, y), reported = channel_totals(data, panel, field, sku)
    if len(reported) != 2 or not x or not y or None in (a, b):
        return []
    fixed_change = b / y - a / x
    reported_change = b / reported[1] - a / reported[0]
    return ["sample-priority-same-direction"] if fixed_change * reported_change > 0 else []


def recent_alternatives(groups, selected):
    """Compare the same channels. A consistent larger swing calls for review, not an automatic switch."""
    moves = {}
    for group in groups:
        changes = {}
        for row in group["observations"]:
            if "halves" not in row:
                continue
            start, end = (h["mix"] for h in row["halves"])
            if start is not None and end is not None:
                changes[row["channel"]] = (round(end - start, 2), row["id"])
        moves[group["sku"]] = changes
    current = moves.get(selected, {})
    if len(current) < 2:
        return []
    flags = []
    for peer in moves.values():
        if not current.keys() <= peer.keys():
            continue
        values = [peer[ch][0] for ch in current]
        if min(values) <= 0 <= max(values):
            continue
        if all(abs(peer[ch][0]) > abs(current[ch][0]) for ch in current):
            flags.append(sorted(peer[ch][1] for ch in current))
    return flags


def review_window(board, watch):
    """The ledger and cohort have already been checked against the eight raw weeks."""
    if watch is None:
        return None
    require(isinstance(watch, dict) and set(watch) == {"id", "metric", "direction"}, "复评条件不完整")
    ref, kind, move = (watch[k] for k in ("id", "metric", "direction"))
    names = dict(share="固定组份额", mix="本款在双款内占比", joint="两款合计份额", portfolio="本品牌组合份额")
    require(kind in names and move in {"up", "down"}, "复评指标或方向不明")
    scope = next((c for c in board["choices"] if ref in [c["market"], *c["external"], *c["internal"]]), None)
    require(scope and (kind == "share" or (kind == "portfolio") == (ref == scope["market"])), "复评范围错误")
    panel = next(p for p in board["trends"]["channels"] if p["channel"] == scope["channel"])
    target = board["evidence"][ref]["sku"]
    if kind == "portfolio":
        recent = scope["portfolio"]["recent"]
    else:
        if kind == "share":
            series = panel["products"][target]["result"]
        else:
            series = next(p for p in panel["pairs"] if p["sku"] == target)[kind]
        recent = series and series.get("market", series)["recent"]
    values = recent and recent["weekly"][-3:]
    state = "unknown"
    if values and None not in values:
        steps = [b-a for a, b in zip(values, values[1:])]
        met = min(steps) > 0 if move == "up" else max(steps) < 0
        state = "met" if met else "unmet"
    own = board["products"][board["scope"]["sku"]]
    peer = board["products"][target]
    name = dict(share=peer, portfolio="授权同品牌组合", mix=f"{own}（对照{peer}）", joint=f"{own}与{peer}")
    return dict(id=ref, channel=scope["channel"], product=name[kind], metric=names[kind],
                through=board["scope"]["weeks"][-1], direction="连续两周上升" if move=="up" else "连续两周下降",
                state=state)


def priority_flags(board, decision):
    """Flag material alternatives for review without prescribing a winning SKU."""
    i, c, f = (decision[k] for k in ("diagnosis", "challenge", "final"))
    lead = f["lead"]
    cited = {lead, i["lead"], i["instead"], i["cross"], c["rival"], c["cross"],
             c["test"], f["cross"], f["other"], *f["basis"]}
    facts = board["evidence"]
    groups = board["issues"]["groups"]
    selected = {lead, f["source"]} - {None}
    channels = {facts[key]["channel"] for key in selected}
    flags = []
    if board.get("choices"):
        for ch in board["trends"]["channels"]:
            for p in ch["pairs"]:
                if p["role"] != "peer" or p["signal"] not in ("relative_pressure", "relative_gain"):
                    continue
                ref = next(k for k, e in facts.items() if e.get("channel")==ch["channel"]
                           and e["sku"]==p["sku"] and e["kind"]=="pair")
                if ref not in cited:
                    flags.append("external-not-cited:"+ref)
    if weekly_figures(facts, [i["impact"], i["urgency"], i["reason"], c["reason"], f["tradeoff"],
                              f["issue"], f["reason"], f["resolution"]]):
        flags.append("weekly-figures-check-period")
    pairs = [o for g in groups for o in g["observations"] if "halves" in o]
    for key in sorted(selected):
        flags.extend(stable_alternatives(facts, key, pairs))
        for refs in recent_alternatives(groups, facts[key]["sku"]):
            flags.append("recent-pair-alternative:" + ",".join(refs))
    if pairs:
        def magnitude(o):
            return abs(facts[o["id"]]["delta"] or 0)
        largest = max(map(magnitude, pairs))
        if largest and all(o["id"] not in cited for o in pairs if magnitude(o) == largest):
            flags.append("largest-mix-not-addressed")
    for o in pairs:
        if o["channel"] not in channels or o["id"] not in cited:
            continue
        before, now, omitted = (o[k]["mix"] for k in ("before", "now", "omitLast"))
        if None not in (before, now, omitted) and (now-before)*(omitted-before) < 0:
            flags.append("mix-week-sensitive")
        if o["now"]["gap"] is not None and o["omitLast"]["gap"] is not None:
            if o["now"]["gap"] * o["omitLast"]["gap"] < 0:
                flags.append("price-week-sensitive")
    return list(dict.fromkeys(flags))


def audit_choice_display(board, channel, report):
    def number(v):
        return format(Decimal(str(v)).normalize(), "f") if v else "0"

    def span(r):
        return number(r["early"])+"%→"+number(r["late"])+"%"

    choice = next(c for c in board["choices"] if c["channel"] == channel)
    group = choice["portfolio"]
    r = group["recent"]
    if r and r["direction"] is not None:
        prefix = f'组合位置　{channel}。本细分市场授权同品牌名单中 {len(group["members"])}/{len(group["roster"])}'
        require(prefix+" 款进入固定组。近四周前后两段合计份额 "+span(r) in report, "组合份额或覆盖错位")
    else:
        require("组合位置　" not in report, "缺少固定组仍报告组合")
    expected = []
    for ch in board["trends"]["channels"]:
        for p in ch["pairs"]:
            if p["role"] != "peer" or p["signal"] not in ("relative_pressure", "relative_gain"):
                continue
            left, right = [span(ch["products"][sku]["result"]["market"]["recent"])
                           for sku in (board["scope"]["sku"], p["sku"])]
            reading = "承压" if p["signal"] == "relative_pressure" else "走强"
            expected.append(ch["channel"]+"。近四周前后两段固定组份额，本款"+left+"，"+
                            board["products"][p["sku"]]+right+"。本款相对"+reading+"，不能据此认定转单。")
    shown = [s.removeprefix("近期对外变化　") for s in report.splitlines() if s.startswith("近期对外变化　")]
    require(sorted(shown) == sorted(expected), "竞争变化遗漏或方向错误")


def inspect_case(board, row):
    d=row["decision"]
    require(d.get("status") == "reviewed", "三轮判断未全部完成")
    i,c,f=d["diagnosis"],d["challenge"],d["final"]
    work, evidence=board["work"],board["evidence"]
    require(d["method"]==board["method"] in ("action-review-v8","action-review-v9") and d["scope"]==board["scope"] and
            row["sku"]==d["scope"]["sku"] and d["key"]==board["key"],"三轮范围不符")
    current = d["method"] == "action-review-v9"
    if current:
        require("watch" in f and "window" in d and d["window"] == review_window(board, f["watch"]), "复评判定不符")
        if d["window"]:
            w = d["window"]
            state = {"unmet":"尚未达到", "met":"已达到，当前即应复评", "unknown":"证据不足"}[w["state"]]
            caption = f'复评信号　{w["channel"]} · {w["product"]} · {w["metric"]}{w["direction"]}，截至{w["through"]}，'
            require(caption+state in row["report"], "复评状态展示错位")
    stages=["diagnose","challenge","decide","audit","contrast"]
    phases=[v["phase"] for v in row["attempts"]]
    require(phases==[v["phase"] for v in d["calls"]] and phases==sorted(phases,key=stages.index)
        and phases.count("audit")==1 and phases.count("contrast")<=1
        and all(1<=phases.count(k)<=2 for k in stages[:3]), "轮次顺序或次数异常")
    ids = {x["id"]: x["channel"] for g in board["issues"]["groups"] for x in g["observations"]}
    lead = f["lead"]
    for p, main, second in [(i, i["lead"], "instead"), (c, i["lead"], "rival"), (f, lead, "other")]:
        optional = current and second == "rival"
        require(main in ids and ((optional and p[second] in (None, main)) or
                (p[second] in ids and p[second] != main if len(ids)>1 else p[second] is None)),
                "未核对不同经营问题")
        outside = {k for k, ch in ids.items() if ch != ids[main]}
        require((optional and p["cross"] is None) or (p["cross"] in outside if outside else p["cross"] is None),
                "另一渠道未审查")
    require(c["test"] == f["test"] and c["test"] in evidence and
            c["effect"] in {"keep","parallel","replace","unknown"} and
            (c["rival"] not in (None,i["lead"]) or c["effect"] in {"keep","unknown"} or
             current and c["effect"] == "parallel" and c["cross"] is not None) and
            f["response"] in {"accept","partial","decline"}, "反方依据被更换")
    require(f["order"] in {"first","parallel","watch"} and
            (f["order"] != "parallel" or f["other"]), "优先级不明")
    active = f["relation"] != "none"
    chosen = work.get(f["pick"])
    if active:
        require(chosen and f["source"] in ids and board["issues"]["links"].get(f["pick"]) == f["source"]
                and chosen["action"] == f["ask"], "首查工作与核查用途不符")
        require(all(isinstance(f[k], str) and len(f[k].strip()) >= 6 for k in ("condition", "yes", "no"))
                and f["yes"].strip() != f["no"].strip(), "核实条件或两种结果无效")
        require(not re.search(r"[<>≤≥]|\d\s*(?:[%％]|元|台|个百分点)", f["condition"]), "擅设数值目标")
    else:
        require(all(f[k] is None for k in ("source", "ask", "condition", "yes", "no", "pick")), "无前置核查却派工")
    require(0 < len(f["basis"]) <= 7 and len(f["basis"]) == len(set(f["basis"]))
            and ({lead,f["source"]}-{None}) <= set(f["basis"]) <= evidence.keys(), "裁决未引用所选问题")
    require(d["selected"] == chosen, "核查范围被替换")
    target = chosen or evidence[lead]
    linked = [evidence[k] for k in f["basis"] if evidence[k]["sku"]==target["sku"] and evidence[k].get("keys")]
    for ref in f["basis"]:
        e = evidence[ref]
        if e["kind"] == "premium":
            channels = ({target["channel"]} if e["sku"] == target["sku"] else
                        {evidence[v].get("channel") for v in [*f["basis"], f["other"], f["cross"]]
                         if v and evidence[v]["sku"] == e["sku"] and evidence[v]["kind"] == "pair"})
            require(any(t["channel"] in channels for t in e["applicable"]), "价差串渠道")
    if chosen and chosen["action"]=="value":
        require(linked,"未引用购买依据")
    if chosen and chosen["action"] in TRIAL:
        need = "choice" if chosen["action"]=="message" else "premium"
        require(f["relation"]=="decision" and lead == f["source"] and f["order"] == "first" and c["effect"]!="unknown" and f["yes"]!=f["no"] and
                any(e["kind"]==need and e["status"]=="双边线索待核" and
                    (need!="premium" or any(t["channel"]==target["channel"] and t["side"]=="A"
                                            for t in e["applicable"])) for e in linked), "试验缺双边依据")
    raw=latest_answers(row["attempts"])
    concerns=verify_link(board,d,raw["audit"],raw.get("contrast"))
    require(all(isinstance(x, str) and len(x.strip()) >= 6 for x in
                (c["proposal"],c["delay"],c["boundary"],i["defaultPlan"],f["defaultPlan"],f["switchWhen"])),
            "未说明替代方案、推迟代价或改判条件")
    old, main = evidence[i["lead"]], evidence[lead]
    if current:
        audit_choice_display(board, main["channel"], row["report"])
    external = "仅准备受控试验" if chosen and chosen["action"] in TRIAL and not concerns else "维持价格和页面"
    priority = {"first":"本周优先","parallel":"并行推进","watch":"有条件观察"}[f["order"]]
    require(d["selected"] == chosen and d["external"] == external and d["priority"] == priority
            and d["changes"] == dict(problem=old["sku"] != main["sku"], channel=old["channel"] != main["channel"]),
            "主问题变化与首查工作混淆")
    def rendered(match):
        key=match.group()
        if key in work:
            return work[key]["label"]
        if key not in evidence:
            return "待核引用"
        e=evidence[key]
        return e.get("channel","")+board["products"][e["sku"]]+"的证据"
    for stage, actual in zip(stages[:3],(i,c,f),strict=True):
        for name,v in actual.items():
            if stage == "decide" and name == "basis":
                refs = raw[stage]["basis"]
                require(isinstance(refs, list) and len(refs) <= 5
                        and list(dict.fromkeys([lead, *([f["source"]] if active else []), *refs])) == v, "附加依据与原答不符")
            elif name != "target" and not (stage == "decide" and name == "pick"):
                require(raw[stage].get(name)==v, "模型回执与判断不一致")
    report = row["report"]
    require("本周决定　"+priority+" · "+main["channel"]+" · "+board["products"][main["sku"]] in report,
            "主问题展示错位")
    require(("核验后的取舍　" in report) == (active and not concerns)
            and ("改判条件　" in report) == (not concerns), "未通过的核查不能作为前提")
    if "default-unconfirmed" in concerns:
        require("判断待核　" in report and "当前安排　"+d["plan"] in report and "核对依据　" in report
                and f["defaultPlan"] not in report and f["defaultPlan"] not in d["action"],
                "未核准的默认安排仍被展示")
        return concerns+priority_flags(board,d)
    require("核查用途　"+d["next"] in report, "核查用途展示错位")
    expect = [i["impact"], i["urgency"], i["reason"], f["tradeoff"], c["reason"], f["resolution"], f["reason"],
              c["proposal"], c["delay"], c["boundary"], d["plan"], f["issue"], d["external"], evidence[c["test"]]["text"]]
    if not concerns:
        expect.append(f["switchWhen"])
        if active:
            expect.extend([f["condition"], f["yes"], f["no"], chosen["label"]])
    if concerns == ["role-mismatch"]:
        expect.append(f["condition"])
    require(all(t and re.sub(r"\b[WE]\d+\b",rendered,t,flags=re.ASCII) in report for t in expect),
            "答复未落实裁决")
    audit_windows(board, [lead, f["other"], f["cross"], c["test"], *f["basis"]], report)
    audit_references(board, {main["channel"], target["channel"]}, report)
    flags=concerns+priority_flags(board,d)
    for e in evidence.values():
        if e["kind"]!="pair" or e["channel"]!=target["channel"] or not (e["focus"] or e["sku"]==target["sku"]):
            continue
        gap=e["gap"][1] if e["gap"] else None
        if gap:
            direction="高" if gap>0 else "低"
            amount=format(Decimal(str(abs(gap))).normalize(), "f")
            detail=board["products"][e["sku"]]+"。本期本款成交均价比对照"+direction+amount+"元"
            require(detail in row["report"],"答复中成交价对象或方向不符")
        if e["sku"]==target["sku"] and not e["higher"]:
            flags.append("check-price-direction")
    if not current and not any(e["kind"]=="pair" and e["shift"] and e["shift"][1]<0 for e in evidence.values()):
        require(not any(re.search("压力对手|最强外部压力",p.get(k,""))
                        for p in (i,c,f) for k in ("issue","reason","resolution","premise")),
                "参照误作压力")
    for name,text,source in [("challenge",c["reason"],evidence[c["test"]]["text"]+i["premise"]),
                             ("resolution",f["resolution"],c["reason"]+evidence[c["test"]]["text"])]:
        if not tokens(text).intersection(tokens(source)):
            flags.append(name+"-unlinked")
    if any(e["kind"]=="pair" and e["focus"] and e["channel"]==target["channel"] and
           e["sku"]!=target["sku"] and any(t["kind"]=="pair" and t["sku"]==target["sku"]
           and t["relation"]==e["relation"] and t["channel"]==target["channel"] for t in evidence.values())
           for e in evidence.values()):
        flags.append("alternative-pressure")
    if c["effect"]=="replace" and lead!=c["rival"]:
        flags.append("declined-switch")
    if not any(evidence[k].get("keys") for k in f["basis"]):
        require("判断边界　本次裁决没有引用具体购买理由" in row["report"], "缺失产品依据未披露")
        flags.append("no-product-basis")
    elif target["sku"] != board["scope"]["sku"] and not any(
            evidence[k].get("keys") and evidence[k]["sku"]==target["sku"] for k in f["basis"]):
        flags.append("market-only")
    return flags


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("inputs","plans","studies","boards"):
        parser.add_argument("--"+k, type=Path, required=True)
    parser.add_argument("--full",action="store_true")
    parser.add_argument("answers", nargs="+", type=Path)
    args=parser.parse_args()
    rows=list(records(args.inputs))
    studies={r["id"]:r["result"] for r in records(args.studies)}
    plans={r["scope"]["sku"]:r for r in records(args.plans)}
    boards={r["scope"]["sku"]:r for r in records(args.boards)}
    require(boards.keys()==plans.keys()=={r["data"]["own"]["identity"]["sku"] for r in rows}
            and len(rows)==len(boards), "名单不符")
    source = {r["data"]["own"]["identity"]["sku"]: r["data"] for r in rows}
    for sku, data in source.items():
        verify_board(boards[sku],data,plans[sku],studies)
    count=Counter()
    seen=set()
    attention={}
    for file in args.answers:
        for row in records(file):
            sku=row["sku"]
            require(sku not in seen, "重复回执")
            seen.add(sku)
            flags=inspect_case(boards[sku],row) + sample_priority(source[sku], row["decision"])
            if flags:
                attention[sku]=flags
            count["subjects"]+=1
            count["attempts"]+=len(row["attempts"])
            for key,v in row["decision"]["changes"].items():
                count[key]+=int(v)
    require(seen and (not args.full or seen==boards.keys()),"未覆盖全部本品")
    print(json.dumps(dict(count,attention=attention),ensure_ascii=False))


if __name__=="__main__":
    main()
