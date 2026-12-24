"""Independently verify the blind input, round separation and scope of the final decision."""
import argparse
from collections import defaultdict
import json
from operator import itemgetter
import re

from check_operating_decisions import require
from check_operating_portfolio import index_cases, values
from check_operating_trends import column, validate
from check_portfolio_choice import disposition, review_scope, review_sealed
from check_portfolio_decisions import digest, distinct
from check_portfolio_questions import audit_questions
from check_portfolio_value import pinned
from review_portfolio_questions import review_plan


METHOD = "portfolio-choice-v3"


def series(panel, sku, field):
    if sku not in panel["included"] or panel["comparable"] < 2:
        return None
    rows = panel["series"][sku]
    periods = [(0, 4), (4, 6), (6, 8)] + [(n, n+1) for n in range(4, 8)]
    out = []
    for start, end in periods:
        market = sum(column(panel["totals"], field)[start:end])
        basis = sum(values(rows, field)[start:end])
        n = sum(values(rows, "units")[start:end])
        amt = sum(values(rows, "revenue")[start:end])
        out.append([basis, 100*basis/market if market else None, amt/n if n else None])
    return out


def check_packet(facts, cases, candidate, book):
    scope = candidate["scope"]
    field = "revenue" if scope["goal"] == "销额" else "units"
    first = cases[min(cases)][1]
    keys = {s: f"M{i}" for i, s in enumerate(scope["roster"], 1)}
    owners = {s: first for s in keys}
    external = list(dict.fromkeys(d["other"] for d in book["directions"] if d["source"] == "peer"))
    for i, sku in enumerate(external, 1):
        keys[sku] = f"P{i}"
        receipt = next(d["receipt"] for d in book["directions"] if d["other"] == sku)
        owners[sku] = cases[receipt][1]
    issues = distinct(candidate["issues"], itemgetter("sku"))
    members = {}
    for q in book["questions"]:
        v = issues[q["sku"]]
        members[keys[q["sku"]]] = dict(kind=v["kind"], basis=v["basis"],
                                        position=(v["trend"] or {}).get("position"),
                                        changes=q["changes"], externalGains=q["externalGains"],
                                        alternatives=q["alternatives"])
    edges = {d["id"]: dict(owner=keys[d["owner"]], other=keys[d["other"]],
                           **{k: d[k] for k in ("source", "access", "roles", "gap", "joint")})
             for d in book["directions"]}
    products, axes, names = {}, defaultdict(dict), {}
    for p in candidate["products"]:
        sku = p["sku"]
        if sku not in keys:
            continue
        k = keys[sku]
        quotes = {x["id"]: x["value"] for x in p["quotes"]}
        products[k] = dict(model=p["model"], series=series(owners[sku], sku, field),
                           params=[[z.get("label") or z["field"], z["value"], z.get("boundary")]
                                   for z in p["parameters"]],
                           reasons=[[z["id"], z["benefit"], [quotes[t] for t in z["refs"]]] for z in p["reasons"]])
        for link in p["links"]:
            names.setdefault(link["id"], link["name"])
            axes[link["id"]][k+"."+link["reason"]] = k
    shared = [[names[a], list(items)] for a, items in axes.items() if len(set(items.values())) > 1]
    validate(facts, dict(goal=scope["goal"], channel=scope["channel"], segment=scope["segment"],
                         weeks=scope["weeks"], market=column(first["totals"], field),
                         aggregate=book["aggregate"], members=members, edges=edges, products=products,
                         shared=shared), "盲测输入")
    return {k: sku for sku, k in keys.items()}


