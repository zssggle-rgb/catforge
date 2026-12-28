"""Render the exact full MCP report, without consulting either the graph or an expert reference."""
import argparse
from html import escape
import json
from pathlib import Path
import re

STYLE = """
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:22px}
body{background:#f1f5f5;color:#192e37;font:16px/1.85 -apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;margin:0}
header{background:#10333c;color:#fff;border-top:7px solid #21b5a3}
header div,main{max-width:1230px;margin:auto;padding:36px 42px}
h1{font-size:clamp(26px,3.1vw,39px);letter-spacing:.02em;line-height:1.45;margin:8px 0 16px}
small{font-size:14px;color:#b8e8e3}nav{display:flex;flex-wrap:wrap;gap:6px 24px;margin:0 0 24px}
nav a{color:#126c69;text-decoration:none;border-bottom:1px solid #a6cfca;font-size:14px}
section{background:white;padding:28px 34px;border:1px solid #dee8e8;margin-bottom:24px;border-radius:8px}
h2{line-height:1.45;font-size:24px;color:#0c4c52;margin:0 0 20px}p{margin:0 0 14px;overflow-wrap:anywhere}
.lead{color:#183938;padding:15px 20px;border-left:4px solid #118681;background:#edf7f5;margin:0 0 24px}
.finding{display:grid;grid-template-columns:8em minmax(0,1fr);gap:4px 16px;padding:19px 0;border-top:1px solid #dbe6e5}
.finding:last-child{padding-bottom:0}.finding h3{margin:0;color:#116f6a;font-size:16px}
.finding p,.lead p,td p{margin:0}.finding p+p,.lead p+p,td p+p{margin-top:7px}
.finding strong,.lead strong{font-size:17px;color:#133d42}.finding p:not(:first-child){color:#344d55}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th,td{text-align:left;padding:15px 14px;vertical-align:top;overflow-wrap:anywhere;line-height:1.8}
th{color:#43666d;background:#ebf0f1;font-size:14px}td{border-bottom:1px solid #dde6e6}
th:first-child,td:first-child{width:19%;color:#144e51;font-weight:600}tr:nth-child(even){background:#fafcfc}
footer{font-size:14px;color:#557477;margin-top:18px}footer a{color:#126c69}
@media(max-width:760px){header div,main{padding:22px 14px}.finding{grid-template-columns:1fr}section{padding:20px 16px}
h2{font-size:21px}table,tbody,tr,td{display:block;width:100%}th{display:none}td,td:first-child{width:auto;padding:4px 0;border:0}
tr{padding:14px 0;border-top:1px solid #cbdede}td:before{content:attr(data-label);display:block;font-size:13px;color:#5b7b7a}}
@media print{header,body,section{background:white;color:black}header div,main,section{padding:6px}small{color:#315354}
header,section{border:0}nav,footer a{display:none}section{break-before:page}section:first-of-type{break-before:auto}
tr,.lead,.finding{break-inside:avoid}h2{break-after:avoid}body{font-size:11pt}td,th{padding:8px}}
"""


def period(bounds):
    def label(value):
        return re.sub(r"^(\d{2})W(\d+)$", r"20\1 年第 \2 周", value)
    return " 至 ".join(map(label, bounds))


def report_filename(raw, category=""):
    """Name a standalone report after the subject, with a filesystem-safe model."""
    subject = next((s for s in raw["subjects"] if s.get("role") == "own"), None)
    if not subject or not subject.get("model"):
        raise ValueError("缺少主品型号")
    brand = subject.get("brand") or ""
    parts = (brand + category, subject["model"], "竞品分析报告")
    name = "-".join(p.strip() for p in parts if p.strip())
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', lambda m: "／" if m[0] == "/" else "-", name) + ".html"


def paragraphs(text, *, headline=False):
    """Preserve each sentence, including decimal points, quotes and model numbers."""
    sentences = re.split(r'(?<=[。！？])(?=[^”’」』）\s])', text)
    result = []
    for i, sentence in enumerate(sentences):
        content = escape(sentence)
        if headline and i == 0:
            content = f"<strong>{content}</strong>"
        result.append(f"<p>{content}</p>")
    return "".join(result)


def table(data):
    columns = data["columns"]
    head = "".join(f"<th scope=col>{escape(k)}</th>" for k in columns)
    body = ""
    for row in data["rows"]:
        cells = "".join(f'<td data-label="{escape(k)}">{paragraphs(v) if i else escape(v)}</td>'
                        for i, (k, v) in enumerate(zip(columns, row, strict=True)))
        body += "<tr>" + cells + "</tr>"
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def section_content(section, chapter, number):
    body, grid = section["body"], section.get("table")
    if body and chapter:
        # Older replies moved the first row into body. Recover it only when the
        # complete original row and the remaining table agree with the reply.
        first, *rest = [list(r[:3]) for r in chapter]
        old_body = first[0] + "　" + first[1].rstrip("。") + "。" + first[2]
        if body == old_body:
            if not grid and not rest:
                from catforge_gtm.sku_desk import HEADINGS
                body, grid = "", dict(columns=HEADINGS[number - 1], rows=[first])
            elif grid and rest and grid["rows"][:len(rest)] == rest:
                # Additional comparisons may have been appended after review.
                body, grid = "", dict(grid, rows=[first, *grid["rows"]])
    intro = f'<div class="lead">{paragraphs(body, headline=True)}</div>' if body else ""
    return intro + (table(grid) if grid else "")


def render(raw, *, decision=None, category=""):
    if decision is not None:
        from ops.sku_decision_report import compose, to_html
        return to_html(compose(raw, decision, category), raw["scope"], STYLE, period)
    report, scope = raw["report"], raw["scope"]
    if raw["view"] != "sku_report" or len(report["sections"]) != 8:
        raise ValueError("需要完整的单款竞品报告")
    title = escape(report["title"])
    intro = "".join(f'<div class="finding"><h3>{escape(f["title"])}</h3>'
                    f'<div>{paragraphs(f["text"], headline=True)}</div></div>'
                    for f in report["findings"])
    contents = ""
    nav = ""
    business = raw.get("data", {}).get("sku_report", {}).get("business") or {}
    chapters = (business.get("desk") or {}).get("chapters", {})
    for n, section in enumerate(report["sections"], 1):
        heading = escape(section["title"])
        nav += f'<a href="#s{n}">{heading}</a>'
        content = section_content(section, chapters.get(str(n)), n)
        contents += f'<section id="s{n}"><h2>{heading}</h2>{content}</section>'
    notes = "".join(f"<p>{escape(t)}</p>" for t in raw.get("gaps", []))
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>{STYLE}</style></head>
<body id="top"><header><div><small>产品管理　 /　 竞品洞察</small><h1>{title}</h1>
<small>本期　{escape(period(scope["current"]))}　　上期　{escape(period(scope["previous"]))}</small></div></header>
<main><nav>{nav}</nav><section><h2>核心竞争判断</h2><div class="lead">{paragraphs(raw["summary"], headline=True)}</div>
{intro}</section>{contents}<footer>{notes}<a href="#top">返回目录 ↑</a></footer></main></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--category-label", default="")
    parser.add_argument("--decision", type=Path, help="同版六章业务分析结果")
    args = parser.parse_args()
    raw = json.loads(args.source.read_bytes())
    target = args.target / report_filename(raw, args.category_label) if args.target.is_dir() else args.target
    html = render(raw, decision=json.loads(args.decision.read_bytes()) if args.decision else None,
                  category=args.category_label)
    with target.open("x", encoding="utf-8") as output:
        output.write(html)
