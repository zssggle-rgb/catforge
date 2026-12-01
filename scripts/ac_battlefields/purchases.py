"""Evidence carried by a single SKU into one battlefield, before comparing peers."""

from dataclasses import asdict, dataclass

from .positioning import DIRECT, EXCLUDE_OPTION, excerpts, hit, purchase_routes


@dataclass(frozen=True)
class Purchase:
    code: str
    label: str
    prominence: str
    source: str
    quote: str
    tasks: tuple[str, ...]
    topics: tuple[str, ...]


# A common parent in the demand graph can describe several different outcomes.
# Restrict task points to approved leaves that actually express this purchase.
LEAVES = {
    "freshair": r"关窗时给室内换新风",
    "purify": r"颗粒物|净化室内空气|去除室内甲醛",
    "particles": r"颗粒物|花粉",
    "reach": r"大房间各处|两个厅或房间",
    "remote": r"远程|到家前",
    "platform": r"联动|家居平台",
    "voice": r"方言|操控空调",
    "automanage": r"离房|离家|托管",
    "style": r"家居搭配",
}
UPGRADE = {"S05", "S13", "S14"}
CONCRETE = {
    "energy": r"长开|长时间|离房|离家|省电|节电|省.{0,5}电费|耗电.{0,6}(降低|减少)|节能.{0,4}\d",
    "rapid": r"速冷|速热|速暖|恒温|温差|精控|快速.{0,5}(制冷|制热|降温|升温)|\d+\s*(秒|分钟).{0,6}(冷|热)",
    "style": r"家居.{0,6}(搭配|融入)|融入.{0,6}(家装|家居)|美学|肌理|装饰|百搭",
    "reach": r"远距|均匀|均温|广角|广域|全域|分区|无死角|循环风量.{0,6}\d|\d+\s*米",
}
COVERAGE = (
    r"客餐厅|客餐一体|长进深|大空间|大客厅|两厅|双厅|两室|多房间|全屋|每个角落|房间各处|"
    r"广域空间|全域均匀|覆盖.{0,12}\d+\s*(?:平|㎡|m²)|\d+\s*米.{0,5}远距"
)
DELIVERY = r"送风|覆盖|均温|温差|平衡.{0,8}温度|均匀|循环|一机|冷暖"
FRESH = (
    r"引入.{0,8}(室外|新鲜|鲜氧)|室外(?:新鲜)?空气.{0,8}(送入|引入|进入室内)|新风引入|室内外.{0,6}换气|"
    r"换新风|(?<!创)新风量|双向流.{0,5}(新风|换气)|排浊.{0,5}(换气|新风)|"
    r"新风(?:系统|模块)?.{0,3}\d+(?:\.\d+)?\s*(?:m[³3]/h|立方米)|"
    r"\d+(?:\.\d+)?\s*(?:m[³3]/h|立方米(?:/小时)?)(?:澎湃|大流量|强劲)?新风(?!道|感|尚)|"
    r"外循环.{0,4}(增氧|换气)|双循环新风.{0,35}焕新.{0,5}空气|"
    r"换气.{0,20}(焕新空气|增氧|排出)|关窗.{0,10}换气|独立换气"
)
OPTIONAL = r"可选(?:配)?新风|新风.{0,5}(可选|选配)|仅过滤|另购|不支持|无新风"
CLEANING = (
    ("machine_clean", "机内自清洁", r"自清洁|自洁", ()),
    ("manual_clean", "便于拆洗维护", r"拆洗|易清洗|易清洁", ("clean",)),
    ("service", "长期保修保障", r"包修|保修|质保", ()),
    ("durability", "提升长期耐用性", r"耐用|抗腐|防锈|防腐", ()),
)


def purchase_profiles(conf, nodes):
    result = {}
    names = {
        "S01": "小房间经济配机（含首次添置与出租）",
        "S05": "家庭房间长期使用与舒适升级",
        "S09": "家庭中大房间的壁挂冷暖（含保留地面空间需求）",
        "S10": "家庭中等面积起居空间的柜机冷暖",
        "S11": "客厅等家庭主要活动空间的经济型柜机配机",
        "S12": "客厅等家庭主要活动空间的主流预算柜机配机",
        "S13": "客厅等家庭主要活动空间的改善型柜机配机",
        "S14": "高预算家庭主要活动空间的柜机冷暖与舒适升级",
    }
    for profile in conf["profiles"]:
        code = profile["code"]
        routes = purchase_routes(code, profile["routes"])
        labels = {}
        for route in routes:
            if route == "care_use":
                labels.update({r: label for r, label, _, _ in CLEANING})
            else:
                labels[route] = conf["routes"][route]["label"]
        if code in {"S01", "S02", "S03", "S04", "S09", "S10", "S11", "S12"}:
            labels["room_fit"] = "本场空间、规格与价位适配"
        topics = sorted({t for r in routes for t in conf["routes"][r]["topics"]})
        task_codes = sorted({t for r in routes for t in conf["routes"][r]["task_nodes"]})
        dimensions = {}
        for kind, prefix, slug, codes in (
            ("用户任务", "task-", "ac-demand-task-", task_codes),
            ("目标客群", "", "ac-audience-", profile["audience"]),
            ("场景", "scene-", "ac-demand-scene-", profile["scenes"]),
            ("关注点", "concern-", "ac-demand-concern-", profile["concerns"]),
            ("卖点", "sell-", "ac-claim-topic-", topics),
        ):
            dimensions[kind] = [
                {"name": nodes[prefix + c], "slug": "wiki/concepts/" + slug + c.lower()} for c in codes
            ]
        result[code] = {
            **profile,
            "routes": routes,
            "tasks": task_codes,
            "reasons": labels,
            "dimensions": dimensions,
            "name": names.get(code, profile["name"]),
        }
    return result


