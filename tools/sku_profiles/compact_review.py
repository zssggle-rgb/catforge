"""Forward nominations and source-first reverse review, with no shared model history."""
from typing import TypedDict

from analysis import require
from compact_readings import ids, indexed, text


class Motive(TypedDict):
    text: str
    role: str
    points: list[str]


class Review(TypedDict):
    checks: dict[str, str]
    omitted_checks: list[str]
    reverse: dict[str, list[str]]
    support: dict[str, list[str]]
    main: list[str]
    missing: list[dict]


FORWARD = """C 品牌经理。先从本款的具体卖点辨认独立使用目的，再参考定位。按相同对象、结果和条件，为每个选购标准 R 找出利益 S。
编号是无序索引。不要把输入顺序、笼统口号或定位反复出现当成购买优先级。人群和外部条件不能单独证明能力。
输出 {"links":{"每个R编号":["S编号"]},"criteria":{"每个R编号":"能跨技术比较的用户结果"},"reasons":[["整机购买理由","核心或重要或辅助",["S编号"]]]}。
criteria逐条提炼选购标准，保留必要条件和作用对象。只讲顾客使用结果，删除原理、工艺、技术路线、指定材料和配置要求。
同一原文列举两个独立用途，绝不能将甲的效果用于乙。只用能直接比较同一对象、结果的具体 S，优先于概括性主张。
所有 R 必须列出。证据不足给[]。明确必要能力加 ? 前缀，只有背景加 + 前缀。外部条件不关联卖点。
独立提炼购买目的，主线讲本款最值得考虑的用途，保护独特用途。每个 H 一句自然的顾客愿望，标出支撑它的 S。
在一种限制下兼得的结果可合讲。若拿掉其中一项仍有另一个独立购买目的，就分列，勿把功能清单拼成句子。
核心可以有一项或多项。厂家重点强调、有具体卖点支持、能独立改变取舍的用途分别列核心，保留独特用途。
某种限制仅是选购前提时不要自动当成购买主线。不要为凑主线数量拼接或拆散利益。每个理由引用完整且最少的S。
检查未匹配的用途，原文有依据即使暂时没有比较项也保留理由。不写品牌、技术、数字、已购买、愿付价格或效果幅度。"""

REVERSE = """D 从原文独立审核。材料包含定位 position、候选利益 S、需求 R、整机用途 H。没有给出候选关联。
先读原文，再从每个 S 的原始证据独立找能回答的 R，逐项核对 H 的支撑 S。
输出 {"checks":{"每个待审编号":"OK"},"reverse":{"每个S编号":["R编号"]},"support":{"每个H编号":["S编号"]},"main":["H编号"],"missing":[]}。
checks 必须包含 position 和全部 S、R、H 编号。支持填 OK，明确越界、错对象、漏掉必要条件填 HOLD 加原因。
判断技术路线能否替换。不要把厂家手段写成必须条件，独特的实际使用目的可保留。允许定性问题、合理推断和概括，
不要因没实测、没用户反馈或措辞差异就拒绝。只有把假设写成确定效果、编造偏好或声称超过材料才需拦截。
核查定位强调、参数同属性与每个利益原文范围。reverse 每个 S 列全直接回应的 R，必要前提加 ?，仅作背景加 +，
同一栏不等于同一作用，部件不可外推整体，无对应关系给[]。support 对每个 H 仅选共同足以支撑其完整使用目的的 S。
如果选出的 S 未能覆盖整句的所有用途或条件，必须对 H 填 HOLD。框架性背书不能证明产品实际可靠。
main 只填 H 编号。单独判断购买主次，和 checks 的事实核对分开。设想只能向顾客简短介绍本款，删掉哪个目的会误解这款产品的主打价值？
只提名这些最关键的目的。主打价值可以并列。仅有依据、值得一提或配套便利仍可通过 checks，但不据此列入 main。
以具体卖点与整款定位相互印证为优先，保留能改变取舍的独特用途。勿依据编号、定位模板或重复次数。无法判断主次时 main 填 []。
遗漏了足以独立改变选择的重要用途才填 missing，每项 [简述,["原文片段编号"]]。
不要把配套细节和已覆盖的同义利益报成重大遗漏。"""


def roles(rows, keys, targets):
    require(isinstance(rows, dict) and rows.keys() == keys.keys(), "请逐项保留全部原键")
    result = {}
    for k, vals in rows.items():
        if isinstance(vals, list):
            vals = [v[-1] + v[:-1] if isinstance(v, str) and v.endswith(("?", "+")) else v for v in vals]
        result[k] = ids(vals, {prefix + x for x in targets for prefix in ("", "?", "+")})
    return result


def synthesize(book, data, profiles):
    points, directions = profiles["points"], profiles["directions"]

    def parse(raw):
        links = roles(raw["links"], directions, points)
        proposals = []
        for row in raw["reasons"]:
            require(isinstance(row, list), "购买理由应为数组")
            # Preserve all three typed fields even if the two metadata fields
            # arrived grouped together. No invented source, role or missing value.
            if len(row) == 2 and isinstance(row[1], list) and len(row[1]) == 2:
                row = [row[0], *row[1]]
            line, role, sources = row
            if isinstance(role, list) and len(role) == 1:
                role = role[0]
            require(role in ("核心", "重要", "辅助"), "理由角色错误")
            proposals.append(Motive(text=text(line), role=role, points=ids(sources, points, True)))
        motives = indexed(proposals, "H", "text")
        require(motives and any(x["role"] == "核心" for x in motives.values()), "未给出主线")
        criteria = raw["criteria"]
        require(criteria.keys() == directions.keys(), "逐项给出可比结果")
        return dict(links=links, motives=motives, criteria={r: text(v) for r, v in criteria.items()})

    payload = dict(materials=data["materials"], position=profiles["position"],
                   product_benefits={k: [v["benefit"], v["basis"], v["lead"]] for k, v in points.items()},
                   questions={k: [v["question"], v["compare"], v["scene"], v["refs"]] for k, v in directions.items()})
    return book.ask("C", FORWARD, payload, parse)


