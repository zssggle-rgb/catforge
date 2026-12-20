"""Link current comparable cohorts to supported consumer outcomes without reallocating sales."""

from typing import TypedDict

from intake_check import require
from run import fingerprint


class Field(TypedDict):
    segment: str
    driver: str
    name: str
    members: dict[str, list[str]]
    single_sku: bool


class QuestionLink(TypedDict):
    direct: dict[str, list[str]]
    whole: list[str]
    drivers: list[str]
    fields: list[str]
    status: str


def _field_id(scope, segment, driver):
    return "VF-" + fingerprint([scope["project_id"], scope["category_code"], segment, driver])[:20]


def generate(data, ask, workers):
    if "comparison" in data:
        from field_markets import generate as purpose_fields
        return purpose_fields(data, ask, workers)
    scope, values, markets = data["scope"], data["values"], data["markets"]
    members, drivers = markets["members"], values["drivers"]
    require(scope == values["scope"] == markets["scope"], "价值因素与市场的范围不一致")
    skus = set(data["skus"])
    require(skus <= members.keys(), "缺少语义机型对应的市场记录")
    products = {s: dict(segment=m["segment"], market_gap=m["reason"], questions=[], fields=[],
                        status="no_questions" if s in skus else "market_only")
                for s, m in members.items()}
    questions: dict[str, QuestionLink] = {}
    for key, question in sorted(values["questions"].items()):
        sku = key.rpartition("/")[0]
        require(sku in skus, f"购买问题不在本批语义范围 {key}")
        product = products[sku]
        product["questions"].append(key)
        product["status"] = "no_eligible_value" if product["segment"] else "no_segment"
        status = question["status"]
        if status == "candidate":
            require(question["direct"] and question["codes"], f"候选价值没有直接支撑 {key}")
            status = "linked" if product["segment"] else "no_segment"
        questions[key] = dict(direct={k: list(refs) for k, refs in question["direct"].items()},
                              whole=list(question["whole"]), drivers=list(question["codes"]),
                              fields=[], status=status)

    fields: dict[str, Field] = {}
    for driver, node in sorted(drivers.items()):
        for key in sorted(node["members"]):
            require(key in questions and driver in questions[key]["drivers"], f"价值支撑反查不符 {key}")
            sku = key.rpartition("/")[0]
            segment = members[sku]["segment"]
            if not segment:
                continue
            require(questions[key]["status"] == "linked", f"非候选条目误入战场 {key}")
            code = _field_id(scope, segment, driver)
            field = fields.setdefault(code, dict(segment=segment, driver=driver, name=node["name"],
                                                 members={}, single_sku=True))
            field["members"].setdefault(sku, []).append(key)
            questions[key]["fields"].append(code)
    for code, field in fields.items():
        field["single_sku"] = len(field["members"]) == 1
        for sku in field["members"]:
            products[sku]["fields"].append(code)
            products[sku]["status"] = "linked"
    for item in (*products.values(), *questions.values()):
        item["fields"].sort()
    return dict(schema="category-fields-v1", scope=scope, review_status="candidate",
                confidence="按近期细分市场与厂家材料中的消费者价值建立比较候选。单款保留，战场间机型可重叠。",
                fields=fields, products=products, questions=questions)
