"""Budgeted SKU analysis. Keep old batch contracts on their original execution path."""
from copy import deepcopy

from analysis import require
from compact_calls import Incomplete, VERSION
from compact_projection import assemble, reconcile
from compact_readings import Direction, Point, ids, packet, readings, text
from compact_review import Motive, check_boundaries, synthesize, review
from sku_chain import facts

REPAIR = """E 只局部修复指定争议。每个输入编号填 [] 或以下一行。不能推断真实偏好或额外效果。
输出 {"patch":{"每个争议编号":["已有S编号或空","顾客利益","购买问题","定性比较标准","必要条件","完整购买目的",["证据片段编号"]]}}。
用给出的范围内原话。与已有利益完全对应时引用该 S 及它的依据，否则仅对确实漏掉的新利益填空编号。
若有 uncovered 且未被已有利益覆盖，可用空 S，仅凭 uncovered 中本款卖点正文补出独立顾客利益。定位、人群、荣誉不能证明能力。
不要改动已有利益。R 保留原条件，跨技术路线提问。H 只修订购买目的。缺证时返回空数组。"""
VERIFY = """F 独立逐项复验。核对修订项和原文，利益、标准、购买目的必须是同一对象同一结果，
保留重要使用条件，不能把局部属性扩展到整体或把具体方案当选购门槛。拒绝重复添加已有购买目的。
确实补足该问题且有直接原文依据才通过，输出 {"checks":{"每个修订编号":"OK 或 HOLD 加原因"}}。"""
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


def detect_gaps(src, profiles, resolved):
    """A double omission has no disputed edge to trigger the normal repair path."""
    edges, held, pending, issues = resolved
    direct = {r for (r, _), item in edges.items() if item["role"] == "直接回应"}
    disputed = {pair.split("/")[0] for pair in held}
    cited = {k for p in profiles["points"].values() for k in p["basis"]}
    bodies = seller_bodies(src)
    for r, q in profiles["directions"].items():
        if r in direct or r in pending or r in disputed or r in issues:
            continue
        refs = [k for k in q["refs"] if k in bodies]
        if refs:
            issues[r] = dict(text=q["question"], refs=refs, uncovered=sorted(set(refs) - cited),
                             excluded=[s for k, s in edges if k == r])


def amendments(book, data, profiles, pending, issues):
    points, dirs = profiles["points"], profiles["directions"]
    eligible = {k: row for k, row in points.items() if k not in pending}
    passages = {k: quote for row in data["materials"].values() for k, quote in row["quotes"].items()}
    scope = {}
    for key, row in issues.items():
        refs = set(row["refs"])
        options = {}
        for s, p in eligible.items():
            if s in row.get("excluded", []):
                continue
            shared = refs.intersection(p["basis"])
            if shared:
                options[s] = [p["benefit"], sorted(shared)]
        scope[key] = dict(**row, original=dirs.get(key), options=options)
    excerpts = {r: passages[r] for item in scope.values() for r in item["refs"]}

    def parse(result):
        proposals = {}
        require(result["patch"].keys() == issues.keys(), "缺少争议项")
        for key, row in result["patch"].items():
            if not row:
                continue
            sid, benefit, q, compare, scene, purpose, refs = row
            if all(v == "" for v in (sid, benefit, q, compare, scene, purpose)):
                # An empty recommendation with copied citations is still an abstention.
                continue
            item = scope[key]
            if sid:
                require(sid in item["options"], "不能引入范围外卖点")
                benefit, available = item["options"][sid]
            else:
                available = item["refs"] if key.startswith(("M", "S")) else item.get("uncovered", [])
                require(available, "已有目的需要授权来源")
            if key in dirs and key not in pending:
                q, compare = dirs[key]["question"], dirs[key]["compare"]
            proposals[key] = dict(sid=sid, benefit=text(benefit), question=text(q), compare=text(compare),
                                  scene=dirs[key]["scene"] if key in dirs else text(scene, True),
                                  purpose=text(purpose), refs=ids(refs, available, True))
        return proposals

    proposals = book.ask("E", REPAIR, dict(issues=scope, quotes=excerpts), parse)
    if not proposals or book.scope_check:
        return proposals, {}

    def verify(result):
        checks = result["checks"]
        require(checks.keys() == proposals.keys() and all(text(v) == "OK" or v.startswith("HOLD")
                                                        for v in checks.values()), "复核缺项")
        return checks

    decisions = book.ask("F", VERIFY, dict(patch=proposals, quotes=excerpts,
                                          original={k: issues[k] for k in proposals}), verify)
    return proposals, decisions


def apply_verified(profiles, forward, resolved, proposals, decisions):
    edges, held, pending, issues = resolved
    points, dirs = profiles["points"], profiles["directions"]
    motives = forward["motives"]
    for key, patch in proposals.items():
        if decisions.get(key) != "OK":
            continue
        sid = patch["sid"]
        refs = patch["refs"]
        if not sid:
            sid = f"S{len(points) + 1}"
            points[sid] = Point(name=patch["benefit"], benefit=patch["benefit"], basis=refs, lead=[],
                                technology=[], function=[], performance=[], parameters=[], unverified_fields=[])
        if key.startswith("H"):
            motives[key] = Motive(text=patch["purpose"], role=motives[key]["role"], points=[sid])
            del pending[key]
        else:
            r = key if key.startswith("R") else f"R{len(dirs) + 1}"
            if r in pending or r not in dirs:
                dirs[r] = Direction(question=patch["question"], compare=patch["compare"], scene=patch["scene"],
                                    task="", concern=patch["benefit"], audience=[], refs=refs)
                pending.pop(r, None)
            edges[r, sid] = dict(role="直接回应", anchors=refs, origin="定向复验")
            held.pop(r + "/" + sid, None)
            if not key.startswith("R") or not patch["sid"]:
                motives[f"H{len(motives) + 1}"] = Motive(text=patch["purpose"], role="重要", points=[sid])
        del issues[key]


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
    detect_gaps(src, profiles, resolved)
    _, _, pending, issues = resolved
    for r in decision["omitted_checks"]:
        # The writer cannot supply the reviewer's missing vote.
        issues.pop(r, None)
    audit["issues"] = deepcopy(issues)
    proposals, votes = {}, {}
    try:
        audit["scope"] = recheck_motives(book, src, profiles, forward, decision, resolved)
        if issues:
            proposals, votes = amendments(book, data, profiles, pending, issues)
    except Incomplete as err:
        audit["repair_unavailable"] = str(err)
    if book.scope_check:
        checks, votes = check_boundaries(book, data, profiles, forward, proposals)
        audit["boundary"] = checks
        for k, status in checks.items():
            if status != "OK":
                pending[k] = status
                issues.pop(k, None)
                if k in votes:
                    votes[k] = "HOLD 原判断未通过范围核验"
    audit.update(patches=proposals, votes=votes)
    apply_verified(profiles, forward, resolved, proposals, votes)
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
