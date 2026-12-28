"""One checked comparison profile per category. Never infer a use from a model name."""
import json
import re
from pathlib import Path
from typing import TypedDict, NotRequired

from intake import require


class Rules(TypedDict):
    adapter: str
    use: str
    form: str
    focus: str
    common: str
    checks: str
    unit: str
    scale: float
    adjacent: NotRequired[dict[str, str]]
    substitutes: NotRequired[dict[str, str]]
    labels: NotRequired[dict[str, str]]


def validate(rule: Rules):
    require(isinstance(rule, dict) and Rules.__required_keys__ <= rule.keys() <= Rules.__annotations__.keys()
            and rule["adapter"] in ("fixed", "ac", "tv", "washer", "freezer", "hood")
            and all(isinstance(rule[k], str) and rule[k].strip() for k in ("use","form","focus","common","unit"))
            and isinstance(rule["checks"], str) and type(rule["scale"]) in (int, float)
            and 1 <= rule["scale"] <= 2, "品类竞品配置不完整")
    require(all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) for key in [rule["form"],
                *rule["focus"].split(), *rule["common"].split(), *rule["checks"].split()]), "比较字段不合法")
    for name in ("substitutes", "labels", "adjacent"):
        table = rule.get(name, {})
        require(isinstance(table, dict) and all(isinstance(x, str) and x.strip()
                for pair in table.items() for x in pair), "用途、替代组或字段名称错误")
    return rule


RULES = {k: validate(v) for k, v in json.loads(Path(__file__).with_suffix(".json").read_bytes()).items()}


def resolve(code, custom=None):
    if custom is not None:
        require(custom["category_code"] == code and custom["review_status"] == "approved"
                and custom["reference"] and custom["rules"]["adapter"] == "fixed", "品类比较定义须经确认")
        return validate(custom["rules"])
    require(code in RULES, "品类缺少已确认的竞品配置")
    return RULES[code]
