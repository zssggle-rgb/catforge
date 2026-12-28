"""Compose the product manager's report from checked decisions and the trading ledger."""
from __future__ import annotations

from html import escape
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, Field

from ops.sku_decision import VERSION, Decision, check, digest, task, verify
from ops.sku_decision_market import (
    amount, changes, compare_weeks, money, outside_peak, outside_rivals, pair,
    position, price_tests, shares,
)

TITLES = ("核心竞争判断", "第一章 竞争态势与重点竞品", "第二章 产品对比与重点风险", "第三章 用户价值分析",
          "第四章 卖点称重与核心竞争力分析", "第五章 量价对比与竞争变化", "第六章 竞争预警与行动建议")


class Block(BaseModel):
    kind: Literal["table", "points", "focus", "more", "note"]
    heading: str = ""
    columns: list[str] = Field(default_factory=list)
    widths: list[int] = Field(default_factory=list)
    style: str = ""
    rows: list[list[str]]


class Chapter(BaseModel):
    title: str
    lead: tuple[str, str]
    blocks: list[Block] = Field(default_factory=list)

    def add(self, kind, rows, heading="", columns="", widths=(), style=""):
        data = [list(r) for r in rows]
        if not data:
            return
        names = columns.split() if columns else []
        if kind == "table":
            check(all(len(r) == len(names) for r in data), "明细宽度与表头不符")
            check(not widths or len(widths) == len(names) and sum(widths) == 100, "列宽错误")
        self.blocks.append(Block(kind=kind, heading=heading, columns=names, widths=widths, rows=data, style=style))


class Report(BaseModel):
    method: str = VERSION
    title: str
    category_code: str
    version: str
    analysis_id: str
    binding: str
    confidence: str = "conditional"
    chapters: list[Chapter]
    evidence: dict[str, list[str]]
    sources: dict[str, list[str]]
    measures: dict[str, str]


def _group(t, chapter):
    return [(key, row) for key, row in t["依据"].items() if key.partition(".")[0] == str(chapter)]


def _visible(lines):
    return [r[:-1] for r in lines]


def _value(ch, a):
    name, use, difference, _ = a.high
    ch.add("focus", [(name, use)], "高价值卖点")
    ch.add("points", [("与竞品的差别", difference)])
    ch.add("table", _visible(a.basic), "门槛卖点", "卖点 同档产品的共同能力 单独主推的局限", (20, 40, 40))
    ch.add("table", _visible(a.latent), "待激活卖点", "已有卖点 用户得到的便利 最合适的展示方式", (20, 37, 43))
    ch.add("table", [(kind + "\n" + feature, gap, remedy) for kind, feature, gap, remedy, _ in a.improve],
           "需补强的卖点", "补强重点 与竞品的差距 具体改进建议", (20, 36, 44), "fixes")


def _strength(ch, t, a):
    ch.add("table", _visible(a.weights), "不同家庭的卖点优先级",
           "家庭需求 首要购买理由 其次看什么 价值有限的卖点", (20, 27, 26, 27))
    ch.add("points", [("竞争判断", a.topic[1])], a.topic[0])
    primary, rest = [], []
    for key, (question, facts, consequence, _) in _group(t, 4):
        group = primary if key in a.topic[-1] else rest
        group.append([question, facts + "\n" + consequence])
    ch.add("points", primary or rest)
    if primary:
        ch.add("more", rest, style="其他使用条件与竞品差异")
    ch.add("focus", [a.combo[:2]], "哪些卖点组合起来更有价值")
    ch.add("table", [r[:3] for _, r in _group(t, 6)], columns="使用场景 组合价值与竞品回应 成立条件",
           widths=(20, 40, 40))
    sales = t["成交"]
    rows = [(t["型号"][k], position(sales["P0"]["price"], sales[k]["price"]), decide)
            for k, _, _, decide, _ in a.roles if k in t["成交完整"]]
    ch.add("table", rows, "面对不同对手，价差能否成立", "对比对象 本款的价格位置 什么情况下值得选本款",
           (24, 19, 57))


