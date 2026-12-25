"""Budgeted SKU analysis. Keep old batch contracts on their original execution path."""
from copy import deepcopy

from analysis import require
from compact_calls import Incomplete, VERSION
from compact_projection import assemble, reconcile
from compact_readings import packet, readings, text
from compact_review import check_boundaries, check_evidence, synthesize, review
from sku_chain import facts

SUFFICIENCY = """独立检查每句购买目的。只用该句的 quotes 就能支持全部使用利益且重要条件没有被扩大时填 OK。
仅当 quotes 能支持部分，且 supplement 各项分别必要、直接补足同一目的其余部分，合起来足以支撑原句，才填 EXTEND。
同栏、相关或重复不等于互补。允许定性概括，不要求实测。仍有缺口或对象、场景不符填 HOLD 加原因。
只返回 {"checks":{"每个H编号":"OK 或 EXTEND 或 HOLD 加原因"}}。"""


def seller_bodies(src):
    return {f"{slot}.{i}" for slot, row in src.source["source_slots"].items()
            if row["kind"] == "selling_point" and slot not in src.source["unknown"]
            for i, anchor in enumerate(src.source["origins"][slot]["anchors"], 1) if anchor[0] == "description"}


def recheck_motives(book, src, profiles, forward, decision, resolved):
    """An extension needs new source text and an explicit independent vote."""
    _, _, pending, issues = resolved
    passages = src.passages()
    bodies = seller_bodies(src)
    scoped = {}
    for h in pending:
        if h not in forward["motives"] or decision["checks"][h] != "OK":
            continue
        row = forward["motives"][h]
        common = sorted((set(row["points"]) & set(decision["support"][h])) - pending.keys())
        if common:
            refs = {r: passages[r][1] for s in common for r in profiles["points"][s]["basis"]}
            extra = {}
            for s in sorted(set(decision["support"][h]) - set(common) - pending.keys()):
                basis = profiles["points"][s]["basis"]
                if bodies.intersection(basis) - refs.keys():
                    extra[s] = {k: passages[k][1] for k in basis}
            scoped[h] = dict(text=row["text"], points=common, quotes=refs, supplement=extra)
    if not scoped:
        return {}

    def verify(result):
        checks = result["checks"]
        require(checks.keys() == scoped.keys() and all(text(v) == "OK" or v.startswith("HOLD") or
                (v == "EXTEND" and scoped[h]["supplement"]) for h, v in checks.items()), "独立检查缺项")
        return checks

    verdict = book.ask("scope", SUFFICIENCY, scoped, verify)
    for h, vote in verdict.items():
        if vote in ("OK", "EXTEND"):
            extra = list(scoped[h]["supplement"]) if vote == "EXTEND" else []
            forward["motives"][h]["points"] = scoped[h]["points"] + extra
            del pending[h]
        # Keep a negative local judgement visible. Do not ask a writer to repeat it.
        issues.pop(h, None)
    return dict(input=scoped, checks=verdict)


def evidence_options(src, profiles, original, resolved):
    """Find exact co-citations, never infer equivalence from the column or shared hardware."""
    edges, held, pending, _ = resolved
    bodies = seller_bodies(src)
    direct = {r for (r, _), item in edges.items() if item["role"] == "直接回应"}
    options, gaps = {}, {}
    for r, q in profiles["directions"].items():
        if r in pending:
            continue
        if r not in direct:
            gaps[r] = [q["question"], original[r]["compare"], q["compare"]]
        cited = bodies.intersection(q["refs"])
        for s, p in profiles["points"].items():
            edge = edges.get((r, s))
            if s in pending or (r in direct and (not edge or edge["role"] != "直接回应")):
                continue
            fields = p["function"] + p["performance"] + p["technology"]
            extra = cited.intersection(fields) - set(p["basis"])
            if not extra:
                continue
            pair = r + "/" + s
            agreed = bool(edge and edge["role"] == "直接回应") or held.get(pair) == ["直接回应"] * 2
            options[pair] = dict(anchors=sorted(extra | cited.intersection(p["basis"])), agreed=agreed)
    return options, gaps


def apply_checks(resolved, audit):
    """Only verified, mutually nominated pairs can become direct graph relations."""
    edges, held, pending, _ = resolved
    for r in audit["drift"]:
        pending[r] = "HOLD 综合标准改变了原购买问题的关注点"
    for pair, option in audit["options"].items():
        r, s = pair.split("/")
        if r in pending or s in pending:
            continue
        vote = audit["votes"].get(pair)
        if vote == "OK" and option["agreed"]:
            prior = edges.get((r, s), {}).get("anchors", [])
            edges[r, s] = dict(role="直接回应", anchors=sorted(set(prior + option["anchors"])), origin="定向复验")
            held.pop(pair, None)
        elif vote in ("OK", "DETAIL"):
            audit["details"][pair] = option["anchors"]


def generate(src, book, policy):
    data = packet(src)
    omitted = policy.get("test_view", {}).get("omit", {}).get(src.source["identity"]["sku"], [])
    for key in omitted:
        require(key in data["materials"] or key in src.source["parameters"], "未找到待撤证据")
        data["materials"].pop(key, None)
        data["parameters"].pop(key, None)
    profiles = readings(book, data, policy.get("slice_chars", 12000))
    original_questions = deepcopy(profiles["directions"])
    forward = synthesize(book, data, profiles)
    for key, standard in forward["criteria"].items():
        profiles["directions"][key]["compare"] = standard
    decision = review(book, data, profiles, forward)
    original = dict(profiles=profiles, forward=forward, review=decision, original_questions=original_questions)
    audit = deepcopy(original)
    audit["omitted"] = omitted
    resolved = reconcile(profiles, forward, decision)
    audit["issues"] = deepcopy(resolved[3])
    audit.update(options={}, votes={}, details={}, conflicts=[], drift=[])
    try:
        audit["scope"] = recheck_motives(book, src, profiles, forward, decision, resolved)
    except Incomplete as err:
        audit["repair_unavailable"] = str(err)
    if book.scope_check:
        audit["boundary"] = check_boundaries(book, data, profiles, forward)
        pending = resolved[2]
        pending.update({k: v for k, v in audit["boundary"].items() if v != "OK"})
        for h, motive in forward["motives"].items():
            if pending.keys() & set(motive["points"]):
                pending.setdefault(h, "HOLD 必要利益未通过对象审核")
        options, gaps = evidence_options(src, profiles, original_questions, resolved)
        audit["options"] = options
        if options or gaps:
            try:
                votes, drift, conflicts = check_evidence(book, data, profiles, gaps, options)
                audit.update(votes=votes, drift=drift, conflicts=conflicts)
                apply_checks(resolved, audit)
            except Incomplete as err:
                audit["repair_unavailable"] = str(err)
    return assemble(src, profiles, forward, decision, resolved, audit)


def build_compact(raw, book, expected, policy):
    src = facts(raw, lambda name, fn: fn(None))
    require(expected is None or expected == src.checksum, "原始证据与登记版本不符")
    try:
        result = generate(src, book, policy)
    except Incomplete as err:
        result = dict(identity=raw.identity, review_status="candidate", state="review",
                      groups={"facts": dict(value=src.source, sha256=src.checksum)},
                      blocked="compact", reason=str(err))
    return dict(result, pipeline=VERSION, test_view=policy.get("test_view"))
