"""Check the proposed strategy against the rest of the manufacturer's statements before sign-off."""
from __future__ import annotations

from decimal import Decimal

from ops.sku_decision import check, digest
from ops.sku_decision_market import price_tests
from ops.sku_manager_model import POLICY, Revision, Review, save
from ops.sku_manager_report import compose
from ops.sku_manager_review import REPAIR, REVIEW, apply_revision, defects, revise, all_rows


EXPAND = """你是资深产品经理。重新阅读所有同版厂家原句和这份已经过审的提案，修订真正影响购买的一线细节。原句也包括先前没进入购买理由图的材料。维持正确判断，注意反例。只输出必要的定点改动。已回答的不要重复。以下是需要你逐项排查的盲区，并非必须新增的卖点。
一、用户在开始使用之前、持续使用、用完收拾各付出什么？安装、配套或下一步操作会不会抵消主卖点？把影响选择的具体竞品承诺和操作后果放回第二章，不能只讲参数。规格与宣传冲突要说清适用版本，不可跨机型套用。
二、不要让主推的一类家庭遮住另一类常见用户。第三章从尚未引用的厂家原句发掘本品直接可展示的便利，避免只选边缘功能。从相反情形找补强项：如果模式已经打开、功能确实存在、场地也合适，日常仍会在哪一步遇到麻烦？对比具体对手，什么情况只要讲清，何时能先改控制或操作，何时才值得改结构？对于影响选择但未经同条件实测的体验风险，按“使用体验差距”写成立条件、具体改善方向和优先次序，不能写成已证实的劣势。
三、专题必须落到一次完整使用。让对手同类承诺也兑现，再问“本款还能少做哪一步”。至少考虑一方虽然完成主要任务，仍在下一步、另一位置、连续使用或收拾时付出代价的情形。组合优势不要重复专题，应写两项以上能在同一次使用中共同省事的能力，哪一步取消会减值。只有真实适用时才讨论余量、次数或时间。比较同一需求的交付总成本。若涉及安装、改造、配件，把对应的机价优势何时会被额外费用抵消、是否影响现有设施讲清楚，不能编造收费。
四、复核所有主对手、外围相近机型和同档变化。高价销量领先最强者、低价持续替代者和近期反超者应各有解释。对真正能改变优先级的外围款，依据同周量价与集中周以外的变化说明何时应纳入重点跟踪。第六章说明本周查哪款的哪些成交条件，哪些信号先改产品、哪些先改销售条件。仅作为待查的库存、曝光、权益、供货或安装问题不得假设已经发生。试价给出对照和停止条件。成交不全不承诺整期判断。报告会自动配价格情景和毛利提示。
五、首屏和各章小结要让人一眼看到该章的具体业务问题。首屏以结论开头，少用反问，删掉重复比例和过程性说明。用简明业务语言，避免“不能重复计算、证据、材料不足、仍缺数据”等撰稿口吻。清楚说明何时选择谁。建议用短句，避免在同一格堆积多项行动。禁止虚构定价因果和实际体验，禁止直接抄写任何核查指令。"""

SIGN = """这是给产品经理的交付前复核。已经有完整的自动量价表和全部可用的厂家原句。请以实际能否支持选品、主推、补强和渠道优先级为准检查交付质量。务必查清补入的新事实是否准确、是否与原结论矛盾、前后有没有换型号、是否把推演写成了实测或消费者动机。多个可能结论都有依据时，尊重已选取的侧重点。聚焦有具体反证或会改变产品选择的实质问题，不在每轮追加无关的建议，不要求每个可能场景均入稿。
"""


def complete(case):
    if not case.passages:
        return case
    return case.model_copy(update=dict(facts={**case.facts, **case.passages},
                                       sources={**case.sources, **case.passage_ids},
                                       source_hash=digest([case.source_hash, case.passage_ids])))


def report_for(case, candidate):
    report = compose(case, candidate)
    if not case.comparable:
        return report
    chapter = report.chapters[5]
    key = candidate.thesis.challenge
    # A cheaper functional substitute may be outside the preselected commercial panel.
    if key in case.external and case.sales[key].get("price") and case.sales[key].get("current"):
        rival = case.sales[key]
        if Decimal(rival["current"]) > 0 and Decimal(rival["price"]) < Decimal(case.sales["P0"]["price"]):
            tests = price_tests(case.market(), [], candidate.thesis.weekly, alternatives=[key])
            extra = [r for r in tests if r[0].startswith("外围对照")]
            if chapter.blocks[-1].kind == "table":
                chapter.blocks[-1].rows.extend(extra)
            else:
                chapter.add("table", extra, columns="对照价位 成交均价变化 维持销售额所需销量 至少多卖",
                            widths=(28, 28, 26, 18))
    if chapter.blocks[-1].kind == "table":
        chapter.add("note", [["表中增销量只能维持销售额。试价还要核对补贴和履约成本，毛利额低于原方案时停止扩大优惠。"]])
    return report


def remaining(case, candidate):
    used = {ref for _, row in all_rows(candidate) for ref in row.refs}
    return [k for k in case.facts if k not in used]


