"""Independent reconciliation with pinned source answers, not the displayed recommendations."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re

from check_operating_decisions import require
from check_operating_judgment import inspect_case
from check_operating_portfolio import audit_portfolios
from check_operating_trends import validate


METHOD = "portfolio-decision-v1"


def digest(data):
    return sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def distinct(items, key):
    indexed = {}
    for item in items:
        code = key(item)
        require(code and code not in indexed, "重复或空标识")
        indexed[code] = item
    return indexed


def split_plan(text, channels):
    """Recover headings directly from the sealed plan. Never infer from the next channel."""
    current = channels[0] if len(channels) == 1 else None
    out = []
    for fragment in re.findall(r"[^，,；;。\n]*[，,；;。\n]|[^，,；;。\n]+$", text):
        s = fragment.lstrip()
        if not s:
            continue
        matches = [c for c in channels if c in s]
        explicit = len(matches) == 1 and s.startswith(matches[0])
        if matches:
            current = matches[0] if explicit else None
        if not out or explicit or current != out[-1]["channel"] or out[-1]["text"].rstrip().endswith(("。", ";", "；")) or out[-1]["text"].endswith("\n"):
            out.append(dict(channel=current, text=s))
        else:
            out[-1]["text"] += fragment
    require(out, "原答为空")
    return out


def decode(raw, payload):
    a = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
    if "proposals" in payload:
        owners = {p["owner"]: p["plan"] for p in payload["proposals"]}
        verdict = a["verdict"]
        if verdict not in ("compatible", "exclusive", "tension", "unknown") or not a["reason"].strip():
            return None
        disputed = verdict in ("exclusive", "tension")
        if disputed and len(a["resource"].strip()) < 2 or not disputed and a["resource"] is not None:
            return None
        quotes = [dict(owner=x["owner"], quote=x["quote"]) for x in a["quotes"]]
        if disputed and len({x["owner"] for x in quotes}) < 2 or not disputed and quotes:
            return None
        if all(len(x["quote"].strip()) >= 2 and x["quote"] in owners[x["owner"]] for x in quotes):
            return dict(verdict=verdict, quotes=quotes, reason=a["reason"], resource=a["resource"])
        return None
    main = a["primary"]
    if main is not None and main not in payload["peers"]:
        return None
    parts = sorted(a["parts"], key=lambda x: x["part"])
    result = []
    for i, (p, src) in enumerate(zip(parts, payload["parts"], strict=True), 1):
        mode, quote, sku = p["mode"], p["quote"], p["sku"]
        if type(p["part"]) is not int or p["part"] != i or len(quote.strip()) < 2 or quote not in src["text"]:
            return None
        if mode in ("replace", "promote"):
            if sku not in payload["roster"]:
                return None
        elif sku is not None or mode not in ("preserve", "local", "unknown"):
            return None
        result.append(dict(part=i, channel=src["channel"], mode=mode, sku=sku, quote=quote, original=src["text"]))
    return dict(parts=result, primary=main)


def read_review(receipts, phase, scope, payload):
    key = digest([METHOD, phase, scope, payload])
    require(key in receipts, "审查来源缺失或错版")
    record = receipts.pop(key)
    require(record["phase"] == phase and isinstance(record["attempts"], list)
            and 1 <= len(record["attempts"]) <= 2, "回执类型错误")
    for raw in record["attempts"]:
        try:
            value = decode(raw, payload)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if value:
            return key, value
    return key, None


def reconcile(rows, audit):
    """An incompatible model label alone cannot veto two local proposals."""
    active = [r for r in rows if r["state"] != "held" and r["actions"]]
    if not any(r["actions"] for r in rows):
        return "unavailable"
    if len(rows) == 1:
        return "single-entry"
    if any(set(r["areas"]) & {"unread", "unscoped"} for r in rows) or any(
            p["mode"] == "unknown" for r in active for p in r["actions"]):
        return "review"
    if sum(bool(r["actions"]) for r in rows) < 2:
        return "single-proposal"
    if not audit or audit["verdict"] == "unknown":
        return "review"
    if len(active) < 2:
        return "partial"
    claims = [(r["owner"], a) for r in active for a in r["actions"] if a["mode"] != "local"]
    clashes = [(l, r) for l, r in combinations(claims, 2)
               if l[0] != r[0] and l[1]["sku"] != r[1]["sku"]]
    if audit["verdict"] == "compatible":
        return "review" if clashes else "compatible"
    def witnessed(k, a):
        return any(q["owner"] == k and (q["quote"] in a["original"] or a["quote"] in q["quote"])
                   for q in audit["quotes"])

    matched = [pair for pair in clashes if all(witnessed(k, a) for k, a in pair)]
    if not matched:
        return "review"
    if audit["verdict"] == "exclusive" and any(a["mode"] == "replace" for pair in matched for _, a in pair):
        return "conflict"
    return "tension"


def verify_proposal(entry, group, board, d, reading, payload):
    key, view = reading
    channel = group["scope"]["channel"]
    lead = board["evidence"][d["final"]["lead"]]
    here = lead["channel"] == channel
    source = board["evidence"].get(d["final"]["source"])
    linked = source is not None and source["channel"] == channel
    flags = d["audit"]["flags"]
    held = "default-unconfirmed" in flags
    separable = source and not linked and d["audit"]["scope"] == d["final"]["source"]
    state = ("separate-draft" if separable else "held") if held else "original"
    main = view["primary"] if view and here else None
    parts = view["parts"] if view else []
    cited = [board["evidence"][ref] for ref in d["final"]["basis"]]
    unscoped = [p["text"] for p in payload["parts"] if p["channel"] is None]
    alerts = {"unread": not view, "unscoped": unscoped,
              "no-baseline": not entry["comparable"], "primary-reference": main and not any(
                  e["sku"] == main and e.get("channel") in (None, channel) for e in cited),
              "dependency": linked and flags, "no-statement": not any(p["channel"] == channel for p in parts)}
    signals = [dict(sku=x["sku"], signal=x["signal"]) for x in entry["comparisons"]
               if x["joint"] and x["signal"] in ("both_up", "relative_pressure", "relative_gain", "scope_conflict")]
    product = next(p for p in group["common"]["products"] if p["sku"] == entry["sku"])
    metric = "revenue" if group["scope"]["goal"] == "销额" else "units"
    m = (product["metrics"] or {}).get(metric)
    return dict(owner=entry["sku"], decisionId=d["decisionId"], evidence=entry["evidence"], reading=key,
                issue=d["final"]["issue"] if here else None, lead=lead["sku"] if here else None, primary=main,
                condition=d["final"]["condition"] if linked else None, trigger=d["final"]["switchWhen"] if here else None,
                state=state, actions=[p for p in parts if p["channel"] == channel],
                unscoped=unscoped, areas=[k for k, marked in alerts.items() if marked], signals=signals,
                change=m["points"] if m else None, sensitive=m["market"]["recent"]["sensitive"] if m else None)


def verify(groups, boards, answers, receipts, decisions):
    """One output for each shared scope, with no implied authorisation."""
    cases = distinct(boards, lambda b: b["scope"]["sku"])
    replies = distinct(answers, lambda a: a["sku"])
    reviews = distinct(receipts, lambda r: r["id"])
    results = distinct(decisions, lambda r: r["group"])
    require(cases.keys() == replies.keys(), "缺少原答")
    readings, mapped = {}, set()
    expected = {(sku, panel["channel"]) for sku, b in cases.items() for panel in b["trends"]["channels"]}
    counts, alerts = Counter(), Counter()
    for g in groups:
        scope, key = g["scope"], g["key"]
        require(key in results, "遗漏或重复组合")
        r = results.pop(key)
        channel = scope["channel"]
        proposals, plans = [], []
        for entry in g["entries"]:
            owner = entry["sku"]
            require((owner, channel) in expected - mapped, "未授权或重复的原答渠道")
            mapped.add((owner, channel))
            b, d = cases[owner], replies[owner]["decision"]
            require(d["method"] == "action-review-v9" and b["scope"] == d["scope"] and b["key"] == d["key"]
                    and all(scope[k] == v for k, v in d["scope"].items() if k != "sku"), "跨版本原答")
            if owner not in readings:
                inspect_case(b, replies[owner])
                names = b["products"]
                channels = sorted(t["channel"] for t in b["trends"]["channels"])
                roster = {s: names[s] for s in scope["roster"]}
                peers = {s: names[s] for s in sorted(names.keys() - roster.keys())}
                parts = split_plan(d["final"]["defaultPlan"], channels)
                payload = dict(owner=owner, channels=channels, roster=roster, peers=peers,
                               issue=d["final"]["issue"], parts=parts)
                readings[owner] = read_review(reviews, "read", d["decisionId"], payload), payload
            reading, payload = readings[owner]
            require(payload["roster"] == {p["sku"]: p["model"] for p in g["common"]["products"]}, "同门不符")
            texts = [p["text"] for p in payload["parts"] if p["channel"] == channel]
            if texts:
                plans.append(dict(owner=owner, model=payload["roster"][owner], plan="\n".join(texts)))
            p = verify_proposal(entry, g, b, d, reading, payload)
            alerts.update(p["areas"])
            proposals.append(p)
        aid, audit = None, None
        if len(plans) > 1:
            aid, audit = read_review(reviews, "audit", key, dict(channel=channel, goal=scope["goal"], proposals=plans))
        status = reconcile(proposals, audit)
        counts[status] += 1
        refs = [(r, a) for r in proposals for a in r["actions"]]
        slots = dict(commitments=[], local=[], deferred=[], reviewShared=status in ("review", "conflict", "tension"))
        for row, action in refs:
            slot = "local" if action["mode"] == "local" else "commitments"
            if row["state"] == "held" or action["mode"] == "unknown":
                slot = "deferred"
            slots[slot].append(dict(owner=row["owner"], part=action["part"]))
        record = dict(method=METHOD, group=key, scope=scope, review_status="internal", confidence="conditional",
                      proposals=proposals, audit=aid, blind=audit, status=status, shared=slots)
        validate(r, dict(**record, id=digest(record)), "组合决定")
    require(expected == mapped and not results and not reviews, "多余记录或未覆盖渠道")
    return dict(entries=len(mapped), subjects=len(readings), statuses=counts, alerts=alerts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    fields = ("inputs", "groups", "boards", "answers", "receipts")
    for field in fields:
        parser.add_argument("--"+field, nargs=2, metavar=("PATH", "SHA256"), required=True)
    parser.add_argument("--decisions", type=Path, required=True)
    args = parser.parse_args()
    source = {}
    for field in fields:
        path, pin = getattr(args, field)
        content = Path(path).read_bytes()
        require(sha256(content).hexdigest() == pin, "来源摘要不符 "+field)
        source[field] = list(map(json.loads, content.splitlines()))
    audit_portfolios([x["data"] for x in source.pop("inputs")], source["groups"])
    print(json.dumps(verify(**source, decisions=map(json.loads, args.decisions.read_bytes().splitlines()))))


if __name__ == "__main__":
    main()
