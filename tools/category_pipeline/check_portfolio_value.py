"""Cross-check the neutral business view and isolated blind reviews using validated captures."""
import argparse
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from operator import itemgetter
import json
from pathlib import Path
import re

from check_operating_decisions import require
from check_operating_trends import validate
from check_portfolio_decisions import digest, distinct
from check_operating_portfolio import index_cases
from check_portfolio_evidence import audit_evidence, _catalogue
from check_portfolio_input import audit_inputs
from check_portfolio_judgment import _facts, _reconcile, VALUE_METHOD

EFFECTS = {"changes", "context", "market", "thin"}
GROUNDS = {
    "比较对象或口径需要区分",
    "发生先后不足以支持归因",
    "同类替代品限制了差异化判断",
    "证据不支持因果或溢价结论",
    "执行条件超出资料范围",
    "价值没有影响具体工作",
    "市场事实足以支持当前安排",
    "产品依据支持有限的分工或比较",
}


def value_view(facts, catalogue):
    """Use only selectable directions; do not infer permission from the inventory."""
    aliases = {v["sku"]: k for k, v in facts["members"].items()}
    values = facts["values"].copy()
    products = distinct(catalogue["products"], itemgetter("sku"))
    for d in catalogue["directions"]:
        if not d["edge"]:
            continue
        require(d["edge"] in facts["edges"], "无效比较方向")
        for side in ("owner", "other"):
            sku = d[side]
            p = products[sku]
            recent = [[w[side][k] for k in ("units", "price", "share")] for w in d["weekly"][-4:]]
            params = [[v["label"] or v["field"], v["value"], v.get("boundary")] for v in p["parameters"]]
            quotes = {q["id"]: q["value"] for q in p["quotes"]}
            reasons = []
            for r in p["reasons"]:
                prompts = [u["criterion"] or u["question"] for u in r["uses"]]
                reasons.append([r["id"], r["role"], r["benefit"], list(dict.fromkeys(filter(bool, prompts))),
                                [quotes[k] for k in r["refs"]]])
            values[aliases.get(sku, sku)] = dict(model=p["model"], recent=recent, parameters=params, reasons=reasons)
    return dict(facts, values=values)


def check_review(facts, plan, record):
    if not facts["total"] or not plan:
        require(record == dict(input=record["input"], skipped=True), "无决定时不得生成审查")
        return "skipped"
    require(record.get("source") == digest(plan) and 1 <= len(record["calls"]) <= 2, "审查来源错误")
    request = dict(method=VALUE_METHOD, phase="audit", facts=facts, plan=plan)
    for idx, call in enumerate(record["calls"]):
        require(call["input"] == digest(request), "盲审依据或隔离不符")
        try:
            raw = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", call["raw"].strip()))
        except json.JSONDecodeError:
            request["invalid"] = "请只输出JSON"
            continue
        if not (isinstance(raw, dict) and raw.get("effect") in EFFECTS and type(raw.get("hold")) is bool
                and isinstance(raw.get("omit"), list) and all(k in plan["local"] for k in raw["omit"])
                and raw.get("note") in GROUNDS):
            request["invalid"] = "按要求返回 effect、hold、omit 和原样选取的 note，omit 只能列局部分工键"
            continue
        require(idx+1 == len(record["calls"]), "有效答复后不得重投")
        raw["omit"] = list(dict.fromkeys(raw["omit"]))
        validate(record["verdict"], {k: raw[k] for k in ("hold", "omit", "note", "effect")})
        return raw["effect"]
    raise ValueError("审查未完成")


def views(inputs, agenda, judgments, evidence):
    audit_evidence(inputs, agenda, judgments, evidence)
    captures = {e["input"]: e["catalogue"] for e in evidence}
    rows = {x["facts"]["key"]: x for x in agenda}
    return {x["key"]: value_view(_facts(rows, x), captures[x["key"]]) for x in agenda}


def pinned(path, pin):
    data = Path(path).read_bytes()
    require(sha256(data).hexdigest() == pin, "输入版本不符")
    return list(map(json.loads, data.splitlines()))


