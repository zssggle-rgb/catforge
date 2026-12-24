"""Audit unfiltered CS-01 receipts against sealed input layers, without the ranker."""
from collections import Counter
from typing import TypedDict


class Audit(TypedDict):
    sku: str
    direct: int
    held: int
    parameters: int
    usage: dict[str, int]
    core: dict[str, str]
    review: list[str]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _audiences(sku, key, profile, needs):
    result = set()
    tags = needs["questions"].get(key, {}).get("codes", {}).get("audiences", [])
    for slot, group in needs["products"][sku]["audiences"].items():
        raw = profile["audiences"].get(slot)
        for tag in set(tags).intersection(group["codes"]):
            quote = group["quotes"].get(tag)
            if raw and quote and any(quote in (raw.get(k) or "") for k in ("description", "title")):
                result.add((slot + "/" + tag, quote, raw["evidence_id"]))
    return result


def _evidence(profile, key, code):
    edge = profile["demand"][key]["response"]["edges"][code]
    expected = {}
    for ref in set(edge.get("anchors", ())).intersection(profile["points"][code]["basis"]):
        passage = profile["passages"].get(ref)
        if not passage:
            continue
        slot, _, suffix = ref.rpartition(".")
        src = profile["sources"].get(slot)
        if not src or not suffix or slot != passage["slot"] or src["kind"] != "selling_point":
            continue
        quote = passage["text"]
        if (passage["evidence_id"] != src["evidence_id"] or not quote.strip()
                or not any(quote in (src.get(k) or "") for k in ("description", "title"))):
            continue
        reasons = {h for h, item in profile["reasons"].items() if ref in item["refs"] and key in item["standards"]}
        expected[ref] = (src["evidence_id"], quote, reasons)
    return expected


def _parameters(point, profile, fields):
    specs = point["specifications"]
    expected = {profile["parameters"][p]["field"]: profile["parameters"][p]
                for p in profile["points"][point["code"]]["parameters"] if p in profile["parameters"]}
    require(len(specs) == len(expected) and {s["material"]["label"] for s in specs} == expected.keys(), "参数遗漏")
    for spec in specs:
        material = spec["material"]
        field = material["label"]
        origin = expected[field]
        require(material["evidence_id"] == origin["evidence_id"] and material["value"] == origin["raw"], "参数错款或改值")
        info = fields.get(field, {})
        require(all(spec["definition"].get(k) == info.get(k)
                    for k in ("label", "unit", "boundary", "meaning", "status")), "参数解释漂移")
        if info.get("status") != "已确认" or not info.get("label") or origin["raw"] in (None, "", "-"):
            require(spec["caution"], "未知配置被确认为有效")
    return any(s["caution"] for s in specs)


