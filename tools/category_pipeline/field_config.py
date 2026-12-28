"""Evidence-bound configuration clues. Never infer a purchase reason from a specification."""
import re
from typing import NamedTuple, TypedDict

from intake_check import require
from run import fingerprint


class Rule(NamedTuple):
    purpose: str
    field: str
    allowed: str
    passage: str


class Support(TypedDict):
    field: str
    raw: str
    evidence_id: str
    reason: str
    ref: str


# A rule selects a field to check under an existing purpose. It cannot create a new link or vote.
WASH_AND_DRY = r"洗(?:涤)?(?:和|与|及|、|加|\+)?烘|烘干"
RULES = {
    "WASHER": (
        Rule(WASH_AND_DRY, "drying", "有", WASH_AND_DRY),
        Rule(WASH_AND_DRY, "drying_type", "热泵|冷凝|直排", "{value}"),
        Rule("智能|投放", "smart", "智能添加|WIFI和智能添加", "自动投放|智能投放|智能添加"),
        Rule("智能|语音|手机", "smart", "WIFI智能控制|WIFI和智能添加", "Wi-?Fi|手机控制|APP控制"),
    ),
    "TV": (
        Rule("运动|赛事|游戏|高刷", "screen_refresh_rate", r"[1-9]\d{2}HZ", r"(?<!\d){number}\s*Hz"),
        Rule("明亮|高亮|画质|沉浸|暗场|色彩", "miniled", "是", r"mini[\s-]*led"),
        Rule("明亮|高亮|画质|沉浸|暗场|色彩", "oled", "是", r"(?<![A-Z])OLED"),
        Rule("影院|巨幕|画质|片源", "wlnew", "UHD|8K", "{value}"),
    ),
    "AC": (
        Rule("空气|新风|换气", "fresh_ac", "是", "新风"),
        Rule("空气|净化", "purification_function", "是", "净化"),
        Rule("舒适|送风|避风", "comfortable_wind", "是", "舒适风|柔风|防直吹|避人|无风感"),
        Rule("清洁|积灰|霉变", "self_cleaning", "是", "自清洁|自洁"),
        Rule("语音|智能", "intelligent_voice", "是", "语音"),
        Rule("手机|互联|智能", "ai_wifi", "是", "Wi-?Fi|手机控制|APP控制"),
        Rule("电费|节能|省电", "energy_level_merge", "一级", "一级能效|1级能效"),
    ),
    "ELECTRIC_WATER_HEATER": (
        Rule("省电|节能|能效|电费", "energy_level", "一级", "一级能效|1级能效"),
        Rule("简单|操作|调温", "control_mode", "机械式", "机械|旋钮"),
        Rule("简单|操作|调温", "control_mode", "电脑式", "电脑|电子控温"),
        Rule("快速|连续|加热|畅洗|速热", "heating_method", "单管加热|双管加热|三管加热", "{tubes}"),
        Rule("维护|更换|防腐|内胆", "linear_material", "搪瓷|不锈钢", "{value}"),
    ),
    "FREEZER": (
        Rule("分区|分开|变温|分储", "prod_class", "双温柜|大冷冻小冷藏", "双温|冷藏.*冷冻|冷冻.*冷藏"),
        Rule("陈列|门店|商用", "prod_class", "商用冷藏柜|商用冷冻柜", "商用|陈列|展示"),
        Rule("除霜|打理|维护", "refrigeration_method", "风冷", "风冷"),
        Rule("省电|节能|能耗", "energy_level", "一级", "一级能效|1级能效"),
        Rule("省电|耗电|安静", "compressor", "变频", "变频"),
    ),
}


def enable(data):
    """Keep historical sealed replays unmodified until explicitly projecting the new edition."""
    code = data["scope"]["category_code"]
    if code == "AC":
        data["audit"] = dict(data["audit"], cooling_only_contract=1)
    if code in RULES:
        data["audit"] = dict(data["audit"], config_contract=fingerprint(RULES[code]))


def vocabulary(code, products):
    """Include eligible registered values across the category even when absent from pilot examples."""
    return {("P." + r.field, v) for r in RULES.get(code, ()) for item in products.values()
            for row in [item["parameters"].get("P." + r.field, {})]
            if row.get("evidence_id") and isinstance(v := row.get("raw"), str)
            and re.fullmatch(r.allowed, v, re.I)}


def rules(data):
    pin = data["audit"].get("config_contract")
    if pin is None:
        return ()
    rows = RULES[data["scope"]["category_code"]]
    require(pin == fingerprint(rows), "购买理由配置规则版本不一致")
    return rows


def matches(rule, title, value, text):
    if not isinstance(value, str) or not re.fullmatch(rule.allowed, value, re.I):
        return False
    if not re.search(rule.purpose, title):
        return False
    pattern = rule.passage.replace("{value}", re.escape(value)).replace(
        "{number}", value[:-2]).replace("{tubes}", value[:2])
    return bool(re.search(pattern, text, re.I) and not re.search(
        r"(?:不支持|没有|不具备|未配备|不带|无|非|不含|对比|相比|告别|传统).{0,6}(?:" + pattern + ")", text, re.I))


def incompatible(code, params, topics):
    """An explicit cooling-only registration rules out positive heating claims."""
    mode = params.get("P.temperature", {})
    if code != "AC" or mode.get("raw") != "单冷":
        return {}
    return {k: dict(parameter="P.temperature", raw=mode["raw"], evidence_id=mode.get("evidence_id"))
            for k, topic in topics.items()
            if re.search("冷暖|制热|供暖|暖意从足部", topic["name"])
            or any(f == "P.temperature" and v == "冷暖" for f, v in topic["signals"])}


def attach(data, products, topics):
    """Only bind registered, non-quarantined evidence to an actually supported SKU/topic pair."""
    policy = rules(data)
    if not policy:
        return
    for sku, product in products.items():
        params = data["comparison"]["products"][sku]["parameters"]
        passages = data["docs"][sku]["passages"]
        for key, link in product["links"].items():
            if link["level"] not in ("lead", "option"):
                continue
            found = {}
            for rule in policy:
                field = "P." + rule.field
                row = params.get(field, {})
                if not row.get("evidence_id") or field in found:
                    continue
                for item in link["evidence"]:
                    if item["recovered"] or item["role"] != ("核心" if link["level"] == "lead" else "重要"):
                        continue
                    refs = [ref for ref in item["refs"] if matches(
                        rule, topics[key]["name"], row["raw"], passages[ref][1])]
                    if refs:
                        found[field] = Support(field=field, raw=row["raw"], evidence_id=row["evidence_id"],
                                               reason=item["reason"], ref=min(refs))
                        break
            if found:
                link["config_sources"] = [found[f] for f in sorted(found)]
                link["config"] = sorted(set(link["config"]) | found.keys())
