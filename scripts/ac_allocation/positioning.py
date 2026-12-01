"""Positioning prior from the reviewed October AC allocation study."""

import math
import re
from collections import defaultdict

# Only the reason for a purchase is grouped. Every original market remains an output.
GROUPS = (("S03", "S04", "S05"), ("S06", "S07"), ("S11", "S12", "S13", "S14"))
GROUP = {c: "/".join(cs) for cs in GROUPS for c in cs}
FIELDS = [
    "核心定位",
    "差异化定位",
    "目标人群",
    *(f"商详TOP{i}" for i in range(1, 6)),
    *(f"其余卖点槽位{i}" for i in range(9, 14)),
]
BASIC = r"节能|省电|低耗|能效|速冷|速热|快冷|快热|快速冷暖|快速制冷|快速制热|强劲冷暖|冷暖两用|恒温|精准控温|精控温|持久耐用|长效耐用"
HOME = (
    r"家庭|家用|家居|居家|住宅|住户|房主|自住|卧室|房间|小户型|客厅|家人|租房|出租|租住"
)
RUN = r"电费|长期.{0,5}(省电|能耗|节能|用电|使用)|日常.{0,4}(冷暖|使用)|稳定.{0,4}(温控|冷暖)|节能|省电|快速冷暖|耐用|便于维护"
UPGRADE = r"十年包修|10年包修|十年质保|十年保修|持久耐用|高端|改善型|旗舰|精装|家居美学|无感舒适|高品质生活|舒适升级|极致舒适|恒温.{0,6}无感|精细化.{0,4}舒适"
BUDGET = r"购机预算|购置成本|初装成本|入门价|入门款|预算(有限|敏感|优先|紧张)|平价|低价|高配低价|经济实惠|性价比|出租|租客|租房|租住|首次添置"
SLEEP = r"睡眠|安睡|熟睡|助眠|舒睡|深睡|不扰眠|好眠|睡梦|入睡|夜间休息|睡觉|夜间.{0,4}(静音|低噪)"
DRAFT = r"防直吹|避直吹|避人吹|无风感|不直吹|不吹人|绕人|风避人|避开人体|怕风|风敏|直吹敏感|母婴柔风"
LIVING = r"客厅|起居室|家庭公共空间|家庭活动空间|全家.{0,5}(冷暖|舒适)"
LARGE_WALL = (
    r"大客厅|大卧室|大房间|大户型|家庭大空间|柜机平替|替代柜机|不占地|节省地面空间"
)
OPEN = r"客餐厅|客餐一体|餐客一体|客餐连通|开放式客|长进深|跨房间|大横厅|客餐两厅|一机[双两][房室厅]"
FRESH = (
    r"新风|换新气|通风换气|引入室外|引入新鲜空气|室外.{0,5}新鲜空气|不开窗.{0,6}换气"
)
PURIFY = r"除醛|除甲醛|去除.{0,3}甲醛|PM2[.．]?5|除霾|颗粒物|空气净化|净化(?:室内|全屋|房间)空气|空净一体|净化器|净化空调|医疗级净化|全屋净化|室内净化|独立净化|除过敏原"
SMART = r"远程.{0,5}(?:控|开|关|遥控|调温)|语音.{0,5}(?:控|开|关|交互)|全屋.{0,5}联动|手机.{0,6}(?:操控|调温|开关机)|宠物托管|到家前.{0,5}开|离家.{0,4}自动"
BUSINESS = r"商铺|店铺|门店|营业场所|办公室|办公场所|厂房|餐饮店|商用|商居两用|家商两用|商业用户"
OPTION = r"(?<!无须)(?<!无需)选配|(?<!无)(?<!不)需(?:要)?(?:另购|加购)|另售|不支持|未配备|不可用|不具备"
POS = {
    "S01": BUDGET,
    "S06": SLEEP,
    "S07": SLEEP,
    "S08": DRAFT,
    "S09": LARGE_WALL,
    "S15": OPEN,
    "S16": FRESH,
    "S17": PURIFY,
    "S18": SMART,
    "S19": BUSINESS,
}
USER = {
    **POS,
    "S08": DRAFT + r"|怕冷风|害怕直吹|回避直吹",
    "S16": r"新风|室外新鲜空气|关窗.{0,8}(空气|换气|通风)|密闭.{0,8}(换气|闷)|通风换气",
    "S17": r"过敏原|过敏体质|除醛|甲醛|PM2[.．]?5|颗粒物|室内空气洁净|室内空气净化|去除空气污染物",
    "S18": SMART + r"|智能家居|远程操控|语音控制|智能联动",
}
GENERAL = {"S02", "S03", "S04", "S05", "S10", "S11", "S12", "S13", "S14"}
CABINET = {"S10", "S11", "S12", "S13", "S14"}


def has(pattern, text):
    return bool(re.search(pattern, text, re.I))


def fragments(text):
    # Inspect concrete clauses so options and negations do not become positive evidence.
    return [
        s.strip()
        for s in re.split(r"[。；;！？\n]", text)
        if s.strip() and not has(OPTION, s)
    ]