def check_strategy(strategy, profile, needs, fields, limits, scope=None) -> Audit:
    """Check both omissions and unsupported additions. A conservative hold is reviewable."""
    sku = profile["identity"]["sku"]
    require(strategy["product"]["sku"] == sku and strategy["product"]["model"] == profile["identity"]["model"]
            and profile["source_sha256"] == needs["products"][sku]["source_sha256"], "混款或混期")
    held = set(profile.get("held_links", {}))
    restricted = bool({"source_conflicts", "disagreement", "removed_support"}.intersection(limits))
    if scope is not None:
        require(scope["source"] == profile["source_sha256"] and scope["sku"] == sku, "审核范围混款")
        restricted = scope["closed"]
    expected = {(k, c) for k, d in profile["demand"].items()
                for c, edge in d.get("response", {}).get("edges", {}).items()
                if edge["role"] == "直接回应" and k.split("/")[-1] + "/" + c not in held}
    messages = strategy["messages"]
    require(len(messages) == len(strategy["reviews"]) == len(profile["points"])
            and {m["point"]["code"] for m in messages} == profile["points"].keys(), "卖点或审核记录遗漏")
    seen, usage, core, review = set(), Counter(), {}, []
    n_fields = 0
    for message, claim in zip(messages, strategy["reviews"], strict=True):
        point, routes = message["point"], message["routes"]
        code = point["code"]
        require(point["node"] == claim["point_node"] == sku + "/" + code
                and point["name"] == profile["points"][code]["name"], "审核对象错配")
        caution = _parameters(point, profile, fields)
        n_fields += len(point["specifications"])
        expected_quotes = {(p["evidence_id"], p["text"]) for k in profile["points"][code]["basis"]
                           if (p := profile["passages"].get(k)) and p["slot"] in profile["sources"]}
        require(expected_quotes == {(q["evidence_id"], q["excerpt"]) for q in point["quotes"]},
                "卖点原文遗漏或混入其他材料")
        if claim["suggestion"] or message["action"] == "lead":
            require(routes and routes[0]["use"] == "draft" and claim["suggestion"]
                    and claim["need_node"] == routes[0]["need_node"] and claim["audience_ids"]
                    and message["action"] in ("lead", "support"), "越权生成文案")
        for path in routes:
            key, use = path["need_node"], path["use"]
            local = path["need_number"] + "/" + code
            require(key == sku + "/" + path["need_number"] and (key, code) in expected
                    and (key, code) not in seen, "待核、错误或重复关系")
            seen.add((key, code))
            raw = profile["demand"][key]["need"]
            audiences = _audiences(sku, key, profile, needs)
            actual = {(a["local"], a["name"], ref) for a in path["audiences"] for ref in a["source_ids"]}
            require(not path["local_audiences"] and actual == audiences and len(actual) == len(path["audiences"]),
                    "跨题借用或丢失客群")
            require([s["name"] for s in path["scenes"]] == ([raw["scene"]] if raw.get("scene") else []),
                    "场景错配")
            anchors = {} if restricted else _evidence(profile, key, code)
            if scope:
                policy = scope["paths"].get(path["need_number"], {}).get(code, {})
                if code in scope["background"] or path["need_number"] in scope["background"]:
                    policy = {}
                anchors = {ref: (eid, excerpt, valid) for ref, (eid, excerpt, ids) in anchors.items()
                           if (valid := (ids & set(policy.get(ref, ()))) - set(scope["compare_only"]))}
            actual = {a["ref"]: (a["evidence_id"], a["excerpt"], set(a["reasons"])) for a in path["anchors"]}
            require(anchors == actual and len(actual) == len(path["anchors"]), "原文或购买理由归属错误")
            reasons = set().union(*(a[2] for a in anchors.values()))
            for benefit in path["benefits"]:
                require(benefit["code"] in reasons and code in benefit["point_codes"]
                        and benefit["benefit"] == profile["reasons"][benefit["code"]]["text"], "利益串题")
            require(use in ("analysis", "internal", "draft"), "用途未知")
            if use != "analysis":
                require(not caution and path["benefits"] and raw.get("scene") and anchors, "缺乏可验证证据")
            if use == "draft":
                require(audiences and path["benefits"] and not restricted, "无客群或冲突却生成传播候选")
                if path is routes[0]:
                    require(set(claim["audience_ids"]) == {a[0] for a in audiences}, "主张客群错配")
            if use == "analysis" and reasons and not caution and raw.get("scene"):
                review.append(local)
            if any(profile["reasons"][h]["role"] == "核心" for h in reasons):
                rank = ("analysis", "internal", "draft")
                core[code] = max(use, core.get(code, "analysis"), key=rank.index)
            usage[use] += 1
    require(seen == expected, "直接回应遗漏，请核对反证与原文")
    require(sum(m["action"] == "lead" for m in messages) == int(strategy["selection"] == "selected"),
            "首位审核状态不一致")
    return Audit(sku=sku, direct=len(seen), held=len(held), parameters=n_fields,
                 usage=dict(usage), core=core, review=review)


def check_plan(strategy, plan):
    """A campaign experiment needs the exact reviewed lead. A quote alone is insufficient."""
    require(strategy["product"]["sku"] == plan["watch"]["sku"] and strategy["version"] == plan["watch"]["version"],
            "经营建议混款或混版")
    use = plan.get("proof_use")
    if plan["action"] == "copy_test":
        require(use == "draft", "未经审核即试投")
    if use not in ("draft", "internal"):
        return
    proof = plan["proof"]
    matches = []
    for message in strategy["messages"]:
        for path in message["routes"]:
            if proof["point"] and (proof["point"] != message["point"]["code"] or proof["standard"] != path["need_node"]):
                continue
            if path["use"] != "analysis" and any(
                proof["code"] in a["reasons"] and a["evidence_id"] == proof["evidence_id"]
                and a["ref"] == proof["ref"] and a["excerpt"] == proof["quote"] for a in path["anchors"]
            ):
                matches.append((message, path))
    require(matches and proof["quote"] in plan["basis"], "经营依据跨段或跨题")
    if use == "internal":
        require(plan["action"] == "hold" and "不投放" in plan["verify"], "内部核验越界")
    else:
        require(any(m["action"] == "lead" and p == m["routes"][0] and p["use"] == "draft"
                    and p["benefits"][0]["code"] == proof["code"]
                    and m["proposed_angle"] == proof["benefit"] for m, p in matches), "首位利益错配")


def audit(snapshot, fields, basis, needs, root, skus, strategies) -> list[Audit]:
    """The caller supplies the original layers after checking their manifest hashes."""
    pack = snapshot.category_pack
    require(skus and len(set(skus)) == len(skus) and set(skus) == set(strategies), "验收名单不符")
    require(pack.edition == root["edition"] and basis["scope"] == needs["scope"] == root["scope"]
            and all(fields[k] == root["scope"][k] == getattr(snapshot.scope, k)
                    for k in ("project_id", "category_code")), "图版或字典范围不符")
    expected = {k: {name: d[name] for name in ("label", "meaning", "boundary", "status", "unit") if name in d}
                for k, d in fields["fields"].items()}
    require(snapshot.knowledge.parameters == expected, "绑定后字段字典丢失或变更")
    results = []
    for sku in skus:
        profile = basis["profiles"][sku]
        meta = root["products"][sku]
        strategy = strategies[sku]
        require(strategy["version"] == snapshot.version and profile["identity"]["sku"] == sku
                and profile["source_sha256"] == meta["source"], "机型或版本不一致")
        results.append(check_strategy(strategy, profile, needs, expected, meta["limits"], meta.get("evidence_scope")))
    snapshot.check_current()
    return results
