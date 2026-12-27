"""Compile independent question and alignment reads. A model can point at a fact, never replace it."""
from collections import defaultdict
import re

from catforge_gtm.catalog import canonical_hash
from catforge_gtm.sku_brief import Brief, Entry, UNSAFE_DEMO, validate_entry, validate_rows
from ops.sku_plan import ADVICE, ALIGN, PLAN, REVIEW, SCOPE


def side(k):
    return k.split(".")[0]


def unique(seq):
    return list(dict.fromkeys(seq))


def wording(s):
    if isinstance(s, str):
        s = re.sub(r"P0(?![\d.])", "我品", s)
    if not isinstance(s, str) or re.search(r"P\d+|[<>\n|]|独有|唯一|碾压|零维护|优于|支付意愿|转单|用户更喜欢", s):
        return ""
    s = s.strip().replace("；", "。").replace("，而不是", "，无需").replace("砍掉", "减少")
    return s.replace("只讲", "单讲")


def compile_choices(identity, claims, notes, model):
    plan, matches, advice, repeated, review, outside = notes
    claims = {k:v for k,v in claims.items() if k not in outside}
    # A scope suggestion is never sufficient to veto an independently corroborated product benefit.
    exclude = set(review.get("排除", [])) - set(repeated.get("补强", []))
    own = {k for k, v in claims.items() if side(k) == "P0" and v[0] != "仅比较"}
    peers = sorted({side(k) for k in claims} - {"P0"})
    core = sorted(k for k in own if claims[k][0] == "核心")
    checks, related, rejected = {}, {}, []
    rows = []

    def label(k):
        return "、".join(claims[k][1][:2])

    def fact(k):
        return claims[k][2].rstrip("。").replace("；", "。")

    def evidence(keys):
        return [k for k in keys if isinstance(k, str) and k in claims and side(k) != "P0"]

    def emit(kind, title, text, action, refs):
        if not all((title, text, action)):
            return
        if re.search("燃气|泄漏|燃烧废气|有毒|安全隐患", title + text + action):
            if kind == "需求":
                title = f"{label(refs[0])}适用于哪些条件？"
            if kind == "激活":
                text = f"说明{label(refs[0])}的适用条件，区分检测、提示与自动执行。"
            action = f"查阅{label(refs[0])}的适用范围和检测记录，逐项确认可公开说明的效果。"
        if UNSAFE_DEMO.search(action):
            target = label(refs[0])
            action = f"核对“{target}”的说明书、检测报告和已有演示录像，确认触发条件、用户操作和效果边界。"
        item = Entry(kind=kind, title=title, judgment=text, action=action, refs=unique(refs))
        try:
            validate_entry(item, claims)
        except ValueError:
            rejected.append([kind, title])
            return
        rows.append(item)

    for k, topic in plan.get("逐项", {}).items():
        if k not in own or not isinstance(topic, list) or len(topic) != 5 or not isinstance(topic[2], list):
            continue
        q, name, proposed, trial, suggestion = topic
        if not all(wording(t) for t in (q, trial)):
            continue
        checks[k] = (wording(q), wording(name) or label(k), wording(trial), wording(suggestion))
        # Independent recall. An unmatched passage is usable for a separate question, not as an equivalent.
        checked = evidence(matches.get("对照", {}).get(k, []))
        related[k] = unique(r for r in evidence(proposed) if r in checked)

    priorities = [plan.get(k) for k in ("主推", "守住", "深挖", "加分")]
    alternate = repeated.get("主推")
    chosen = review.get("首选")
    candidates = {priorities[0], alternate}
    if (chosen in candidates and chosen in core and chosen in checks and related[chosen]
            and not set(related.get(priorities[0], [])).intersection(related.get(alternate, []))):
        priorities.insert(0, chosen)
    order = unique(k for k in priorities + core if k in checks and related[k])
    focus = [k for k in order if k in core]
    lead = focus[0] if focus else None
    guard = focus[1] if len(focus) > 1 else None
    deep = plan.get("深挖")
    if deep not in order:
        deep = guard or lead
    extra = plan.get("加分")
    additions = unique(r for r in evidence(plan.get("补强", [])) if r not in exclude)
    opportunities = {row[0]: row[1:] for row in matches.get("新意", [])
                     if isinstance(row, list) and len(row) == 3 and row[0] in claims and side(row[0]) in peers
                     and row[0] not in exclude}
    tradeoffs = advice.get("取舍", {})

    def priority(k):
        item = tradeoffs.get(k, [])
        return (wording(item[0]) if isinstance(item, list) and item else "") or checks[k][3]

    def by_peer(k):
        groups = defaultdict(list)
        for ref in related[k]:
            groups[side(ref)].append(ref)
        return groups

    def compare(keys):
        return "。".join(f"{side(r)}强调{fact(r)}" for r in keys) + "。"

    def specific(k, peer):
        return [r for r in related[k] if side(r) == peer]

    for peer in peers:
        feature = next((r for r in additions if side(r) == peer), None)
        target = next((k for k in order if feature in related[k]), None)
        if not target:
            target = next((k for k in order if specific(k, peer)), None)
        if not target:
            target = next((k for k in sorted(checks) if specific(k, peer)), None)
        if not target:
            continue
        rr = specific(target, peer)
        r = feature if feature in rr else rr[0]
        issue = feature or next((j for j in opportunities if side(j) == peer), None)
        detail = "。另需关注" + fact(issue) if issue and issue not in rr else ""
        learning = wording(opportunities[issue][1]) if issue in opportunities else ""
        emit("对手", label(r), f"我品强调{label(target)}。对手的承诺是{fact(r)}{detail}。",
             learning or checks[target][2],
             [target, r, issue] if issue else [target, r])

    # Give a different purchase barrier a place alongside the lead and the defended value.
    impact = unique([k for k in (guard, lead) if k] +
                    [k for k in focus if set(related[k]).intersection(additions)] + focus)
    used = set()
    for k in impact[:3]:
        groups = by_peer(k)
        first = min(groups, key=lambda p: (p in used, not set(groups[p]).intersection(additions),
                                           -len(groups[p])))
        used.add(first)
        rr = sorted(groups[first], key=lambda r: claims[r][0] != "核心")[:2]
        alternatives = "、".join(label(r) for r in rr)
        emit("风险", label(k), f"{first}以{alternatives}回应相近的选购顾虑。{priority(k)}", checks[k][2], [k, *rr])

    for k in order:
        rr = sorted([lst[0] for lst in by_peer(k).values()], key=lambda r: r not in additions)[:2]
        q, _, _, suggestion = checks[k]
        emit("需求", q, compare(rr), suggestion or priority(k), [k, *rr])

    if deep:
        visible = by_peer(deep)
        # Include additional comparison paths as named alternatives, without claiming equivalence.
        common_refs = {r for row in matches.get("共同", []) if len(row) == 3 and row[1] == deep
                       for r in evidence(row[2])}
        for r in evidence(matches.get("对照", {}).get(deep, [])):
            if side(r) not in visible and (r in additions or r in common_refs):
                visible[side(r)].append(r)
        for peer, rr in visible.items():
            refs = rr[:2]
            emit("体验", peer + " · " + "、".join(label(r) for r in refs),
                 "。".join(fact(r) for r in refs) + "。", checks[deep][2], [deep, *refs])

    for kind, k in (("主推", lead), ("守住", guard), ("加分", extra)):
        if k not in checks or kind == "加分" and k in (lead, guard):
            continue
        pitch, refs = priority(k), [k, *related[k][:2]]
        if kind == "主推" and chosen in candidates and chosen in core and (chosen == lead or
                set(related.get(chosen, ())).intersection(related[lead])):
            pitch = wording(review.get("主张")) or pitch
            refs += [chosen, *focus]
        emit(kind, label(k), f"{fact(k)}。", pitch, refs)
    for k in focus:
        for row in matches.get("共同", ()):
            if not isinstance(row, list) or len(row) != 3 or row[1] != k:
                continue
            rr = unique(r for r in evidence(row[2]) if r in related[k])
            if len({side(r) for r in rr}) < 2:
                continue
            # Do not accept the model's possibly stronger joint result; expose the comparison axis.
            selected = [lst[0] for lst in by_peer(k).values() if lst[0] in rr]
            if len(selected) < 2:
                continue
            if k in (guard, lead) and len(focus) > 2 and any(
                    r[1] not in (lead, guard) and r[1] in focus and
                    len({side(t) for t in evidence(r[2]) if t in related[r[1]]}) >= 2
                    for r in matches.get("共同", ()) if len(r) == 3):
                continue
            emit("门槛", label(k), "、".join(side(r) for r in selected) + "也在回应这一选购顾虑。"
                 + "例如" + side(selected[0]) + "强调" + fact(selected[0]) + "。",
                 checks[k][3] or priority(k), [k, *selected])
            break

    for k in unique([lead, deep]):
        if k not in checks:
            continue
        phrases = tradeoffs.get(k, [])
        question = (wording(phrases[1]) if len(phrases) == 2 else "") or checks[k][0]
        emit("激活", label(k), "导购可以先问“" + question + "”", checks[k][2], [k])

    for r in additions:
        next_step = wording(advice.get("借鉴", {}).get(r))
        if next_step:
            emit("补强", label(r), compare([r]), next_step, [r])

    paired = set()
    for i, pair in enumerate(advice.get("组合", [])):
        if i not in review.get("组合", []):
            continue
        if not isinstance(pair, list) or len(pair) != 3:
            continue
        a, b, action = pair
        if a not in checks or b not in checks or a == b or not {a, b}.intersection(focus):
            continue
        if frozenset((a, b)) in paired:
            continue
        paired.add(frozenset((a, b)))
        shared = set(related[a]) & set(related[b])
        title = label(a) + "与" + label(b)
        if shared:
            r = sorted(shared)[0]
            emit("组合", title, f"{side(r)}也以{label(r)}回应这两项顾虑。建议放在同一场景中比较。",
                 wording(action), [a, b, r])
    # A single buying reason can already connect a mechanism and its outcome.
    # Keep it intact rather than pairing unrelated features merely to fill the chapter.
    presented = {k for row in rows if row.kind == "组合" for k in row.refs}
    for k in unique([lead, deep, guard]):
        if k not in checks or k in presented or len(claims[k][3]) < 2:
            continue
        if sum(r.kind == "组合" for r in rows) >= 2:
            break
        refs = related[k]
        if not refs:
            continue
        peer = side(refs[0])
        rr = specific(k, peer)[:2]
        emit("组合", checks[k][1], f"{peer}可用{'、'.join(label(r) for r in rr)}回应。"
             + (checks[k][3] or priority(k)), checks[k][2], [k, *rr])
    validate_rows(rows, claims)
    return Brief(identity=identity, model=model, instructions=canonical_hash([PLAN, ALIGN, ADVICE, REVIEW, SCOPE]),
                 review=canonical_hash([notes, rejected]), rows=rows), rejected