def _trading(ch, t, a, ledger):
    names, sales = t["型号"], t["成交"]
    own = sales["P0"]
    keys = ["P0"] + [k for k, *_ in a.roles if k in t["成交完整"]]
    prices = []
    for k in keys:
        s = sales[k]
        if s.get("previous_price") is None or s.get("previous") is None:
            continue
        prices.append([names[k], money(s["previous_price"]), money(s["price"]), amount(s["previous"]) + "台",
                       amount(s["current"]) + "台", position(s["price"], own["price"]) if k != "P0" else "—"])
    ch.add("table", prices, "主要竞品的价格与销量变化", "型号 上期均价 本期均价 上期销量 本期销量 相对本款",
           (25, 15, 15, 15, 15, 15), "prices")
    ch.add("points", shares(t))
    if a.focus:
        opponent = names[a.focus]
        ch.add("table", compare_weeks(t, a.focus), f"与{opponent}的成交差距集中在哪些周",
               "成交周 本款 重点竞品 本款相对表现 当周判断", (12, 17, 17, 21, 33), "weekly")
        insight = outside_peak(t, a.focus, ledger.get("peak_week"))
        if insight:
            ch.add("points", [("扣除集中成交周", insight)])
    review = [(names[k], changes(t, k)) for k in keys[1:] if k != a.focus]
    ch.add("points", [(name, text) for name, text in review if text], "其他主要对手的竞争变化")
    ch.add("table", outside_rivals(t), "其他值得观察的型号", "其他关注型号 本期成交 跟踪理由", (24, 17, 59))
    tests = price_tests(t, ledger.get("scenarios", []), a.focus)
    if tests:
        ch.add("table", tests, "价格调整的成交条件", "对照价位 成交均价变化 维持销售额所需销量 至少多卖",
               (28, 28, 26, 18))
        ch.add("note", [["试价还需核算让利、送装补贴和新增订单毛利。"]])


def compose(raw, response, category="") -> Report:
    t = task(raw)
    a = Decision.model_validate(response)
    verify(t, a)
    check("P0" in t["成交完整"], "本款没有可比成交")
    x = raw["data"]["sku_report"]
    subject = next(p for p in raw["subjects"] if p["role"] == "own")
    check(subject["sku"] == x["products"][0]["sku"], "报告主品错配")
    title = f"{subject['brand']}{category} {subject['model']} 竞品分析报告 · {t['渠道']}"
    start = t["依据"]["0.1"]
    leads = [start[1:3], *(r[:2] for r in a.leads)]
    sections = [Chapter(title=n, lead=lead) for n, lead in zip(TITLES, leads, strict=True)]
    opening, roles, risk, value, strength, market, actions = sections
    opening.add("points", [(label, t["依据"][key][1]) for label, key in
                            (("主要竞争压力", "0.2"), ("主推理由", "0.3"), ("本期优先事项", "0.5"))])
    roles.add("table", [(t["型号"][k], label, pair(t["成交"][k]) if k in t["成交完整"] else "产品对标", reason)
                        for k, label, reason, _, _ in a.roles], columns="主要竞品 竞争角色 本期成交 为什么要关注",
              widths=(23, 19, 17, 41), style="roles")
    for group in a.groups:
        risk.add("table", _visible(group.rows), group.title, "选购问题 本款表现 主要竞品 可能失去哪些顾客",
                 (17, 27, 28, 28))
    risk.add("more", [(t["依据"][k][0], "\n".join(t["依据"][k][1:3])) for k in a.extra],
             style="其他选购问题")
    _value(value, a)
    _strength(strength, t, a)
    _trading(market, t, a, x["price_volume_analysis"])
    actions.add("table", [r[:3] for _, r in _group(t, 8) if not r[0].startswith(("持续观察", "每周"))],
                "近期行动顺序", "业务重点 下一步行动 何时调整", (18, 41, 41))
    actions.add("table", _visible(a.watch), "哪些变化需要重新判断竞争形势",
                "重点预警 观察信号 应对措施", (21, 39, 40))
    check(not any(re.search(r"缺报|未上报|原稿全文|模型生成|候选卖点|数据核验|榜外不并入|缺[0-9]{2}W", text)
                  for ch in sections for text in (*ch.lead, *(cell for block in ch.blocks for row in block.rows
                                                               for cell in row))), "报告混入过程说明")
    refs = {key: r[-1] for key, r in a.items()}
    refs.update(opening=["0.1", "0.2", "0.3", "0.5"], extra=a.extra)
    for n in (4, 6, 7, 8):
        refs[f"desk.{n}"] = [k for k, _ in _group(t, n)]
    return Report(title=title, version=raw["version"], category_code=t["品类"], analysis_id=raw["analysis_id"],
                  binding=t["binding"], chapters=sections, evidence=refs,
                  sources={k: [x["business"]["desk_references"][r] for r in row[-1]]
                           for k, row in t["依据"].items()},
                  measures={"ledger": digest(x["price_volume_analysis"]), "focus": a.focus,
                            "response": digest(response)})


