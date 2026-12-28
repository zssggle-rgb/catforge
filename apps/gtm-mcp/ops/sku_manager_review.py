"""Separate product judgement, adversarial editorial review and bounded corrections."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
import re

from catforge_gtm.sku_brief import UNSAFE_DEMO
from ops.sku_decision import check, digest
from ops.sku_manager_model import (
    POLICY, Draft, Issue, Record, Revision, Review, Row, Session, Thesis, save,
)


class Candidate(Record):
    thesis: Thesis
    draft: Draft


WIDTHS = dict(introduction=2, roles=4, risks=5, value=3, essential=3, latent=3, gaps=4, weights=4,
              topic=2, reasoning=2, combination=3, rivals=2, others=2, price=2, actions=3, watch=3)
SELECTORS = ("primary", "challenge", "weekly")
CODED = ("roles", "rivals", "others")
PROCESS = re.compile(r"缺报|补零|不填零|审稿|图谱|原始资料|样稿|程序生成|[PX]\d+\.[AHIT]\d*|"
                     r"消费者都|一定会选择|保证安全|竞品均无|数据缺失|根据输入|无法分析|供参考")


def _unsafe(text):
    # A description of ventilation with windows closed is not a combustion demonstration.
    if not re.search(r"灶|烟道|燃气|燃烧|热源|炭|点火|爆炒|油烟|明火|演示|试验|实验|实测", text):
        text = re.sub(r"关窗|密闭", "", text)
    return UNSAFE_DEMO.search(text)


def defects(case, candidate):
    s, a = candidate.thesis, candidate.draft
    problems = []

    def issue(area, reason):
        problems.append(Issue(area=area, defect=reason, requirement="依据同款事实改写并联动相关结论"))

    if s.primary not in case.peers:
        issue("thesis.primary", "须选指定主对手")
    if s.challenge not in case.peers + case.external:
        issue("thesis.challenge", "须标明具体反例机型")
    if s.weekly not in (case.comparable or [""]):
        issue("thesis.weekly", "逐周对象须为可比对手，无整期可比对象填空字符串")
    if len(a.introduction) != 6 or len({r.cells[0] for r in a.introduction if r.cells}) != 6:
        issue("introduction", "六章各有不重复的一条小结")
    for name, keys in (("roles", case.peers), ("others", case.external),
                       ("rivals", [k for k in case.comparable if k != s.weekly])):
        codes = [r.cells[0] for r in getattr(a, name) if r.cells]
        if Counter(codes) != Counter(keys):
            issue(name, "按指定范围逐款给不同判断，应覆盖 " + ",".join(keys))
        if name == "roles" and codes and codes[0] != s.primary:
            issue(name, "首要对手与首页不一致")
    for field in ("value", "topic", "price", "gaps", "combination", "watch"):
        if not getattr(a, field):
            issue(field, "缺少重要业务判断")
    for field in ("reasoning", "risks", "actions", "weights"):
        if len(getattr(a, field)) < 2:
            issue(field, "必须给出不同条件下的选择或措施")
    if len(a.topic) != 1 or len(a.price) != 1:
        issue("topic" if len(a.topic) != 1 else "price", "仅有一个主结论")
    labels = [r.cells[0] for r in a.value + a.essential + a.latent if r.cells]
    if len(labels) != len(set(labels)):
        issue("value", "同一卖点不应重复归类")
    if len(a.watch) > 3:
        issue("watch", "只保留最可能改变产品优先级的预警")
    for path, row in all_rows(candidate):
        field = path.split(".")[0]
        if len(row.cells) != WIDTHS.get(field, 1) or not all(c.strip() for c in row.cells):
            issue(path, f"应有{WIDTHS.get(field, 1)}列非空正文")
            continue
        missing = set(row.refs) - case.sources.keys()
        if not row.refs or missing:
            issue(path, "缺少事实依据或引用越界 " + ",".join(sorted(missing)))
        owners = {r.partition(".")[0] for r in row.refs}
        text = "".join(row.cells)
        if PROCESS.search(text) or _unsafe(text):
            issue(path, "移除过程描述、代号或不当安全操作")
        if field in CODED and row.cells[0] not in owners:
            issue(path, "成交或卖点引用与目标机型不符")
        if field in {"value", "risks", "gaps", "topic"} or path in {"thesis.advantage", "thesis.conflict"}:
            if "P0" not in owners or not owners.intersection(case.peers + case.external):
                issue(path, "同时提供本款和对手的证据")
        if field == "gaps" and row.cells[0] not in {"关键功能缺失", "卖点说明不足", "使用体验差距"}:
            issue(path, "补强类型不在三类中")
        if field == "gaps" and row.cells[0] == "关键功能缺失":
            if not any(r.startswith("P0.") and r in case.facts for r in row.refs):
                issue(path, "本款无直接否定或互斥规格依据，不能推断缺失")
    return problems


def all_rows(candidate):
    for key in Thesis.model_fields:
        if key not in SELECTORS:
            yield f"thesis.{key}", getattr(candidate.thesis, key)
    for field in Draft.model_fields:
        for i, row in enumerate(getattr(candidate.draft, field)):
            yield f"{field}.{i}", row


REVIEW = """作为未参与撰写的品类总监，独立审阅整个提案。先看厂家事实和成交，形成自己的看法，再审查。不能因要求已填满、引用存在或读起来通顺而通过。无标准答案，允许有理有据的不同判断。
首屏是否一眼看清最重要的直接成交对手、值得争取的家庭、优势何时失效、本期先做和暂缓什么？低价高销量、同价主流、高价升级和专题反例有没有混淆？有没有更强反例能推翻首页结论？不要把销量差当成转单因果。
逐章检查，尤其看第三章小结是否概括高价值卖点，第四章是否推导了有区分力的改选条件且没有重复第二章，第五章结论是否经得起反向周、扣除集中周和同档参照，第六章是否由前面的竞争判断推出而非验证清单。核对重要的具体数字与产品、不同批次范围、宣传限制。主张必须出自正确型号的证据，未写明不代表缺失，不能从参数推断实测体验。
只有影响选择、承诺真实性、角色优先级、章节用途、行动方向的具体错误才退回。少量措辞、四舍五入不作退回理由。不要强行找问题，不能因已修过而放水。逐章在 strengths 中写首屏与六章各一句具体评价，按顺序共七条。verdict 只能为“通过”或“退回”。通过时 findings 为空；退回时每项写要改的 area、引用原结论和反证的 defect、应改变的业务判断 requirement。路径为 thesis.字段 或正文列表字段名或字段.从0开始的行号。程序检查发现的问题也必须修正。"""

REPAIR = """根据审稿意见修正提案。事实优先，不能因为审稿措辞改变真实数字。纠正所有问题并主动修改连带的首屏、章首小结、角色排序、预警或试价条件。只返回确需修改的 changes。禁止返回空改动。
area 为 thesis.字段 时，rows 为单行、cells 只有一个值。primary、weekly、challenge 直接填机型代号，其他写完整判断。
area 为正文列表字段名时，rows 必须是修改后该字段的全部行。只需改某一行可用 字段.行号，行号从0开始，rows 仅一行。
不能同时改整个列表和它的行。不要加 draft. 前缀。每行 refs 使用输入中可逐字找到的依据键。保持原来正确的内容。
"""


def apply_revision(before, revision, *, append=False):
    data = before.model_dump()
    edits = set()
    for change in revision.changes:
        area = change.area.removeprefix("draft.")
        check(area not in edits and not any(area.startswith(k+".") or k.startswith(area+".") for k in edits),
              "修改路径重叠")
        edits.add(area)
        field, _, part = area.partition(".")
        if field == "thesis":
            check(part in Thesis.model_fields and len(change.rows) == 1 and len(change.rows[0].cells) == 1,
                  "错误的首页修改")
            r = change.rows[0]
            data["thesis"][part] = r.cells[0] if part in SELECTORS else r.model_dump()
        else:
            check(field in WIDTHS, "未知段落")
            rows = [r.model_dump() for r in change.rows]
            if part:
                target = data["draft"][field]
                check(part.isascii() and part.isdigit() and len(rows) == 1, "未命中明细")
                index = int(part)
                if append and index == len(target):
                    target.append(rows[0])
                else:
                    check(index < len(target), "未命中明细")
                    target[index] = rows[0]
            else:
                data["draft"][field] = rows
    after = Candidate.model_validate(data)
    check(before != after, "未实质修改")
    return after


def revise(session, payload, candidate, problems, number):
    payload = dict(payload, 退回意见=[p.model_dump() for p in problems])
    for attempt in range(2):
        resp = session.ask(f"revise-{number}-{attempt}", Revision,
                           POLICY.read_text(encoding="utf-8") + "\n" + REPAIR, payload)
        try:
            return apply_revision(candidate, resp, append=bool(attempt))
        except ValueError as exc:
            payload["上次修改未成功"] = str(exc)[:120]
    raise ValueError("未能应用修改，保留待复审")


BOARD = """你是决定能否交付给产品经理的终审人，按首次阅读审查，以下意见没有预设答案。首先亲自回答：丢给谁最可惜？主卖点在什么时候才值钱？眼下该改什么、暂缓什么？对照提案判断是否能得出这些答案。
1. 优先审视同一任务下、预算内持续胜出的替代者。贵而畅销说明存在升级理由，不能凭销量当作最直接的失单对手。若有更便宜且几乎每周领先、又能解决同一主要问题的型号，优先写清为何仍有人值得加价选本款。选更贵的为首要时必须给出比低价对手更直接的用途替代理由。逐周重点宜能挑战本期价格取舍。更贵反超或末周明显反常，若能改变本期优先事项，须在相应章节解释。首屏说人话，不让读者自己从一串比例、差额或参数冲突里找结论。
2. 按家庭的实际使用顺序审查第二章。第三章标题应直接说买到的好处。不要把功能凑在一起当优势，或把共同能力单独抬成高价值。同机不同模式必须能同时实现或说明先后关系。待激活优先发掘能支持主推、消除顾虑的现有便利，避免无关附加功能。补强要覆盖会让顾客改选主要对手的核心短板。把“讲得不清”和“实际多一步或效果差”分开，未证实的体验风险点明成立条件。不能只补说明书，不能用不重要的材质或功能凑缺失，不能依据对手未宣传就推断它做不到。
3. 第四章必须把最强反例带入一个日常情境。区分两个看似一样的承诺究竟在哪一步产生不同结果，指出何时更便宜的已够用、何时本款多解决一件事、何时升级；能用具体使用量、安装余量、次数或步骤讲清的不能只说“更重视”。不虚构耗时、兼容性或用户行为。家庭取舍和组合分析各有新增信息。
4. 不把试验当结论。第五章考虑相反周和本款份额与大盘方向，区分产品替代和价格假设。第六章紧扣近期异常和最有价值的产品改进，说清具体先后和改判条件。对“不全面降价，观察相对销量”这种任何款都成立的空话退回。不要用相对销量比例串代替业务判断，不要把售卖条件未核对的销量变化写成因果。
终审同时复核每章的重要事实和引文，尤其是修改后其他章节的连带矛盾。重点找仍然会影响取舍的差距。只对确有依据且能提高业务价值的问题一次性给出具体修订意见，不因措辞偏好、项目数量不同或没有数据支持的题目退回。严禁要求照抄问题清单或新增没有依据的断言。
"""


def pressure(case):
    """Expose competing explanations, including weeks contradicting a price-only story."""
    result = {}
    own = case.sales["P0"]
    for code in case.comparable:
        rival = case.sales[code]
        summary = {"对手较贵仍领先": [], "对手同价或更便宜且领先": [], "对手更便宜但未领先": []}
        for i in range(-4, 0):
            p, q = own["weekly_prices"][i], rival["weekly_prices"][i]
            if p is None or q is None:
                continue
            under = Decimal(q) <= Decimal(p)
            if Decimal(rival["weekly_units"][i]) > Decimal(own["weekly_units"][i]):
                kind = "对手同价或更便宜且领先" if under else "对手较贵仍领先"
            elif Decimal(q) < Decimal(p):
                kind = "对手更便宜但未领先"
            else:
                continue
            summary[kind].append(case.ledger["weeks"][i])
        if own["previous"] is not None and rival["previous"] is not None:
            summary["对手从落后到反超"] = (Decimal(own["previous"]) > Decimal(rival["previous"])
                                        and Decimal(rival["current"]) > Decimal(own["current"]))
        result[code] = summary
    return result


VERIFY = """对多轮退回后的报告进行签发复核。你同时看到了实际成品中自动排版的量价表和以往退回意见。先核实被退回的判断、适用条件、依据和连带章节是否全部改正，再独立评估全篇，特别注意新改动有没有引入其他事实错误或改错对手。
签发依据是产品经理能否区分最直接的替代者和升级对手、按家庭排出主卖点和补强顺序、看清何时值得多付以及价格与产品动作。对于仍不成立的主张或会误导这些取舍的实质性问题必须退回。意见本身也可能有误，依据事实裁决。整章已回答的内容不要求在每段复述，表格已有的数据不要在结论中重抄。无需为原结论增加无关限定或轮换次要观察项。"""


def confirmation(case, candidate, history):
    # The final reader must see automatically added evidence, not only the prose.
    from ops.sku_manager_report import compose
    return {
        "量价成品": compose(case, candidate).chapters[5].model_dump(mode="json"),
        "以往退回要点": [[p["area"], p["requirement"]] for step in history for p in step["findings"]],
    }


def assess(case, session: Session, limit=8):
    thesis = session.strategy(case)
    candidate = Candidate(thesis=thesis, draft=session.write(case, thesis))
    history = []
    final = False
    number = 0
    while number <= limit:
        payload = {"事实": case.materials(), "提案": candidate.model_dump()}
        problems = defects(case, candidate)
        payload["程序检查"] = [p.model_dump() for p in problems]
        if final:
            payload["反向成交事实"] = pressure(case)
        stage = "editor" if final else "review"
        instructions = (BOARD if final else "") + REVIEW
        if final and not problems and sum(h["stage"] == "editor" for h in history) >= 3:
            stage = "confirm"
            payload.update(confirmation(case, candidate, history))
            instructions = VERIFY + REVIEW
        review = session.ask(f"{stage}-{number}", Review, instructions, payload)
        problems.extend(review.findings)
        if len(review.strengths) != 7:
            problems.append(Issue(area="review", defect="审稿未逐章给出评价", requirement="完整评价"))
        accepted = not problems and review.verdict == "通过"
        step = dict(stage=stage, round=number, passed=accepted, digest=digest(candidate.model_dump()),
                    findings=[p.model_dump() for p in problems], review=review.model_dump())
        history.append(step)
        save(session.folder / "review-history.json", history)
        if accepted:
            if final:
                return candidate, history
            final = True
            continue
        if number == limit:
            break
        if any(p.area != "review" for p in problems):
            candidate = revise(session, payload, candidate, [p for p in problems if p.area != "review"], number)
        number += 1
    raise ValueError("超出自动复审轮次，未发布")
