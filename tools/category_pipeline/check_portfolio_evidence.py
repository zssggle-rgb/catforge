"""Independently reconcile the private catalogue and the actual frozen request views."""
import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from operator import itemgetter
from pathlib import Path

from check_operating_decisions import require
from check_operating_portfolio import index_cases
from check_operating_trends import validate
from check_portfolio_decisions import digest, distinct
from check_portfolio_judgment import METHOD, _facts, audit_judgments


def _text(value):
    return value if isinstance(value, str) and value.strip() not in ("", "-") else None


def _uses(product, names, code, fields):
    sources = {s["evidence_id"]: s for s in product["sources"] if s["kind"] == "claim"}
    result = []
    for u in product["purchase"]["reasons"][code]["uses"]:
        refs = sorted(set(u["evidence"]))
        links = [link for k in refs for link in sources[k]["links"]
                 if link["standard"] == u["standard"] and code in link["reasons"]]
        axes = sorted({a for link in links for a in link.get("axes", [])})
        params = {f for link in links for f in link.get("parameters", [])}
        result.append(dict(standard=u["standard"], refs=refs, fields=sorted(params & fields),
                           drivers=[dict(id=k, name=_text(names.get(k))) for k in axes],
                           **{k: _text(u.get(k)) for k in ("question", "task", "scene", "criterion")}))
    return result


def _product(book, copies):
    def consensus(values):
        first, *rest = values
        return first if all(x == first for x in rest) else None

    def field(name):
        return consensus([p["purchase"].get(name) for p, _ in copies]) if reasons else None

    # The agenda and linkage of every quote were independently checked against all
    # input copies by audit_judgments. Rebuild the omitted context from raw SKUs.
    params = book["parameters"]
    fields = {v["field"] for v in params}
    quotes = {r["id"]: r for r in book["quotes"]}
    used, reasons = {}, []
    for r in (book["profile"] or {}).get("reasons", []):
        if not (_text(r["benefit"]) and r["refs"] and set(r["refs"]) <= quotes.keys()):
            continue
        for key in r["refs"]:
            used[key] = quotes[key]
        paths = consensus([_uses(p, names, r["id"], fields) for p, names in copies])
        reasons.append(dict(id=r["id"], role=r["role"], benefit=r["benefit"], refs=r["refs"], uses=paths or []))
    return dict(sku=book["sku"], model=book["model"], position=_text(field("position")),
                positionRefs=field("position_refs") or [], audience=field("audience"), headings=field("headings"),
                parameters=params, quotes=list(used.values()), reasons=reasons)


def _observations(panel, scope, a, b):
    column = "revenue" if scope["goal"] == "销额" else "units"
    for i, week in enumerate(scope["weeks"]):
        market = Decimal(str(panel["totals"][i][column]))

        def observation(sku):
            cell = panel["series"][sku][i]
            qty, revenue = (Decimal(str(cell[k])) for k in ("units", "revenue"))
            return dict(units=qty, revenue=revenue, price=revenue/qty if qty else None,
                        share=100*Decimal(str(cell[column]))/market if market else None)

        left, right = observation(a), observation(b)
        gap = None if None in (left["price"], right["price"]) else left["price"] - right["price"]
        yield dict(week=week, market=market, owner=left, other=right, ownerMinusOther=gap)


def _catalogue(row, facts, cases, names):
    scope = row["facts"]["scope"]
    products, directions = {}, []
    library = distinct(row["materials"], itemgetter("sku"))
    aliases = {(facts["members"][e["owner"]]["sku"],
                e["other"] if e["external"] else facts["members"][e["other"]]["sku"]): key
               for key, e in facts["edges"].items()}
    eligible = [(entry["sku"], c["sku"], c["signal"]) for entry in row["facts"]["entries"]
                for c in entry["comparisons"] if c["joint"]]
    for a, b, signal in sorted(eligible, key=lambda pair: aliases.get(pair[:2], "~")):
        key = aliases.get((a, b))
        _, panel, authorised = cases[a]
        require(b in authorised and {a, b} <= set(panel["included"]), "比较超出该入口")
        for sku in (a, b):
            if sku not in products:
                copies = [(ps[sku], names[own]) for own, (_, _, ps) in cases.items() if sku in ps]
                products[sku] = _product(library[sku], copies)
        directions.append(dict(edge=key, owner=a, other=b, signal=signal, source=panel["evidence_sha256"],
                               bilateral=all(products[s]["reasons"] for s in (a, b)),
                               weekly=list(_observations(panel, scope, a, b))))
    return dict(method="portfolio-evidence-v1", input=row["key"], channel=scope["channel"], goal=scope["goal"],
                segment=scope["segment"], confidence="conditional", review_status="internal",
                directions=directions, products=list(products.values()))