def review(book, data, profiles, forward):
    points, directions, motives = profiles["points"], profiles["directions"], forward["motives"]
    keys = {"position", *points, *directions, *motives}
    refs = {k for row in data["materials"].values() if row["kind"] != "audience_text" for k in row["quotes"]}

    def parse(raw):
        checks = raw["checks"]
        require(isinstance(checks, dict) and checks.keys() <= keys and keys - checks.keys() <= directions.keys()
                and checks.keys() & directions.keys(), "请保留 position 与全部 S、R、H 编号")
        # A reverse nomination is not an explicit decision on the direction itself.
        omitted = sorted(keys - checks.keys())
        checks = {**checks, **{r: "HOLD 缺少独立审核意见" for r in omitted}}
        for status in checks.values():
            require(text(status) == "OK" or status.startswith("HOLD"), "只接受 OK 或 HOLD 加原因")
        reverse = roles(raw["reverse"], points, directions)
        support = raw["support"]
        require(isinstance(support, dict) and support.keys() == motives.keys(), "未逐项审核 H")
        support = {k: ids(v, points) for k, v in support.items()}
        main = ids(raw["main"], set(motives) | set(points))
        chosen = [h for h in motives if h in main or (support[h] and set(support[h]) <= set(main)
                  and all(sum(s in group for group in support.values()) == 1 for s in support[h]))]
        return Review(checks=checks, omitted_checks=omitted, reverse=reverse, support=support, main=chosen,
                      missing=[dict(text=text(line), refs=ids(sources, refs, True)) for line, sources in raw["missing"]])

    # No forward links, ranking, rationale or preselected supports in this request.
    payload = dict(**data, position=profiles["position"], S=points, R=directions,
                   H={k: row["text"] for k, row in motives.items()})
    return book.ask("D", REVERSE, payload, parse)


BOUNDARY = """独立检查每条选购愿望中的作用对象。候选全部是顾客想比较什么，不是产品效果承诺。
先逐项区分用途与背景。只有厂商资历、销量、合作、获奖、荣誉、抽象档次或泛称品质，不能说明实际使用中的顾客结果时，
即使原文属实也填 HOLD 背景，只留作传播资料。明确支持具体使用结果的认证可以作依据，但不能用宣传背书推导实际品质。
再拒绝对象越界。若原文明示某个部件、某个局部、某种风险或单一环节的属性，却推为整机的安全、
品质、耐久、可靠性，或者推给另一个对象，填 HOLD 加原因。即使原文说更可靠，也要保留它的主语。
除此一律 OK。时间、多少、比较条件、使用周期、措辞差异都不属于对象变化。原文表明一种结果，顾客即可关心该方向。
不判断效果幅度、是否真实发生、是否有量化实测、偏好或使用频次。
输出 {"checks":{"每个输入编号":"OK"}}。全部编号均要填。通过只写 OK，不要附解释。拒绝才填 HOLD 加对象变化的原因。"""


def check_boundaries(book, data, profiles, forward, patches):
    sources = data["materials"]

    def scoped(line, refs):
        return [line, sorted({k.split(".")[0] for k in refs})]

    claims = {r: scoped(v["compare"], v["refs"]) for r, v in profiles["directions"].items()}
    for h, row in forward["motives"].items():
        claims[h] = scoped(row["text"], [k for s in row["points"] for k in profiles["points"][s]["basis"]])

    instruction = BOUNDARY
    payload = dict(sources={k: list(v["quotes"].values()) for k, v in sources.items()}, claims=claims)
    if patches:
        instruction += """
另对 repairs 中每项 fix_ 修订独立复验，结果放入同一个 checks。仅以该项 quotes 为据，不能借用其他栏目。
只有利益、问题和比较标准对应同一对象和结果，且保留必要条件并能支撑购买目的，才填 OK。
只有背景、重复添加已有利益、证据不足或不匹配填 HOLD 加原因。"""
        quotes = {k: v for row in sources.values() for k, v in row["quotes"].items()}
        payload["repairs"] = {"fix_" + k: dict(proposal=p, quotes={r: quotes[r] for r in p["refs"]})
                              for k, p in patches.items()}

    def parse(reply):
        checks = reply["checks"]
        require(claims.keys() <= checks.keys() <= claims.keys() | payload.get("repairs", {}).keys(),
                "逐项核对范围，不能漏号")
        result = {}
        for key, value in checks.items():
            status = text(value)
            if status.startswith(("OK：", "OK:")) and "HOLD" not in status:
                status = "OK"
            require(status == "OK" or status.startswith("HOLD"), "不明确的审核决定")
            result[key] = status
        return ({k: result[k] for k in claims},
                {k: result.get("fix_" + k, "HOLD 缺少修订复核") for k in patches})

    return book.ask("boundary", instruction, payload, parse)