def _paragraphs(s):
    return "".join(f"<p>{escape(part)}</p>" for part in re.split(r"\n|(?<=[。！？])(?=[^”’」』）\s])", s) if part)


def _table(block):
    head = "".join(f'<th scope="col">{escape(h)}</th>' for h in block.columns)
    widths = "".join(f'<col style="width:{n}%">' for n in block.widths)
    rows = []
    for row in block.rows:
        cells = []
        for i, (name, val) in enumerate(zip(block.columns, row, strict=True)):
            if i:
                content = _paragraphs(val)
            elif block.style == "fixes":
                label, _, feature = val.partition("\n")
                content = f"<strong>{escape(label)}</strong><br>{escape(feature)}"
            else:
                content = escape(val).replace("\n", "<br>")
            cells.append(f'<td data-label="{escape(name)}">{content}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<table class="{escape(block.style)}"><colgroup>{widths}</colgroup><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def _render_block(b):
    if b.kind == "table":
        return _table(b)
    if b.kind == "note":
        return f'<p class="note">{escape(b.rows[0][0])}</p>'
    if b.kind == "focus":
        name, detail = b.rows[0]
        return f'<div class="focus"><h4>{escape(name)}</h4>{_paragraphs(detail)}</div>'
    cells = "".join(f"<div><dt>{escape(k)}</dt><dd>{_paragraphs(v)}</dd></div>" for k, v in b.rows)
    body = f'<dl class="points">{cells}</dl>'
    return f'<details><summary>{escape(b.style)}</summary>{body}</details>' if b.kind == "more" else body


def to_html(report: Report, scope, style, period):
    css = style + Path(__file__).with_name("sku_decision.css").read_text(encoding="utf-8")
    nav = "".join(f'<a href="#s{i}">{escape(h)}</a>' for i, h in enumerate(TITLES[1:], 1))
    title = escape(report.title)
    parts = [f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>{css}</style></head>
<body id="top"><header><div><small>产品管理　 /　 竞品洞察</small><h1>{title}</h1>
<small>本期　{escape(period(scope['current']))}　　上期　{escape(period(scope['previous']))}</small></div></header>
<main><nav aria-label="报告目录">{nav}</nav>"""]
    for i, ch in enumerate(report.chapters):
        head, detail = ch.lead
        parts.append(f'<section id="s{i}"><h2>{escape(ch.title)}</h2><div class="lead">'
                     f'<p><strong>{escape(head)}</strong></p>{_paragraphs(detail)}</div>')
        counter = 0
        for b in ch.blocks:
            if b.heading:
                counter += 1
                parts.append(f'<h3 id="s{i}-{counter}"><span>{i}.{counter}</span>{escape(b.heading)}</h3>')
            parts.append(_render_block(b))
        parts.append("</section>")
    parts.append('<footer><a href="#top">返回目录 ↑</a></footer></main></body></html>')
    return "\n".join(parts)
