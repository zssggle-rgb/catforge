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
不要改动已有利益。R 保留原条件，跨技术路线提问。H 只修订购买目的。缺证时返回空数组。"""
VERIFY = """F 独立逐项复验。核对修订项和原文，利益、标准、购买目的必须是同一对象同一结果，
保留重要使用条件，不能把局部属性扩展到整体或把具体方案当选购门槛。拒绝重复添加已有购买目的。
确实补足该问题且有直接原文依据才通过，输出 {"checks":{"每个修订编号":"OK 或 HOLD 加原因"}}。"""
SUFFICIENCY = """独立检查每句购买目的。只允许使用该句给出的原文。能支持该句全部使用利益且重要条件没有被扩大时填 OK。
允许顾客愿望的定性概括，不要求试验或真实用户反馈。若只支持句子的一部分或作用对象、场景不符，填 HOLD 加原因。
只返回 {"checks":{"每个H编号":"OK 或 HOLD 加原因"}}。"""


def recheck_motives(book, src, profiles, forward, decision, resolved):
    """Where the reverse reader named extra supports, test the intersection in isolation."""
    _, _, pending, issues = resolved
    passages = src.passages()
    scoped = {}
    for h in pending:
        if h not in forward["motives"] or decision["checks"][h] != "OK":
            continue
        row = forward["motives"][h]
        common = sorted((set(row["points"]) & set(decision["support"][h])) - pending.keys())
        if common:
            refs = {r: passages[r][1] for s in common for r in profiles["points"][s]["basis"]}
            scoped[h] = dict(text=row["text"], points=common, quotes=refs)
    if not scoped:
        return {}

    def verify(result):
        checks = result["checks"]
        require(checks.keys() == scoped.keys() and all(text(v) == "OK" or v.startswith("HOLD")
                                                       for v in checks.values()), "独立检查缺项")
        return checks

    verdict = book.ask("scope", SUFFICIENCY, scoped, verify)
    for h, vote in verdict.items():
        if vote == "OK":
            forward["motives"][h]["points"] = scoped[h]["points"]
            del pending[h]
        # Keep a negative local judgement visible. Do not ask a writer to repeat it.
        issues.pop(h, None)
    return dict(input=scoped, checks=verdict)


def amendments(book, data, profiles, pending, issues):
    points, dirs = profiles["points"], profiles["directions"]
    eligible = {k: row for k, row in points.items() if k not in pending}
    passages = {k: quote for row in data["materials"].values() for k, quote in row["quotes"].items()}
    scope = {}
    for key, row in issues.items():
        refs = set(row["refs"])
        options = {}
        for s, p in eligible.items():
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
            item = scope[key]
            if sid:
                require(sid in item["options"], "不能引入范围外卖点")
                benefit, available = item["options"][sid]
            else:
                require(key.startswith(("M", "S")), "已有目的需要授权来源")
                available = item["refs"]
            if key in dirs and key not in pending:
                q, compare = dirs[key]["question"], dirs[key]["compare"]
            proposals[key] = dict(sid=sid, benefit=text(benefit), question=text(q), compare=text(compare),
                                  scene=dirs[key]["scene"] if key in dirs else text(scene, True),
                                  purpose=text(purpose), refs=ids(refs, available, True))
        return proposals

    proposals = book.ask("E", REPAIR, dict(issues=scope, quotes=excerpts), parse)
    if not proposals:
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
            if not key.startswith("R"):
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
    if book.scope_check:
        checks = check_boundaries(book, data, profiles, forward)
        audit["boundary"] = checks
        for k, status in checks.items():
            if status != "OK":
                decision["checks"][k] = status
    resolved = reconcile(profiles, forward, decision)
    _, _, pending, issues = resolved
    # Do not restore broader inferences. Keep the specific product claim and source.
    for k, status in audit.get("boundary", {}).items():
        if status != "OK":
            issues.pop(k, None)
    audit["issues"] = deepcopy(issues)
    try:
        audit["scope"] = recheck_motives(book, src, profiles, forward, decision, resolved)
        if issues:
            proposals, votes = amendments(book, data, profiles, pending, issues)
            audit.update(patches=proposals, votes=votes)
            apply_verified(profiles, forward, resolved, proposals, votes)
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
