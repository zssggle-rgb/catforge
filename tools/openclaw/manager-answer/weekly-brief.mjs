import {weeklyFacts} from "./weekly-facts.mjs";

const labels=["经营表现","竞争威胁","双方价值与取舍","卖点要不要调","价格要不要调"];
const direction={growth:"份额增长",recovery:"恢复中，仍低于此前四周",pressure:"份额承压",
  observe:"方向尚不稳","check-scope":"固定组与全部已报产品方向不一致"};
const pct=x=>x==null?"未知":x.toFixed(2)+"%";
const trend=t=>pct(t.market.recent.early)+"→"+pct(t.market.recent.late);
const money=x=>x==null?"未知":x.toFixed(2)+"元";
const gap=x=>x==null?"未知":(x>0?"+":"")+money(x);
const quote=x=>"「"+x+"」";

function describe(p) {
  const {market,observed}=p.trend;
  let text=direction[p.kind]+" "+trend(p.trend);
  if (p.kind==="check-scope") text+="（全部已报产品"+trend({market:observed})+"）";
  else if (market.recent.sensitive.length) text+="（单周敏感）";
  if (p.alert) text+="，末两周"+market.recent.weekly.slice(-2).map(pct).join("→");
  return text;
}

function results({own,aggregate,risks,gains,conflicts,reversal,inside}) {
  const {totals,market}=own.trend;
  const history=market.prior==null?"":"，此前四周"+pct(market.prior);
  const sales=totals.join("→")+"台";
  const mix=aggregate?"。可比同门含本款合计"+trend(aggregate):"";
  const others=[...new Set([...risks,...conflicts,...gains,reversal,inside].filter(Boolean))];
  const evidence=others.map(p=>p.model+" "+describe(p)+(p.kind==="pressure" || p.kind==="recovery" ?
    "，此前四周"+pct(p.trend.market.prior):"")+(p===reversal ?
    "，本款减该款均价差"+p.gaps.map(gap).join("→"):""));
  return sales+"，"+describe(own)+history+mix+"。"+(evidence.length?evidence.join("。")+"。":"缺可比同门。");
}

function threats({peers,own,counter}) {
  if (!peers.length) return "没有同口径的外部对手数据，威胁待核。";
  return peers.map(p=>{
    const reading=p.delta<=0 ? "未见份额上升的外部对手，跟踪当前大盘占比较高的" :
      p.kind==="check-scope" ? "两种口径分歧，先核对" :
      p.kind==="observe" ? "上升信号尚不稳定，观察" :
      own.kind==="pressure" ? "本款失份额，优先防守" : "增长对手，跟踪";
    const {weekly}=p.trend.market.recent;
    return reading+p.model+"，"+describe(p)+"，去掉末周后为"+pct(weekly[2])+"。";
  }).join("")+(counter?"另看"+counter.model+"，"+trend(counter.trend)+"，压力方向不同。":"");
}

// Rank already reviewed evidence, never infer a missing feature or a technical
// advantage from a different metric, a marketing superlative or an absent link.
function evidence(book) {
  const candidates=[];
  for (const link of book.links) {
    const reason=book.reasons.find(r=>r.id===link.reason && r.refs.includes(link.ref));
    const text=book.quotes.find(q=>q.id===link.ref)?.value;
    if (!link.name || !reason || !text || text.length>96) continue;
    candidates.push({...link,text,role:reason.role});
  }
  const rank=x=>["核心","重要","辅助"].indexOf(x.role);
  return candidates.filter(c=>rank(c)>=0).sort((a,b)=>rank(a)-rank(b) ||
    Number(/\d/u.test(b.text))-Number(/\d/u.test(a.text)) ||
    a.text.length-b.text.length || a.ref.localeCompare(b.ref) || a.id.localeCompare(b.id));
}

// The same graph axis can contain evidence for different clauses. Only
// describe a shared theme if both excerpts also name part of that theme.
function anchors(a,b) {
  if (a.id!==b.id || a.name!==b.name) return false;
  const terms=a.name.matchAll(/(?=([\p{L}]{2}))/gu);
  return [...terms].some(([,t])=>a.text.includes(t) && b.text.includes(t));
}

function values(subject,other,priceGap) {
  const left=evidence(subject),right=evidence(other);
  const common=left.find(a=>a.role==="核心" && right.some(b=>b.role==="核心" && anchors(a,b)));
  const paired=common && right.find(b=>b.role==="核心" && anchors(common,b));
  const a=common ?? left[0], b=paired ?? right[0];
  const both=common ? "双方都讲"+common.name : "两款宣传侧重分别看";
  const lines=a && b ? both+"，本款"+quote(a.text)+"，对方"+quote(b.text) :
    "缺双方可核原文，优劣待核";
  const settings=[];
  for (const x of subject.parameters) {
    const y=other.parameters.find(v=>v.field===x.field && v.label===x.label);
    if (!y || !x.label || ![x.value,y.value].some(v=>["无","否"].includes(v))) continue;
    if (x.value!==y.value) settings.push(x.label+"分别为"+x.value+"、"+y.value);
    else if (x.value==="无") settings.push(x.label+"均为无");
  }
  const details=settings.length?"。"+settings.join("，"):"";
  const condition=common && priceGap>0 ? "共同主张不足以解释溢价。" : "";
  const difference=priceGap==null?"":priceGap===0?"后两周同价。":
    "后两周本款"+(priceGap>0?"贵":"便宜")+money(Math.abs(priceGap))+"。";
  return other.model+"｜"+difference+lines+details+"。"+condition;
}