def signature(code, text, target, is_target, candidates):
    if code == "S16":
        text = re.sub(r"创新风道|全新风道|新风感|新风格|新风尚|新风范", "", text)
        if has(
            r"新风.{0,12}标准(?:制定|起草)|新风.{0,8}(?:开创者|领导品牌)", text
        ) and not has(r"本机|本款|引入室外|新风量.{0,5}\d", text):
            return False
    # A space-saving wall unit serves both a shop and a home. Require a residential
    # cue in the same statement before giving the residential use a relative boost.
    if (
        code == "S09"
        and "S19" in candidates
        and not has(r"客厅|卧室|住宅|家庭|家居|家用|居家|户型", text)
    ):
        return False
    if code in GENERAL:
        if is_target:
            location = LIVING if code in CABINET else HOME
            if not has(location, text):
                return False
            return (
                has(RUN, text)
                or (code in ("S05", "S13", "S14") and has(UPGRADE, text))
                or (code in CABINET and has(LIVING, text))
                or has(r"小卧室|独立房间|家庭常用房间", text)
            )
        if not has(HOME, target):
            return False
        if code in CABINET and has(LIVING, text):
            return True
        return has(BASIC, text) or (
            code in ("S05", "S13", "S14") and has(UPGRADE, text)
        )
    if (
        code == "S19"
        and has(r"办公室般|办公般|办公桌旁|居家办公", text)
        and not has(r"商铺|店铺|门店|商用", text)
    ):
        return False
    if (
        code == "S17"
        and has(r"机内|内机自洁|蒸发器|滤网自清洁", text)
        and not has(r"室内空气|全屋|独立净化|空净一体|空气净化器|除醛|PM2[.．]?5", text)
    ):
        return False
    if (
        code in ("S06", "S07")
        and has(r"外机噪音|化霜噪声", text)
        and not has(r"内机|卧室", text)
    ):
        return False
    return has((USER if is_target else POS)[code], text)


def short(s):
    return s[:170]


def classify(code, raw, edges, mixed, candidates):
    kinds = {e["basis"] for e in edges}
    direct = [e for e in edges if "推定" not in e["basis"]]
    if not direct:
        return dict(
            h=0,
            a=0,
            why="仅由参数、价格或住宅适用条件推定",
            where=edges[0]["source"],
            target="",
        )
    if mixed or kinds == {"同型号官方定位补证"}:
        official = next((e for e in direct if e["basis"] == "同型号官方定位补证"), None)
        if not official:
            return dict(
                h=0,
                a=0,
                why="同款原始商详有混用，缺独立的宣传主次证据",
                where=edges[0]["source"],
                target="",
            )
        h = 2 if has(r"定位为|主要卖点|主要宣传", official["reason"]) else 1
        return dict(
            h=h,
            a=0,
            why=short(official["reason"]) + "（后补资料）",
            where=official["source"],
            target="",
        )
    target = raw["目标人群标题"] + "。" + raw["目标人群说明"]
    row = raw["原表行ID"]

    def scan(txt, is_target=False):
        return next(
            (
                p
                for p in fragments(txt)
                if signature(code, p, target, is_target, candidates)
            ),
            "",
        )

    found = []
    for n, f in enumerate(FIELDS, 1):
        if n == 3:
            continue
        for field in ("标题", "说明"):
            t = scan(raw[f + field])
            if t:
                h = (
                    (4 if n == 1 else 2 if n in (2, 4, 5, 6) else 1)
                    if field == "标题"
                    else 1
                )
                found.append(
                    (h, -n, t, f + field, f"model_point_comparison:{row}:slot{n}")
                )
    target_hit = scan(target, True)
    # The frozen graph already established fit. Only distinct, explicit reasons earn a lift.
    if found:
        h, _, text, field, ref = max(found, key=lambda x: (x[0], x[1]))
        why = field + " · " + short(text)
    else:
        h, text = 0, ""
        why = "已有归属；宣传文本未区分本战场的购买理由"
        ref = direct[0]["source"]
    a = int(
        bool(target_hit)
        and (not text or text.strip("。， ") != target_hit.strip("。， "))
    )
    return dict(
        h=h,
        a=a,
        why=why,
        where=ref,
        target=short(target_hit) if a else "",
        target_ref=f"model_point_comparison:{row}:slot3" if a else "",
    )


def tier_distance(price, bounds):
    lo, hi = bounds.get("min"), bounds.get("max")
    if lo and price < lo:
        return math.log(lo / price)
    if hi and price > hi:
        return math.log(price / hi)
    return 0.0


def shares(codes, grading, price, profiles, strength=1.0, half_gap=0.10):
    grouped = defaultdict(list)
    for c in codes:
        grouped[GROUP.get(c, c)].append(c)
    w = {c: 1 + strength * (grading[c]["h"] + grading[c]["a"]) for c in codes}
    gw = {g: max(w[c] for c in cs) for g, cs in grouped.items()}
    weights = {}
    for g, cs in grouped.items():
        gw_share = gw[g] / sum(gw.values())
        within = {
            c: w[c]
            * math.exp(
                -math.log(2)
                * tier_distance(price, profiles[c]["price"])
                / math.log1p(half_gap)
            )
            for c in cs
        }
        for c in cs:
            weights[c] = gw_share * within[c] / sum(within.values())
    return weights
