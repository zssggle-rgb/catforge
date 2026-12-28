"""Business decisions drive every section. Only market arithmetic comes from the ledger."""
from collections import OrderedDict
import re

from ops.sku_decision import digest
from ops.sku_decision_market import amount, compare_weeks, money, outside_peak, pair, position, price_tests, shares
from ops.sku_decision_report import Chapter, Report, TITLES
from ops.sku_manager_input import Case
from ops.sku_manager_review import Candidate, all_rows


def _cells(rows):
    return [r.cells for r in rows]


def _line(row):
    return row.cells[0]


def _lead(title, detail):
    parts = re.split(r"(?<=[。！？])(?=[^”’」』）\s])", title, maxsplit=1)
    return parts[0], "\n".join([*parts[1:], detail])


def _offer(trade):
    if trade.get("price") is not None and trade.get("current") is not None:
        return pair(trade)
    return "产品对标"


def _comparison(case, a, ch):
    totals = case.sales
    ch.add("table", [(case.names[k], role, _offer(totals[k]), why)
                     for k, role, why, _ in _cells(a.roles)],
           columns="主要竞品 竞争角色 本期成交 为什么要关注", widths=(24, 19, 16, 41), style="roles")


def _value(a, ch):
    for i, (feature, benefit, counter) in enumerate(_cells(a.value)):
        ch.add("focus", [(feature, benefit)], "高价值卖点" if not i else "")
        ch.add("points", [("竞争边界", counter)])
    ch.add("table", _cells(a.essential), "门槛卖点", "卖点 同档共同能力 主推局限", (19, 39, 42))
    ch.add("table", _cells(a.latent), "待激活卖点", "已有卖点 用户得到的便利 如何展示", (19, 39, 42))
    ch.add("table", [(kind + "\n" + name, gap, remedy) for kind, name, gap, remedy in _cells(a.gaps)],
           "需补强的卖点", "补强重点 与竞品的差距 具体改进建议", (20, 36, 44), "fixes")


def _strength(case, a, ch):
    ch.add("table", _cells(a.weights), "不同家庭的卖点优先级",
           "家庭需求 首要购买理由 其次看什么 价值有限的卖点", (21, 26, 26, 27))
    question, answer = a.topic[0].cells
    ch.add("points", [("竞争判断", answer), *_cells(a.reasoning)], question)
    ch.add("table", _cells(a.combination), "哪些卖点组合起来更有价值",
           "组合带来的便利 使用过程和替代选择 组合价值的限制", (23, 43, 34))
    if case.comparable:
        ch.add("table", [(case.names[k], position(case.sales["P0"]["price"], case.sales[k]["price"])
                          if k in case.comparable else "产品对比", choice) for k, _, _, choice in _cells(a.roles)],
               "面对不同对手，价差能否成立", "对比对象 本款的价格位置 选择条件", (26, 18, 56))
    else:
        ch.add("points", [(case.names[k], choice) for k, _, _, choice in _cells(a.roles)], "什么条件下会改选对手")


def _market(case, candidate, ch):
    a, focus = candidate.draft, candidate.thesis.weekly
    t = case.market()
    own = case.sales["P0"]
    if case.comparable:
        prices = []
        for key in ["P0", *[r.cells[0] for r in a.roles if r.cells[0] in case.comparable]]:
            sale = case.sales[key]
            if sale["previous_price"] is None or sale["previous"] is None:
                continue
            prices.append([case.names[key], money(sale["previous_price"]), money(sale["price"]),
                           amount(sale["previous"]) + "台", amount(sale["current"]) + "台",
                           position(sale["price"], own["price"]) if key != "P0" else "—"])
        ch.add("table", prices, "主要竞品的价格与销量变化", "型号 上期均价 本期均价 上期销量 本期销量 相对本款",
               (25, 15, 15, 15, 15, 15), "prices")
        ch.add("points", shares(t))
        ch.add("table", compare_weeks(t, focus), f"与{case.names[focus]}的成交差距集中在哪些周",
               "成交周 本款 重点竞品 本款相对表现 当周判断", (12, 17, 17, 21, 33), "weekly")
        change = outside_peak(t, focus, case.ledger.get("peak_week"))
        if change:
            ch.add("points", [("扣除集中成交周", change)])
        ch.add("points", [(case.names[k], line) for k, line in _cells(a.rivals)], "其他主要对手的竞争变化")
    else:
        others = [(case.names[k], money(case.sales[k]["price"]), amount(case.sales[k]["current"]) + "台")
                  for k in case.complete if k != "P0"]
        ch.add("table", others, "主要对手的成交位置", "对手 本期均价 本期销量", (48, 26, 26))
    ch.add("table", [(case.names[k], _offer(case.sales[k]), reason) for k, reason in _cells(a.others)],
           "其他值得观察的型号", "其他关注型号 本期成交 跟踪理由", (24, 17, 59))
    ch.add("focus", _cells(a.price), "价格取舍与适用条件")
    if case.comparable:
        rows = price_tests(t, case.ledger.get("scenarios", []), focus)
        if rows:
            ch.add("table", rows, columns="对照价位 成交均价变化 维持销售额所需销量 至少多卖", widths=(28, 28, 26, 18))


def compose(case: Case, candidate: Candidate) -> Report:
    s, a = candidate.thesis, candidate.draft
    opening = Chapter(title=TITLES[0], lead=_lead(_line(s.conflict), _line(s.family)))
    opening.add("points", [("主推理由", _line(s.advantage)), ("主要失单风险", _line(s.loss)),
                           ("本期优先事项", _line(s.choice))])
    chapters = [opening] + [Chapter(title=title, lead=_lead(*row.cells))
                            for title, row in zip(TITLES[1:], a.introduction, strict=True)]
    _, roles, risks, value, strength, market, action = chapters
    _comparison(case, a, roles)
    groups = OrderedDict()
    for theme, *row in _cells(a.risks):
        groups.setdefault(theme, []).append(row)
    for title, rows in groups.items():
        risks.add("table", rows, title, "选购问题 本款表现 主要竞品 什么情况下会改选", (16, 27, 29, 28))
    _value(a, value)
    _strength(case, a, strength)
    _market(case, candidate, market)
    action.add("table", _cells(a.actions), "近期行动顺序", "业务重点 下一步行动 何时调整", (18, 41, 41))
    action.add("points", [("优先补强", _line(s.priority)), ("暂缓投入", _line(s.defer))])
    action.add("table", _cells(a.watch), "哪些变化需要重新判断竞争形势",
               "重点预警 观察信号 应对措施", (21, 39, 40))
    name = case.subject
    return Report(method="sku-manager-v2", title=f"{name.get('brand') or ''}{case.label} {name['model']} 竞品分析报告 · "
                  + case.ledger["channel"], category_code=case.code, version=case.version, analysis_id=case.analysis,
                  binding=case.source_hash, chapters=chapters, evidence={k: v.refs for k, v in all_rows(candidate)},
                  sources={k: [v] for k, v in case.sources.items()},
                  measures={"ledger": digest(case.ledger), "focus": s.weekly, "primary": s.primary,
                            "challenge": s.challenge, "response": digest(candidate.model_dump())})