def _weekly(row, field):
    """Reproduce JS two-decimal presentation only for the hashed request."""
    def number(n):
        return int(n) if int(n) == n else float(n)

    def ratio(a, b):
        if not b:
            return None
        return number(Decimal.from_float(float(a)/float(b)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))

    for side in ("owner", "other"):
        obs = row[side]
        obs.update(units=number(obs["units"]), price=ratio(obs["revenue"], obs["units"]),
                   share=ratio(100*float(obs[field]), row["market"]))


def fresh_views(inputs, agenda):
    """New decisions must be verifiable without access to earlier answers."""
    goal = agenda[0]["facts"]["scope"]["goal"]
    audit_inputs(inputs, agenda, goal)
    groups = index_cases(inputs, goal)
    rows = distinct(agenda, lambda x: x["facts"]["key"])
    axes = {id(p): d["decision_inputs"].get("axes") or {} for d in inputs for p in d["decision_inputs"]["panels"]}
    for key, row in rows.items():
        group = groups[key]
        names = {own: axes[id(panel)] for own, (_, panel, _) in group.items()}
        facts = _facts(rows, row)
        catalogue = _catalogue(row, facts, group, names)
        for direction in catalogue["directions"]:
            for w in direction["weekly"]:
                _weekly(w, "revenue" if goal == "销额" else "units")
        yield row, value_view(facts, catalogue)


def check_links(facts, plan):
    if not plan:
        return
    refs, tradeoff = plan["refs"], plan["tradeoff"]
    require(isinstance(refs, list) and (isinstance(tradeoff, str) and len(tradeoff.strip()) >= 2
            if refs else tradeoff is None), "价值判断与引用不匹配")
    pair = facts["edges"].get(plan["edge"], {})
    actors = {plan["focus"], pair.get("owner"), pair.get("other")}
    for ref in refs:
        require(isinstance(ref, list) and len(ref) == 2 and all(isinstance(k, str) for k in ref), "引用无效")
        reasons = facts["values"].get(ref[0], {}).get("reasons", [])
        require(any(r[0] == ref[1] and r[4] for r in reasons), "理由不属于实际产品或缺原文")
    require(not refs or any(k in actors for k, _ in refs), "与主对照无关")


def audit_value(inputs, agenda, records):
    answers = distinct(records, lambda r: r["result"]["input"])
    stats = Counter()
    for row, facts in fresh_views(inputs, agenda):
        record = answers.pop(row["key"], None)
        require(record is not None, "缺少新决定")
        _reconcile(row, facts, record, stats, VALUE_METHOD)
        result = record["result"]
        for stage in ("initial", "challenge", "plan"):
            check_links(facts, result[stage])
        review = result["audit"]
        if review:
            require(review["note"] in GROUNDS and review["effect"] in EFFECTS, "非法审查依据")
            stats[review["effect"]] += 1
            stats["omitted"] += len(review["omit"])
    require(not answers, "多余决定")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "agenda"):
        parser.add_argument("--"+name, nargs=2, required=True)
    for name in ("judgments", "evidence"):
        parser.add_argument("--"+name, nargs=2)
    parser.add_argument("--controls", nargs=2)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--reviews", type=Path)
    mode.add_argument("--results", type=Path)
    args = parser.parse_args()
    inputs = [x["data"] for x in pinned(*args.inputs)]
    agenda = pinned(*args.agenda)
    if args.results:
        require(not (args.judgments or args.evidence or args.controls), "新答验收不读旧答")
        print(json.dumps(audit_value(inputs, agenda, map(json.loads, args.results.read_bytes().splitlines()))))
        return
    require(args.judgments and args.evidence, "盲审需封存版本")
    old = pinned(*args.judgments)
    facts = views(inputs, agenda, old, pinned(*args.evidence))
    cases = pinned(*args.controls) if args.controls else old
    stats = Counter()
    for case, record in zip(cases, map(json.loads, args.reviews.read_bytes().splitlines()), strict=True):
        source = case["result"]
        require(record["input"] == source["input"], "答复错配")
        stats[check_review(facts[source["input"]], source["plan"], record)] += 1
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
