"""Reconcile every candidate battlefield from question-side evidence and current cohorts."""

from collections import Counter, defaultdict

from intake_check import require
from run import fingerprint


def verify(result, data):
    if "comparison" in data:
        from field_audit import verify as check_purposes
        return check_purposes(result, data)
    scope, markets, values = data["scope"], data["markets"], data["values"]
    require(result["schema"] == "category-fields-v1" and result["review_status"] == "candidate"
            and result["scope"] == scope == markets["scope"] == values["scope"]
            and result["confidence"] and set(result) == {"schema", "scope", "review_status", "confidence",
                                                          "fields", "products", "questions"},
            "战场版本、范围或审核状态不符")
    members, drivers = markets["members"], values["drivers"]
    fields, questions, products = result["fields"], result["questions"], result["products"]
    skus = set(data["skus"])
    require(products.keys() == members.keys() and skus <= members.keys()
            and questions.keys() == values["questions"].keys(), "战场机型或问题范围有增减")
    by_sku, by_driver, by_product = defaultdict(list), defaultdict(list), defaultdict(set)
    expected = {}
    counts = Counter(fields=len(fields), questions=len(questions), linked=0, multi=0, single_sku=0,
                     unverified=0, withdrawn=0, unmapped=0, no_segment=0, market_only=0, linked_skus=0)
    for key, item in sorted(values["questions"].items()):
        sku = key.rpartition("/")[0]
        require(sku in skus, f"语义机型越界 {key}")
        by_sku[sku].append(key)
        segment = members[sku]["segment"]
        status, codes = item["status"], item["codes"]
        require(status in ("candidate", "unmapped", "unverified", "withdrawn")
                and (status == "candidate") == bool(codes)
                and (status in ("candidate", "unmapped")) == bool(item["direct"])
                and all(item["direct"].values()) and len(set(codes)) == len(codes),
                f"价值候选、支撑或待核状态不符 {key}")
        links = []
        for driver in codes:
            require(driver in drivers, f"价值因素不存在 {driver}")
            by_driver[driver].append(key)
            if not segment:
                continue
            code = "VF-" + fingerprint([scope["project_id"], scope["category_code"], segment, driver])[:20]
            entry = expected.setdefault(code, dict(segment=segment, driver=driver, name=drivers[driver]["name"],
                                                   members={}))
            entry["members"].setdefault(sku, []).append(key)
            links.append(code)
            by_product[sku].add(code)
        if codes:
            status = "linked" if links else "no_segment"
        require(questions[key] == dict(drivers=codes, status=status, fields=sorted(links),
                                       direct=item["direct"], whole=item["whole"]),
                f"购买问题、依据或战场反查错位 {key}")
        counts[status] += 1
        counts["multi"] += int(len(links) > 1)
    require(by_driver.keys() == drivers.keys() and all(drivers[d]["members"] == ks for d, ks in by_driver.items()),
            "价值因素和购买问题的双向关系不一致")
    require(fields.keys() == expected.keys(), "遗漏或新增市场与价值组合")
    for code, entry in expected.items():
        single = len(entry["members"]) == 1
        require(fields[code] == dict(entry, single_sku=single) and fields[code]["single_sku"] is single,
                f"战场成员、依据或单款标识异常 {code}")
        counts["single_sku"] += int(single)
    for sku, member in members.items():
        if sku not in skus:
            status = "market_only"
            counts["market_only"] += 1
        elif not by_sku[sku]:
            status = "no_questions"
        elif not member["segment"]:
            status = "no_segment"
        elif not by_product[sku]:
            status = "no_eligible_value"
        else:
            status = "linked"
            counts["linked_skus"] += 1
        require(products[sku] == dict(segment=member["segment"], market_gap=member["reason"], status=status,
                                      questions=by_sku[sku], fields=sorted(by_product[sku])),
                f"机型战场反查或未入场原因不符 {sku}")
    return dict(counts)