def _projection(p):
    index = {q["id"]: i for i, q in enumerate(p["quotes"])}

    def refs(item):
        return [index[k] for k in item["refs"]]

    reasons = []
    for r in p["reasons"]:
        uses = [dict(quotes=refs(u), drivers=[d["name"] or d["id"] for d in u["drivers"]],
                     **{k: u[k] for k in ("question", "task", "scene", "criterion", "fields")}) for u in r["uses"]]
        reasons.append(dict(id=r["id"], role=r["role"], benefit=r["benefit"], quotes=refs(r), uses=uses))
    return dict(model=p["model"], sku=p["sku"], position=p["position"], audience=list((p["audience"] or {}).values()),
                headingsForReview=list((p["headings"] or {}).values()), reasons=reasons,
                quotes=[q["value"] for q in p["quotes"]],
                parameters=[{k: v for k, v in q.items() if k != "id"} for q in p["parameters"]])


def _requests(row, facts, result, actual, stats):
    catalogue = actual["catalogue"]
    directions = distinct((d for d in catalogue["directions"] if d["edge"]), itemgetter("edge"))
    stats["available"] += len(catalogue["directions"])
    stats["bilateral_available"] += sum(d["bilateral"] for d in catalogue["directions"])
    products = distinct(catalogue["products"], itemgetter("sku"))
    for key, d in directions.items():
        edge = facts["edges"][key]
        if edge["external"]:
            stats["external"] += 1
            stats["old_external"] += bool(facts["values"].get(edge["other"], {}).get("benefits"))
            stats["bilateral_external"] += d["bilateral"]
    proposed = {p["edge"] for p in (result["initial"], result["challenge"]) if p and p["edge"]}
    plan = result["plan"]
    if plan and plan["edge"]:
        key = plan["edge"]
        edge = facts["edges"][key]
        stats["decisions"] += 1
        stats["changed_direction"] += key not in proposed
        stats["old_bilateral"] += all(facts["values"].get(edge[k], {}).get("benefits") for k in ("owner", "other"))
        stats["bilateral"] += directions[key]["bilateral"]
    previous = None
    for call, receipt in zip(result["calls"], actual["requests"], strict=True):
        phase = call["phase"]
        require(set(receipt) == {"phase", "input", "evidence"} and phase == receipt["phase"], "轮次错位")
        if phase in ("initial", "challenge"):
            require(receipt["evidence"] is None and call["input"] == receipt["input"], "提前暴露选择")
        else:
            audit = phase == "audit"
            keys = ([plan["edge"]] if plan["edge"] else []) if audit else sorted(proposed)
            chosen = [{k: v for k, v in directions[key].items() if k != "source"} for key in keys]
            skus = dict.fromkeys(s for pair in chosen for s in (pair["owner"], pair["other"]))
            expected = dict(directions=chosen, products=[_projection(products[k]) for k in skus])
            validate(receipt["evidence"], expected, "模型比较依据")
            values = {k: v for k, v in facts["values"].items() if facts["members"].get(k, {}).get("sku", k) not in skus}
            view = dict(facts, values=values, comparison=receipt["evidence"])
            req = dict(method=METHOD, phase=phase, facts=view)
            if audit:
                req.update(plan=plan)
            else:
                req.update(initial=result["initial"], challenge=result["challenge"])
            if previous and previous["phase"] == phase:
                req.update(invalid=previous["invalid"])
            require(digest(req) == receipt["input"], "对照未进入真实请求或混入其他信息")
        previous = call


def audit_evidence(inputs, agenda, judgments, captures):
    """Verify the frozen selection and report evidence coverage, never new model quality."""
    inputs, agenda, judgments = list(inputs), list(agenda), list(judgments)
    audit_judgments(inputs, agenda, judgments)
    groups = index_cases(inputs, agenda[0]["facts"]["scope"]["goal"])
    rows = {r["facts"]["key"]: r for r in agenda}
    axes = {id(p): d["decision_inputs"].get("axes") or {} for d in inputs for p in d["decision_inputs"]["panels"]}
    results = {r["result"]["input"]: r["result"] for r in judgments}
    remaining = distinct(captures, itemgetter("input"))
    stats = Counter()
    for row in agenda:
        key = row["facts"]["key"]
        group = groups[key]
        names = {own: axes[id(panel)] for own, (_, panel, _) in group.items()}
        result = results[row["key"]]
        actual = remaining.pop(row["key"], None)
        require(actual and set(actual) == {"mode", "input", "source", "requests", "catalogue"} and
                actual["mode"] == "frozen-evidence" and actual["source"] == result["id"], "缺少对应原答")
        facts = _facts(rows, row)
        validate(actual["catalogue"], _catalogue(row, facts, group, names), "证据目录")
        _requests(row, facts, result, actual, stats)
        stats["groups"] += 1
    require(not remaining, "多余批次")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("inputs", "agenda", "judgments"):
        parser.add_argument("--"+arg, nargs=2, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()

    def pinned(pair):
        raw = Path(pair[0]).read_bytes()
        require(sha256(raw).hexdigest() == pair[1], "封存版本不符")
        return [json.loads(line) for line in raw.splitlines()]

    stats = audit_evidence([x["data"] for x in pinned(args.inputs)], pinned(args.agenda),
                           pinned(args.judgments), map(json.loads, args.evidence.read_bytes().splitlines()))
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
