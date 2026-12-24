"""Reconstruct every value member from the sealed single-product records and semantic plan."""
from collections import Counter, defaultdict

from intake_check import require
from run import fingerprint


def _plan(plan, data):
    require(plan["scope"] == data["scope"] and (data.get("value_plan") is None or plan == data["value_plan"]),
            "价值方案跨范围或重放时变更")
    checked = set(plan["checked"])
    require(plan["checked"] == sorted(checked) and plan["changes"].keys() <= checked, "复核范围重复或越界")
    names = set()
    require(plan["decisions"].keys() == checked, "缺少逐项证据判定")
    for table in ("mapping", "changes", "decisions"):
        for labels in plan[table].values():
            require(isinstance(labels, list) and labels == sorted(set(labels))
                    and all(isinstance(v, str) and v.strip() and not v.isnumeric() for v in labels), "价值映射异常")
            names.update(labels)
    require(plan["values"] == sorted(names), "价值目录与映射不符")
    require(plan["goals"].keys() <= names and all(isinstance(n, str) and n.strip()
            for n in plan["goals"].values()), "共同目标未绑定局部依据")
    seed = data.get("value_seed") or {}
    for table in ("decisions", "goals"):
        for key, previous in seed.get(table, {}).items():
            require(plan[table].get(key) == previous, "小样已核语义被覆盖")
    return checked


def _product(data, result, sku, ledger, counts, checked, withdrawn):
    doc = data["docs"][sku]
    graph, scope, plan = data["needs"], data["scope"], result["plan"]
    identity = doc["identity"]
    require(identity == graph["products"][sku]["identity"] and sku == identity["sku"]
            and all(identity[k] == v for k, v in scope.items())
            and graph["products"][sku]["source_sha256"] == doc["source_sha256"] == result["sources"][sku],
            f"来源或机型错位 {sku}")
    g = doc["groups"]
    rows = g["links"]["value"]["rows"]
    points = g["product"]["value"]["points"]
    whole = g["reasons"]["value"]["whole"]
    for r, q in g["demand"]["value"]["directions"].items():
        key = sku + "/" + r
        item, actual = graph["questions"][key], result["questions"][key]
        row = rows[r]
        require(item["source"] == actual["source"] == q and item["links"] == row
                and row["standard"] == q["compare"], f"题目或本款标准被替换 {key}")
        valid = {}
        for s, edge in row["edges"].items():
            if edge["role"] == "直接回应":
                refs = set(edge["anchors"])
                require(s in points and refs & set(q["refs"]) and refs <= doc["passages"].keys(),
                        f"直接依据缺失或越界 {key}")
                valid[s] = edge["anchors"]
        require(row["state"] == ("有厂家依据" if valid else "未核实"), f"直接依据与状态冲突 {key}")
        state, names, reasons = "unverified", [], []
        if key in withdrawn:
            state, valid = "withdrawn", {}
        elif valid:
            state = "unmapped"
            counts["direct"] += 1
            reasons = sorted(h for h, value in whole.items() if r in value["standards"])
            require(item["whole"] == reasons, f"整机理由错位 {key}")
            standards = item["codes"]["standards"]
            require(all(key in graph["catalogue"]["standards"][c]["members"] for c in standards),
                    f"共同标准反查不符 {key}")
            default = fingerprint(standards if standards else [q["compare"]])
            evidence = sorted({points[s]["benefit"] for s in valid})
            proof = fingerprint([default, q["compare"], evidence])
            if proof in checked and default in plan["mapping"]:
                names = plan["changes"].get(proof, plan["mapping"][default])
                require(plan["decisions"][proof] == names and
                        (names != plan["mapping"][default]) == (proof in plan["changes"]), "局部复核记录错位")
                counts["corrected"] += int(proof in plan["changes"])
                counts["pending_goals"] += len(set(names) - plan["goals"].keys())
                names = sorted({plan["goals"][n] for n in names if n in plan["goals"]})
            else:
                counts["unchecked"] += 1
            if names:
                state = "candidate"
        require(actual["direct"] == valid and actual["whole"] == reasons
                and actual["status"] == state, f"撤回、待核或直接支撑错位 {key}")
        codes = []
        for name in names:
            code = "VD-" + fingerprint([scope["project_id"], scope["category_code"], name])[:20]
            require(result["drivers"][code]["name"] == name, f"价值编号与命名不符 {key}")
            ledger[code].add(key)
            codes.append(code)
        require(actual["codes"] == sorted(codes), f"价值归属错位 {key}")
        counts.update(questions=1, multi=int(len(codes) > 1))
        counts[state] += 1


def verify(result, data):
    """Check the evidence boundary and coverage, not market acceptance or actual buyer intent."""
    require(result["schema"] == "category-values-v1" and result["review_status"] == "candidate"
            and result["scope"] == data["scope"] == data["needs"]["scope"] == data["claims"]["scope"]
            and isinstance(result["confidence"], str) and result["confidence"].strip(), "范围或审核状态不符")
    require(data["skus"] and data["skus"] == sorted(result["sources"]), "机型范围遗漏或重复")
    checked = _plan(result["plan"], data)
    withdrawn = set(data.get("withdraw", ()))
    ledger = defaultdict(set)
    counts = Counter(skus=len(data["skus"]), drivers=len(result["drivers"]), questions=0, direct=0,
                     candidate=0, unverified=0, unmapped=0, withdrawn=0, unchecked=0, corrected=0,
                     single_sku=0, cross_brand=0)
    for sku in data["skus"]:
        _product(data, result, sku, ledger, counts, checked, withdrawn)
    require(counts["questions"] == len(result["questions"]) and counts["withdrawn"] == len(withdrawn)
            and result["drivers"].keys() == ledger.keys(), "购买问题、撤回项或价值目录有增减")
    for code, members in ledger.items():
        node = result["drivers"][code]
        skus = {k.rpartition("/")[0] for k in members}
        brands = {data["docs"][sku]["identity"]["brand"] for sku in skus}
        require(node["members"] == sorted(members) and node["skus"] == sorted(skus)
                and node["brands"] == sorted(brands), f"反向成员或品牌覆盖不符 {code}")
        counts.update(single_sku=int(len(skus) == 1), cross_brand=int(len(brands) > 1), members=len(members))
    return dict(counts)
