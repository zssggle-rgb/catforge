"""Standalone private review page. All SKU data remains in the exported file."""

import html
import json


def render(meta, records, markets, summary):
    payload = {}
    for k, r in records.items():
        contexts = {}
        for g, c in r["context"].items():
            contexts[g] = [
                c["peers"],
                round(c["factor"], 3),
                c["comparable_features"],
                [
                    [
                        p["sku"],
                        round(p["price"], 2),
                        round(p["reference_units"], 1),
                        p["pressure"],
                        p["feature_vote"],
                        [m["metric"] for m in p["metrics"]],
                    ]
                    for p in c["rivals"][:5]
                ],
            ]
        payload[k] = [
            r["model"],
            r["units"],
            round(r["price"], 2),
            r["status"],
            r["leaders"],
            r["changes"],
            contexts,
            {
                b: [
                    a["prior"],
                    a["share"],
                    a["low"],
                    a["high"],
                    round(a["expected_units"], 2),
                    a["units"],
                    a["cents"],
                    a["group"],
                    a["evidence"]["why"],
                    a["evidence"]["where"],
                    a["evidence"].get("target", ""),
                    a["evidence"].get("flags", []),
                ]
                for b, a in r["markets"].items()
            },
        ]
    names = {b: m["name"] for b, m in markets.items()}
    data = json.dumps(
        [names, payload], ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("<", "\\u003c")
    rows = "".join(
        f"<tr><td>{b}</td><td>{html.escape(m['name'])}</td><td>{m['sku']}</td><td>{m['covered']:,}</td><td>{m['prior']:,}</td><td>{m['units']:,}</td><td>{m['cents'] / 1000000:,.2f}</td></tr>"
        for b, m in markets.items()
        if m["sku"]
    )
    return (
        PAGE.replace("{{PERIOD}}", html.escape(meta["period"]))
        .replace("{{N}}", str(summary["skus"]))
        .replace("{{Q}}", f"{summary['units']:,}")
        .replace("{{ROWS}}", rows)
        .replace("{{DATA}}", data)
    )


PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>空调价值战场销量分配</title><style>
*{box-sizing:border-box}body{max-width:1200px;margin:28px auto;padding:0 20px 50px;color:#182c37;background:#f6f8f9;font:15px/1.65 system-ui,sans-serif}h1,h2{color:#123d40}section,details{background:white;border:1px solid #c9d6d7;padding:14px 18px;margin:12px 0;border-radius:7px}summary{cursor:pointer;font-weight:650}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:5px;text-align:right;border-bottom:1px solid #e1e8e7}td:first-child,td:nth-child(2),th:first-child,th:nth-child(2){text-align:left}.scroll{overflow:auto}small{color:#425967}input,select{padding:7px;margin:0 8px 8px 0;max-width:100%}p{margin:7px 0}h3{margin:14px 0 0}</style>
<h1>空调价值战场销量分配</h1><p>{{PERIOD}} · {{N}} 款 · {{Q}} 台 · 两渠道合计</p><section><h2>战场容量</h2><p>覆盖台数包含跨场重复。估计台数、销额可跨场加总。</p><div class="scroll"><table><thead><tr><th>战场</th><th>名称</th><th>款数</th><th>覆盖台数</th><th>定位初分</th><th>估计台数</th><th>销额万元</th></tr></thead><tbody>{{ROWS}}</tbody></table></div></section>
<section><h2>逐款核对</h2><label>型号或品牌 <input id="query" type="search"></label><label>战场 <select id="market"><option value="">全部</option></select></label><label>判断 <select id="status"><option value="">全部</option></select></label><p id="count"></p><div id="list"></div></section>
<script type="application/json" id="data">{{DATA}}</script><script>
const [names,rows]=JSON.parse(document.getElementById('data').textContent),q=document.getElementById('query'),m=document.getElementById('market'),s=document.getElementById('status'),list=document.getElementById('list');
const el=(tag,txt)=>{const n=document.createElement(tag);if(txt!=null)n.textContent=txt;return n},pct=x=>(x*100).toFixed(1)+'%',nf=x=>x.toLocaleString('zh-CN');
for(const [b,n] of Object.entries(names))m.add(new Option(b+' '+n,b));
for(const a of [...new Set(Object.values(rows).map(x=>x[3]))].sort())s.add(new Option(a,a));
function detail(box,r){if(box.childElementCount>1)return;const [model,units,price,status,lead,changes,ctx,ms]=r;
box.append(el('p','成交均价 '+nf(price)+' 元。基准第一 '+lead.join('、')+'。'));
if(changes.length)box.append(el('p','第一名在以下情景发生变化：'+changes.join('，')));
for(const [b,a] of Object.entries(ms)){
 const [p,w,l,h,expected,u,cent,g,why,src,target,flags]=a,c=ctx[g];
 box.append(el('h3',b+' '+names[b]),el('p','定位初分 '+pct(p)+' → '+pct(w)+'，估计 '+nf(expected)+' 台，整台对账 '+nf(u)+' 台，销额 '+nf(cent/100)+' 元。情景范围 '+pct(l)+'–'+pct(h)+'。'),
 el('p',why+' · '+src+(target?'。目标客群依据：'+target:'')+(flags.length?'。复核：'+flags.join('、'):'')),
 el('small','同用途近价竞品 '+c[0]+' 款，其中卖点可同口径比较 '+c[2]+' 款。校正系数 '+c[1]+'。'));
 for(const [key,pr,ref,pressure,v,metrics] of c[3])box.append(el('p','↳ '+(rows[key]?.[0]||key)+' · '+key+' · '+pr+' 元 · 定位初分参考 '+nf(ref)+' 台 · 对手强度 '+pressure+' · '+(v===null?'卖点比较未知':metrics.join('、'))));
}}
function draw(){list.replaceChildren();let n=0;for(const [k,r] of Object.entries(rows).sort((a,b)=>b[1][1]-a[1][1])){
if(!(k+' '+r[0]).toLowerCase().includes(q.value.trim().toLowerCase())||(m.value&&!r[7][m.value])||(s.value&&s.value!==r[3]))continue;
const box=el('details');box.append(el('summary',k+'  '+r[0]+'  ·  '+nf(r[1])+' 台  ·  '+r[3]));box.ontoggle=()=>{if(box.open)detail(box,r)};list.append(box);n++;}document.getElementById('count').textContent=n+' 款，按整机销量由高到低排列。'}
q.oninput=draw;m.onchange=draw;s.onchange=draw;draw();
</script></html>"""