BOUNDARY = """你是负责产品规划的品类经理。审查一份事实已核过的报告，找出最可能让团队错选目标人群、遗漏重要场景、误定改款方向的盲区。要独立思考，不受现稿选题束缚。按下面四种反例检查并直接修订受影响的明细。每项先查看已有的各款具体规格、厂家原句和实际使用过程。不得用规格猜实测效果。
1. 取消主推组合中一个条件，另一项功能是否依然值得普通家庭单独购买？若是，突出这个独立结果，不要用特别小众的组合挤掉更普遍的理由。反过来，把规格或人数提高一档，或者这是家中唯一一台而非补充设备，为什么不能选看起来更大的产品？写出可逆的家庭选择条件。兼顾另一个最有可能流向竞品的用途，明确该类家庭首先看什么，产品页漏讲了哪项配套条件。不能只写一项边缘的组合便利。
2. 找主张的必要前提和反方向限制。从所有机型的原始参数尤其是补充规格中找客户比较时会遗漏的另一维度，看看同档对手是否在这个方向反而占优。不能只看对我方有利的一个方向。外部条件、内部可用范围、操作空间和配套占用要区分。若涉及场地，比各个方向的限制和交付加价。若涉及环境变化，比不同季节、时段或不同位置的实际结果。若涉及连续使用，比不中断与留有间隔。只展开最会改变选择的两三种，不要泛谈。按型号并列已知的同口径规格，明确版本和条件；不做无依据的断言。
3. 先问基本效果是不是达标，再谈便利。若省操作却牺牲核心效果，主张还成立吗？在最容易失败的具体动作和位置，比较提前干预、改变设置后能解决与仍不能解决两种情况。连带改好专题、价差成立条件和产品补强：什么情况先补说明，何时改控制或流程，什么情况才值得动硬件。兼顾用完后取放、清理、再次使用的实际代价。对承诺相似的对手，提出有说服力的通俗反例。
4. 争取同一类顾客时，谁在接近报价下赢得最多？抓主要和次要压力，尤其近价仍大幅领先者。优先动作应涉及这些对手，限定真正能互相替代的订单，区分整套交付条件与主机价。补一个能改变安排的预警，如本品与同档走势背离或便宜替代者持续逼近，已有则不重复。不要删除已有的渠道、产品和改款取舍；监测合计最多三项，不能堆名单。
保留已有正确判断，特别是强反例和具体型号条件。修订以增加高价值信息为准，不改风格偏好。只返回必要修改，优先单行改写。需增加新行才返回整个列表，不得丢掉原来有用的行。表格用简短业务语言。不要出现本指令中的检查过程。没有实质盲区可返回空 changes。"""


def improve_boundaries(case, candidate, session):
    instructions = POLICY.read_text(encoding="utf-8") + "\n" + REPAIR + "\n" + BOUNDARY
    payload = {"事实": case.materials(), "提案": candidate.model_dump(),
               "同版补充规格": {k: v for k, v in case.facts.items() if ".I" in k}}
    for attempt in range(2):
        changes = session.ask(f"boundaries-{attempt}", Revision, instructions, payload)
        if not changes.changes:
            return candidate
        try:
            return apply_revision(candidate, changes)
        except ValueError as exc:
            payload["上次修改未成功"] = str(exc)[:120]
    raise ValueError("使用条件修订未完成，未发布")


def finish(case, candidate, session, history, limit):
    case = complete(case)
    payload = {"事实": case.materials(), "提案": candidate.model_dump(),
               "未引用的原句或参数": remaining(case, candidate),
               "量价成品": report_for(case, candidate).chapters[5].model_dump(mode="json")}
    instructions = POLICY.read_text(encoding="utf-8") + "\n" + REPAIR + "\n" + EXPAND
    for attempt in range(2):
        change = session.ask(f"expand-{attempt}", Revision, instructions, payload)
        if not change.changes:
            break
        try:
            candidate = apply_revision(candidate, change)
            break
        except ValueError as exc:
            if attempt:
                raise
            payload["需更正的修改路径"] = str(exc)[:120]
    return sign(case, candidate, session, history, limit)


def sign(case, candidate, session, history, limit, *, amended=False):
    number = history[-1]["round"]
    stage = "release" if amended else "sign"
    for attempt in range(limit - number + 1):
        problems = defects(case, candidate)
        payload = {"事实": case.materials(), "提案": candidate.model_dump(),
                   "程序检查": [p.model_dump() for p in problems]}
        if not problems:
            payload["量价成品"] = report_for(case, candidate).chapters[5].model_dump(mode="json")
        if attempt:
            payload["上轮退回意见"] = history[-1]["findings"]
        review = session.ask(f"{stage}-{attempt}", Review, SIGN + REVIEW, payload)
        problems.extend(review.findings)
        passed = not problems and len(review.strengths) == 7 and review.verdict == "通过"
        history.append(dict(stage=stage, passed=passed, round=number + attempt,
                            digest=digest(candidate.model_dump()), findings=[p.model_dump() for p in problems],
                            review=review.model_dump()))
        save(session.folder / "review-history.json", history)
        if passed:
            if not amended:
                final = improve_boundaries(case, candidate, session)
                if final != candidate:
                    return sign(case, final, session, history, limit, amended=True)
            return case, candidate, history
        check(number + attempt < limit, "交付前复核未通过，未发布")
        if problems:
            candidate = revise(session, payload, candidate, problems, number + attempt)
    raise ValueError("交付前复核未执行")
