"""Reconstruct the prompts, disposition and per-entry actions from pinned evidence."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from operator import itemgetter
from pathlib import Path
import re

from check_operating_decisions import require
from check_operating_trends import validate
from check_portfolio_decisions import digest, distinct
from check_portfolio_input import audit_inputs
from check_purchase_study import records


METHOD = "portfolio-judgment-v1"
VALUE_METHOD = "portfolio-value-v2"


def _trend(data, field):
    if data is None:
        return None
    row = data[field]
    recent = row["market"]["recent"]
    return dict(prior=row["market"]["prior"], early=recent["early"], late=recent["late"],
                delta=row["points"], weekly=recent["weekly"],
                volume=[row["period"]["before"], row["period"]["after"]],
                price=data["prices"][-4:], sensitive=recent["sensitive"], disagreement=row["disagreement"])


def _facts(rows, row):
    group = row["facts"]
    scope = group["scope"]
    field = "revenue" if scope["goal"] == "销额" else "units"
    aliases = {sku: f"M{i}" for i, sku in enumerate(scope["roster"], 1)}
    reviews = distinct(row["reviews"], itemgetter("sku"))
    members, edges, values = {}, {}, {}
    for p in group["common"]["products"]:
        sku = p["sku"]
        r = reviews[sku]
        also = [rows[k]["facts"]["scope"]["channel"] for k in r["also"]]
        members[aliases[sku]] = dict(sku=sku, model=p["model"], check=r["kind"], also=also,
                                     trend=_trend(p["metrics"], field))
    picked = {(c["owner"], c["other"]): c["reasons"] for c in row["comparisons"]}
    for entry in group["entries"]:
        own = entry["sku"]
        for pair in entry["comparisons"]:
            other, external = pair["sku"], pair["role"] == "peer"
            why = picked.get((own, other), [])
            if not pair["joint"] or not (external or why):
                continue
            parts = {k: [pair[k]["early"], pair[k]["late"]] for k in ("other", "joint", "mix")}
            edges[f"E{len(edges)+1}"] = dict(owner=aliases[own], other=aliases.get(other, other),
                model=pair["model"], external=external, signal=pair["signal"], selection=why,
                share=parts["other"], joint=parts["joint"], mix=parts["mix"], gap=pair["gap"][-4:])
    selected = set(aliases) | {k[1] for k in picked}
    for p in row["materials"]:
        sku = p["sku"]
        if sku in selected:
            ids = {q["id"]: q["value"] for q in p["quotes"]}
            reasons = (p["profile"] or {}).get("reasons", [])
            benefits = [[r["benefit"], *(ids[k] for k in r["refs"])] for r in reasons
                        if r["refs"] and set(r["refs"]) <= ids.keys()]
            params = [[v["label"] or v["field"], v["value"]] for v in p["parameters"]]
            values[aliases.get(sku, sku)] = dict(model=p["model"], benefits=benefits, parameters=params)
    return dict(goal=scope["goal"], channel=scope["channel"], segment=scope["segment"], weeks=scope["weeks"],
                total=_trend(group["common"]["aggregate"], field), members=members, edges=edges, values=values)


def _verify_rounds(result, facts):
    calls = list(result["calls"])
    phases = []
    if facts["total"]:
        phases = [("initial", "initial", {}), ("challenge", "challenge", {})]
        if result["initial"] and result["challenge"]:
            phases.append(("decide", "plan", dict(initial=result["initial"], challenge=result["challenge"])))
            if result["plan"]:
                phases.append(("audit", "audit", dict(plan=result["plan"])))
    for phase, key, extra in phases:
        require(calls and calls[0]["phase"] == phase, "缺少独立轮次或顺序错误")
        request = dict(method=result["method"], phase=phase, facts=facts, **extra)
        require(calls[0]["input"] == digest(request), "模型输入、独立性或依据范围不符")
        call = calls.pop(0)
        if calls and calls[0]["phase"] == phase:
            require(call.get("invalid") and not call.get("unavailable"), "无响应不能伪造重试")
            request["invalid"] = call["invalid"]
            call = calls.pop(0)
            require(call["input"] == digest(request), "重试泄漏其他轮次信息")
        output = result[key]
        if output is None:
            require(call.get("unavailable") or call.get("invalid"), "缺少失败记录")
            continue
        raw = json.loads(re.sub(r"^`{3}(?:json)?\s*|\s*`{3}$", "", call["raw"].strip(), flags=re.I))
        if phase == "audit":
            require(type(raw["hold"]) is bool and set(raw["omit"]) <= result["plan"]["local"].keys(), "退回范围不符")
            raw["omit"] = list(dict.fromkeys(raw["omit"]))
            keys = ("hold", "omit", "note")
        else:
            who, edge = raw["focus"], raw["edge"]
            require(who in facts["members"] and raw["move"] in ("verify", "compare", "observe", "prepare"),
                    "主问题越界")
            if edge is not None:
                pair = facts["edges"].get(edge)
                require(pair and (pair["owner"] == who or not pair["external"] and pair["other"] == who),
                        "主对照不是所选成员的合法方向")
            require(edge or raw["move"] != "compare", "比较没有对象")
            require(facts["members"][who]["trend"] or raw["move"] in ("verify", "observe"), "无基线作确定判断")
            keys = ("focus", "edge", "move", "why", "action")
            if phase == "decide":
                require(raw["local"].keys() <= facts["members"].keys(), "给外部产品安排工作")
                keys += ("response", "switchWhen", "local")
            else:
                keys += ("risk",)
        if result["method"] == VALUE_METHOD:
            keys += ("effect",) if phase == "audit" else ("tradeoff", "refs")
        validate(output, {k: raw[k] for k in keys}, phase)
    require(not calls and all(result[k] is None for k in ("initial", "challenge", "plan", "audit")
                              if k not in {p[1] for p in phases}), "多余轮次或未审查决定")


def _reconcile(row, facts, record, stats, method=METHOD):
    result, answers = record["result"], record["answers"]
    require(result["method"] == method and result["scope"] == row["facts"]["scope"] and
            result["id"] == digest({k: v for k, v in result.items() if k != "id"}) and
            result["confidence"] == "conditional" and result["review_status"] == "internal", "决定来源不符")
    _verify_rounds(result, facts)
    audit, active = result["audit"], None
    if audit and not audit["hold"]:
        plan = result["plan"]
        active = dict(plan, local={k: v for k, v in plan["local"].items() if k not in audit["omit"]})
    status = "no-baseline" if not facts["total"] else "reviewed" if active else "held"
    require(result["active"] == active and result["status"] == status, "裁决越过独立审查")
    stats[status] += 1
    stats["calls"] += len(result["calls"])
    by_sku = distinct(answers, itemgetter("sku"))
    require(set(by_sku) == {e["sku"] for e in row["facts"]["entries"]}, "本品入口遗漏或越界")
    stats["entries"] += len(answers)
    stats["shared"] += len(answers) > 1 and bool(active)
    risks = [dict(sku=m["sku"], model=m["model"], delta=m["trend"]["delta"], also=m["also"])
             for m in facts["members"].values() if m["check"] == "check-decline"]
    p = active or {}
    focus = facts["members"].get(p.get("focus"), {})
    pair = facts["edges"].get(p.get("edge"), {})
    labels = {key: member["model"] for key, member in facts["members"].items()}
    labels.update({k: f"（{labels[e['owner']]} 与 {e['model']}）" for k, e in facts["edges"].items()})
    other = pair.get("model")
    def shares(trend):
        return [trend["early"], trend["late"]] if trend else None
    basis = dict(weeks=facts["weeks"][-4:], goal=facts["goal"], segment=facts["segment"],
                 total=shares(facts["total"]), focus=shares(focus.get("trend")), comparison=pair.get("share"))
    if pair and p["focus"] == pair["other"] and not pair["external"]:
        owner = facts["members"][pair["owner"]]
        other = owner["model"]
        basis["comparison"] = shares(owner["trend"])
    for sku, answer in by_sku.items():
        label = next(k for k, v in facts["members"].items() if v["sku"] == sku)
        expected = dict(channel=facts["channel"], sku=sku, id=result["id"], status=status,
                        focus=focus.get("sku"), model=focus.get("model"), comparison=other, labels=labels,
                        basis=basis, review=audit["note"] if audit else None,
                        task=p.get("local", {}).get(label), risks=risks)
        expected.update({k: p.get(k) for k in ("move", "why", "action", "response", "switchWhen")})
        if method == VALUE_METHOD:
            expected.update(method=method, tradeoff=p.get("tradeoff"))
        validate(answer, expected, "单款分工或共同动作")


def audit_judgments(inputs, agenda, results):
    agenda = list(agenda)
    require(agenda, "缺少共同输入")
    audit_inputs(inputs, agenda, agenda[0]["facts"]["scope"]["goal"])
    rows = {r["facts"]["key"]: r for r in agenda}
    left = distinct(agenda, itemgetter("key"))
    stats = Counter()
    for item in results:
        key = item["result"]["input"]
        require(key in left, "未授权、重复或过期的共同输入")
        row = left.pop(key)
        _reconcile(row, _facts(rows, row), item, stats)
    require(not left, "缺少组合裁决")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", nargs=2, required=True)
    parser.add_argument("--agenda", nargs=2, required=True)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()
    for path, pin in (args.inputs, args.agenda):
        require(sha256(Path(path).read_bytes()).hexdigest() == pin, "封存输入摘要错误")
    print(json.dumps(audit_judgments((r["data"] for r in records(Path(args.inputs[0]))),
                                   records(Path(args.agenda[0])), records(args.results))))


if __name__ == "__main__":
    main()