def supported_tasks(sku, code, rule, nodes):
    allowed = {"task-" + node for node in nodes}
    return [
        e.fine
        for e in sku.edges
        if e.node in allowed
        and e.level in (DIRECT, "本款联合推导")
        and (code not in LEAVES or hit(LEAVES[code], e.fine))
        and (not rule.get("fine") or e.fine in rule["fine"])
    ]


def reasons_for(sku, profile, conf, edge, candidates):
    """Keep one trace per reason and source, preserving evidence across slots."""
    reasons = {}

    def add(code, label, source, quote, primary, tasks=(), topics=()):
        item = Purchase(
            code,
            label,
            "主打" if primary else "兼顾",
            source,
            quote,
            tuple(sorted(set(tasks))),
            tuple(sorted(set(topics))),
        )
        key = (code, source)
        if key not in reasons or (primary and reasons[key].prominence != "主打"):
            reasons[key] = item

    for level, _, _, _, rid, slot, quote in sorted(candidates, key=lambda c: c[:5], reverse=True):
        rule = conf["routes"][rid]
        clauses = [p for p in [quote, *excerpts(slot.body)] if not EXCLUDE_OPTION.search(p)]
        if profile.code in UPGRADE and rid in CONCRETE:
            clauses = [p for p in clauses if hit(CONCRETE[rid], p)]
        if profile.code == "S15":
            clauses = [
                p
                for p in clauses
                if hit(DELIVERY, p)
                and (
                    hit(COVERAGE, p)
                    or any(
                        e.node == "task-space" and slot.n in e.slots and e.level == DIRECT for e in sku.edges
                    )
                )
            ]
        if rid == "freshair":
            clauses = [p for p in clauses if hit(FRESH, p) and not hit(OPTIONAL, p)]
        if not clauses:
            continue
        variants = CLEANING if rid == "care_use" else [(rid, rule["label"], "", rule["task_nodes"])]
        for code, label, pattern, nodes in variants:
            phrase = next((p for p in clauses if not pattern or hit(pattern, p)), None)
            if not phrase:
                continue
            tasks = supported_tasks(sku, code, rule, nodes)
            add(code, label, slot.eid, phrase, level == 2, tasks, slot.topics.intersection(rule["topics"]))

    # An admitted SKU may describe the same outcome in a different slot from
    # the one catalogued under the claim family. Preserve that original slot.
    if profile.code in ("S15", "S16"):
        code = "reach" if profile.code == "S15" else "freshair"
        for slot in sku.slots:
            if slot.n == 3:
                continue
            for phrase in [slot.title, *excerpts(slot.body)]:
                if not phrase or EXCLUDE_OPTION.search(phrase) or hit(OPTIONAL, phrase):
                    continue
                fits = (
                    hit(COVERAGE, phrase) and hit(DELIVERY, phrase) if code == "reach" else hit(FRESH, phrase)
                )
                if fits:
                    rule = conf["routes"][code]
                    tasks = supported_tasks(sku, code, rule, rule["task_nodes"])
                    add(
                        code,
                        rule["label"],
                        slot.eid,
                        phrase,
                        slot.n in (1, 2, 4) and phrase == slot.title,
                        tasks,
                        slot.topics.intersection(rule["topics"]),
                    )
                    break
    if edge.basis == "同型号官方定位补证":
        code = {"S05": "energy", "S07": "sleepnoise", "S16": "freshair", "S17": "purify"}[profile.code]
        add(code, conf["routes"][code]["label"], edge.ref, edge.reason, True)
    if edge.basis == "宣传定位证据":
        # Focused matching already checked the positioning, context and source.
        # Read the accepted quote itself, never the generic reason prefix.
        quote = edge.reason.partition("；")[2]
        expressions = {
            "draft": r"不直吹|防直吹|柔风|无风感|避人",
            "remote": r"远程.{0,6}(控制|智控|操控|开关|调温)",
            "voice": r"语音|声控|方言",
            "platform": r"(家电|设备|生态|场景).{0,4}(互联|联动)",
            "automanage": r"(离家|宠物).{0,8}(托管|自动|控温)",
            "sleepnoise": r"低噪|静音|分贝|风声",
            "sleeptemp": r"曲线|控温|调温|熄屏|减光",
        }
        for code in profile.routes:
            if code in expressions and hit(expressions[code], quote):
                rule = conf["routes"][code]
                slot = next(s for s in sku.slots if s.eid == edge.ref.split(" + ")[0])
                tasks = supported_tasks(sku, code, rule, rule["task_nodes"])
                add(
                    code,
                    rule["label"],
                    edge.ref,
                    quote,
                    True,
                    tasks,
                    slot.topics.intersection(rule["topics"]),
                )
    if edge.basis in ("住宅空间适配推定", "入门配机适配推定") and profile.code not in UPGRADE:
        add("room_fit", "本场空间、规格与价位适配", edge.ref, edge.reason, False)
    return [
        asdict(p) for p in sorted(reasons.values(), key=lambda p: (p.prominence != "主打", p.code, p.source))
    ]