function promotion(subject,others,pressure) {
  const rows=evidence(subject).filter(x=>x.role!=="辅助");
  if (!rows.length) return "缺可核的主要利益原文，先保留现有表达。";
  const references=others.flatMap(evidence);
  const shared=new Set(rows.filter(x=>references.some(y=>anchors(x,y))).map(x=>x.id));
  const primary=rows.filter(r=>r.role===rows[0].role);
  const first=primary.find(r=>!shared.has(r.id) && /\d/u.test(r.text) && !r.text.endsWith("%")) ??
    primary.find(r=>!shared.has(r.id)) ?? rows[0];
  const next=rows.filter(r=>r.id!==first.id && r.ref!==first.ref && r.text!==first.text);
  const second=next.find(r=>!shared.has(r.id) && r.role===first.role) ?? next[0];
  const show=r=>quote(r.text);
  return (pressure?"建议先试换首屏，验证":"保留主线，突出")+show(first)+
    (second?"，再用"+show(second)+"说明选购条件":"")+"。"+
    (references.some(y=>anchors(first,y))?"也有对照款宣传首项利益，重点讲具体条件。":"仅作为本款选择理由，不宣称独有。");
}

function pricing({own,reference:p}) {
  const base="本款成交均价"+own.prices.map(money).join("→")+"。";
  if (!p || p.gaps[1]==null) return base+"缺可比价差，调价待核。";
  const compare="本款减"+p.model+"为"+p.gaps.map(gap).join("→")+"。";
  if (own.kind==="check-scope") return base+compare+"先核份额口径，暂缓改价。";
  if (own.kind!=="pressure") return base+compare+(own.kind==="recovery"?
    "先守恢复，未回历史水平，不据此提价。":"未见稳定失份额，维持标价，观察下个完整周期。");
  if (p.gaps[1]<=0) return base+compare+"已不贵仍失份额，先改表达，不追降。";
  if (!["growth","recovery"].includes(p.kind))
    return base+compare+"价高但对方未稳定走强，先看下期，不跟价。";
  return base+compare+"低价替代走强。本周核实同渠道到手权益，若下期仍价高且丢份额，做小范围价格试验，暂不全面降价。";
}

function channelFacts(row) {
  if (!row.own) return ["本款缺可比基线，销量和份额趋势未知。","竞争待核。","不跨渠道补比较。","暂缓改动。","暂缓调价。"];
  const subject=row.products.find(x=>x.sku===row.sku);
  const comparisons=[...new Set([row.inside,...row.peers,row.reversal].filter(Boolean))];
  const others=comparisons.map(x=>row.products.find(p=>p.sku===x.sku));
  const facts=others.map((x,i)=>values(subject,x,comparisons[i].gaps[1]));
  return [results(row),threats(row),facts.join("\n") || "缺可比对象，优劣待核。",
    promotion(subject,others,row.own.kind==="pressure"),pricing(row)];
}

export function weeklyBrief(result,ledger) {
  const rows=weeklyFacts(ledger);
  const {weeks,segment}=rows[0].scope;
  const headline=ledger.own.identity.model+" · "+rows.map(r=>r.channel+
    (r.own?direction[r.own.kind]:"待核")).join("，")+"。"+segment+"，固定组销量份额，"+
    weeks.slice(4,6).join("–")+" 对 "+weeks.slice(6).join("–")+"。";
  const answers=rows.map(channelFacts);
  const sections=labels.map((label,i)=>({label,importance:"重点",
    body:rows.map((r,j)=>r.channel+"｜"+answers[j][i]).join("\n")}));
  sections.push({label:"判断边界",importance:"详情",body:"仅限本款关联的可比产品。份额此消彼长不能证明销量转移。"+
    "引文来自宣传资料，条件不同不能直接排性能高低。成交均价不代表官方调价或消费者愿付。"});
  const report=[headline,...sections.map(s=>s.label+"　"+s.body)].join("\n\n");
  const risks=[...new Set(rows.flatMap(r=>r.risks?.map(x=>x.model)??[]))];
  const action=rows.every(r=>!r.own)?"补齐本品同口径周数据后再判断。":rows.some(r=>r.own?.kind==="pressure") ?
    "先处理失份额渠道。对照同一名单复看下一期销量、份额与价差，再决定是否扩大试验。" :
    risks.length?"本款不急于重排。优先复核同门"+risks.join("、")+"在承压渠道的价差与购买理由，不用组合增长替单款背书。":
    "按渠道复看下期份额与主要替代款，单周反转不直接改变资源安排。";
  return {...result,headline,sections,report,action,actionSource:"default",text:report+"\n\n"+action,
    decision:{method:"weekly-five-v1",status:rows.some(r=>r.own)?"supported":"limited",analysis:ledger.analysis_id}};
}