def _optional_sections(expected, facts, retried):
    """Recompute local omissions from the raw ruling, without trusting the recorded list."""
    def text(x):
        return isinstance(x, str) and len(x.strip()) >= 2 and len(x.encode("utf-16-le")) <= 800 and not re.search(r"[<>\r\n]", x)

    def supported(ref):
        return (isinstance(ref, list) and len(ref) == 2 and all(isinstance(v, str) for v in ref)
                and any(t[0] == ref[1] for t in facts["products"].get(ref[0], {}).get("reasons", [])))

    missing = []
    pair = facts["edges"].get(expected["edge"], {})
    parties = {expected["focus"], pair.get("owner"), pair.get("other")}
    refs, trade = expected["refs"], expected["tradeoff"]
    valid = isinstance(refs, list) and all(map(supported, refs)) and (
        text(trade) and any(s in parties for s, _ in refs) if refs else trade is None)
    if not valid:
        missing.append("tradeoff")
        expected.update(tradeoff=None, refs=[])
    work, use = expected["work"], expected["use"]
    if not (work is None and use is None or text(work) and text(use)):
        missing.append("work")
        expected.update(work=None, use=None)
    rule = expected["switchWhen"]
    if rule is not None:
        rule = rule if isinstance(rule, dict) else {}
        key = rule.get("member")
        metrics = ["volume", "share", "price"]
        data = facts["products"][key]["series"] if isinstance(key, str) and key in facts["members"] else None
        if not (data and rule.get("metric") in metrics and data[-1][metrics.index(rule["metric"])] is not None
                and rule.get("direction") in ("up", "down") and text(rule.get("effect"))):
            missing.append("switchWhen")
            expected["switchWhen"] = None
        else:
            expected["switchWhen"] = {k: rule[k] for k in ("member", "metric", "direction", "effect")}
    if missing:
        require(retried, "未经格式复核撤回附项")
        expected["withheld"] = missing


def check_rounds(result, facts):
    """Re-derive each request hash with only the evidence allowed for that round."""
    seen = iter(result["calls"])
    def read(phase, **extra):
        req = dict(method=METHOD, phase=phase, facts=facts, **extra)
        for attempt in range(2):
            receipt = next(seen, None)
            require(receipt and receipt["phase"] == phase and receipt["input"] == digest(req), "阶段隔离或来源不符")
            if receipt.get("unavailable"):
                return None
            if "invalid" not in receipt:
                raw = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", receipt["raw"].strip())
                return json.loads(raw)
            req["invalid"] = receipt["invalid"]
        return None

    first = read("initial") if facts["aggregate"] else None
    other = read("challenge") if facts["aggregate"] else None
    final = read("decide", initial=result["initial"], challenge=result["challenge"]) if first and other else None
    audit = read("audit", plan=result["plan"]) if final else None
    require(next(seen, None) is None, "存在额外表决")
    for key, original in [("initial", first), ("challenge", other), ("plan", final), ("audit", audit)]:
        obj = result[key]
        if original is None:
            require(obj is None, "缺少原始答复")
            continue
        require(obj is not None, "有效答复被丢弃")
        if key == "audit":
            validate(obj, dict(hold=original["hold"], omit=list(dict.fromkeys(original["omit"])),
                               note=original["note"]))
            continue
        expected = {k: original[k] for k in ("focus", "edge", "decision", "why", "defer")}
        expected.update(tradeoff=original.get("tradeoff"), refs=original.get("refs", []))
        if key == "plan":
            expected.update(response=original["response"], work=original.get("work"), use=original.get("use"),
                            switchWhen=original.get("switchWhen"))
            _optional_sections(expected, facts, any(c["phase"] == "decide" and "invalid" in c
                                                    for c in result["calls"]))
        else:
            expected["risk"] = original["risk"]
        validate(obj, expected, key)
        require(obj["focus"] in facts["members"] and facts["products"][obj["focus"]]["series"], "焦点不可比")
        edge = facts["edges"].get(obj["edge"])
        parties = {obj["focus"]}
        if obj["edge"] is not None:
            require(edge and obj["focus"] in (edge["owner"], edge["other"]), "主对照不符")
            parties.update((edge["owner"], edge["other"]))
        for s, reason in obj["refs"]:
            require(any(t[0] == reason and t[2] for t in facts["products"][s]["reasons"]), "理由无出处")
        require(bool(obj["refs"]) == bool(obj["tradeoff"]) and
                (not obj["refs"] or any(s in parties for s, _ in obj["refs"])), "依据范围错误")
    active = disposition(result["plan"], audit["omit"], audit["hold"]) if audit else None
    validate(result["active"], active, "撤回")
    if active:
        require(bool(active["work"]) == bool(active["use"]), "附属工作缺少用途")
    return active


def audit_batch(inputs, agenda, candidates, books, packets, records):
    goal = agenda[0]["facts"]["scope"]["goal"]
    audit_questions(inputs, agenda, candidates, books, goal)
    groups = index_cases(inputs, goal)
    data = distinct(candidates, itemgetter("input"))
    queue = distinct(books, itemgetter("input"))
    tasks = distinct(packets, itemgetter("key"))
    output = distinct(records, lambda a: a["result"]["input"])
    require(data.keys() == tasks.keys() == output.keys(), "盲测范围缺失或多余")
    for row in agenda:
        key = row["key"]
        facts = tasks[key]["facts"]
        candidates_here, book = data[key], queue[key]
        keys = check_packet(facts, groups[row["facts"]["key"]], candidates_here, book)
        record = output[key]
        result = record["result"]
        require(result["method"] == METHOD and result["scope"] == book["scope"] and
                result["packet"] == digest(facts) and result["id"] == digest({k: v for k, v in result.items()
                if k != "id"}), "版本或摘要不符")
        active = check_rounds(result, facts)
        status = "no-baseline" if not book["aggregate"] else "reviewed" if active else "held"
        require(result["status"] == status, "状态不符")
        pair = facts["edges"].get(active["edge"]) if active else None
        require(pair == result["pair"] and result["otherModel"] ==
                (facts["products"][pair["other"]]["model"] if pair else None), "对照错位")
        answers = distinct(record["answers"], itemgetter("sku"))
        require(set(answers) == {e["sku"] for e in row["facts"]["entries"]}, "读回遗漏")
        for answer in answers.values():
            require(answer.get("withheld") == (active or {}).get("withheld"), "单项待核状态不符")
            require(answer["id"] == result["id"] and answer["status"] == status and
                    answer["focus"] == (keys[active["focus"]] if active else None), "读回范围错误")
            for k in ("decision", "why", "defer", "tradeoff", "response", "work", "use", "switchWhen"):
                require(answer[k] == (active[k] if active else None), "读回内容变化")
            if pair:
                sign = 1 if active["focus"] == pair["owner"] else -1
                other = pair["other"] if sign == 1 else pair["owner"]
                require(answer["comparison"] == facts["products"][other]["model"] and
                        answer["gaps"] == [v*sign if v is not None else None for v in pair["gap"]], "价差错位")
        legacy = None
        if active:
            legacy = dict(active, refs=[[keys[s], v] for s, v in active["refs"]])
        review = review_plan(book, candidates_here, legacy)
        findings = review_scope(book, candidates_here, review, legacy)
        yield dict(input=key, status=status, original=result["id"], findings=findings,
                   monitor=active and active["switchWhen"], wording=review["wording"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["gate", "blind"])
    for name in ("inputs", "agenda", "candidates", "questions", "results", "evidence"):
        parser.add_argument("--"+name, nargs=2, required=True)
    args = parser.parse_args()
    inputs = [a["data"] for a in pinned(*args.inputs)]
    shared = [inputs, pinned(*args.agenda), pinned(*args.candidates), pinned(*args.questions)]
    results, evidence = pinned(*args.results), pinned(*args.evidence)
    rows = review_sealed(*shared, results, evidence) if args.mode == "gate" else list(
        audit_batch(*shared, evidence, results))
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
