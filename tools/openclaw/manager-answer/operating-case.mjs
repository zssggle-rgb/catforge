// Same scope and direction as the approved purchase study. Neither value
// research nor a recent price movement confers permission to experiment.
import { createHash } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { preparePurchases, readStudy } from "./purchase-study.mjs";
import { channelFacts, labels, pairScope } from "./action-options.mjs";
import { identifyIssues } from "./operating-priority.mjs";
import { trendFacts } from "./operating-trends.mjs";
import { choiceView, weeklyChoices } from "./operating-choices.mjs";

export const fingerprint = obj => createHash("sha256").update(JSON.stringify(obj)).digest("hex");
const round = v=>Number.isFinite(v) ? +v.toFixed(2) : null;
const show = v=>v ?? "未知";
const chain = xs=>xs?.map(show).join("→") ?? "未知";
const directions = {sibling:"同门",peer:"外部"};
const duties = {...labels, value:"验证选购取舍",conditions:"核实成交权益与可售条件"};
const axes = {entry:"共同入围",choice:"改选假设",premium:"升级假设"};

// An optional server-side asset. Its path and digest never come from a prompt.
export function studyIndex(bytes,digest) {
  if (createHash("sha256").update(bytes).digest("hex")!==digest) throw Error("购买比较批次不符");
  const rows=new Map();
  for (const line of bytes.toString().trim().split("\n")) {
    const r=JSON.parse(line);
    if (typeof r.id!=="string" || rows.has(r.id)) throw Error("购买比较回执编号无效或重复");
    rows.set(r.id,r);
  }
  return rows;
}

function recent(panel, scope, peer) {
  const k = scope.goal==="销额" ? "revenue" : "units";
  return scope.weeks.slice(-4).map((week, i)=>{
    const a=panel.series[scope.sku][i+4], b=panel.series[peer][i+4], t=panel.totals[i+4];
    return {week, gap:+a.units && +b.units ? round(a.revenue/a.units-b.revenue/b.units) : null,
      share:+t[k] ? round(100*a[k]/t[k]) : null, mix:round(100*a[k]/(+a[k]+ +b[k]))};
  });
}

// Test the direction of a price story against every adjacent complete
// observation. Do not cherry-pick a pair of weeks, impute holes or infer causes.
export function priceChecks(series) {
  const checks=[];
  for (let k=1;k<series.length;k++) {
    const a=series[k-1], b=series[k];
    if (![a.gap,b.gap,a.share,b.share].every(Number.isFinite) || a.gap===b.gap) continue;
    const down=b.gap<a.gap;
    const fixed=down ? b.share<=a.share : b.share>=a.share;
    const internal=[a.mix,b.mix].every(Number.isFinite) && (down ? b.mix<=a.mix : b.mix>=a.mix);
    if (!fixed && !internal) continue;
    const label=down ? "相对成交价下降" : "相对成交价上升";
    const contrary=down ? "未升" : "未降";
    const which=[fixed && "固定组份额",internal && "双款内部占比"].filter(Boolean);
    checks.push(a.week+"→"+b.week+" "+label+"，"+which.join("与")+contrary);
  }
  return checks;
}

function readReceipt(pair, row) {
  if (!row) return null;
  // Never trust a derived hypothesis without replaying its original citations.
  if (row.id!==pair.key || !Array.isArray(row.attempts) || ![1,2].includes(row.attempts.length))
    throw Error("比较回执版本错误");
  const answer=JSON.parse(row.attempts.at(-1).replace(/^```(?:json)?\s*|\s*```$/gu,""));
  const result=readStudy(pair,answer);
  if (!isDeepStrictEqual(result,row.result)) throw Error("比较回执与原答不符");
  return result;
}

function material(pair, study, add) {
  const {a,b}=pair;
  const unit = (p,k)=>{
    const u=p.uses[k];
    return {sku:p.sku, code:k, role:u.role, benefit:u.benefit,
      refs:[...new Set(u.paths.flatMap(path=>path.evidence))]};
  };
  // Retain the individual reasons even if they weren't prioritised by the study.
  const reasons = Object.fromEntries([a,b].flatMap(p=>Object.keys(p.uses).map(k=>[k,unit(p,k)])));
  const put = (kind,text,keys,extra={}) => add({kind,sku:b.sku,text,keys,...extra});
  put("profile","本款定位 "+(a.position ?? "未知")+" / 对照定位 "+(b.position ?? "未知"),[]);
  if (study) {
    for (const kind of Object.keys(axes)) for (const item of study[kind]) {
      const equal=item.counter.equalFields.map(f=>f.label+"均登记"+f.a);
      const titles=item.counter.commonTitles.map(t=>t.text);
      put(kind,axes[kind]+" · "+item.hypothesis,[...item.left,...item.right],
        {status:item.status,verify:item.verify,common:[...equal,...titles],applicable:item.applicable});
    }
    put("doubt","撤回假设 · "+study.doubt,[]);
  }
  return reasons;
}

export function operatingCase(ctx, inputs, receipts=new Map()) {
  const {scope}=ctx, own=scope.sku;
  const trends=trendFacts(inputs,scope);
  const plan=preparePurchases(ctx,inputs);
  const evidence={}, work={}, reasons={}, studies={}, withheld=[];
  const add=item=>{evidence["E"+(Object.keys(evidence).length+1)]=item;};
  const offer=(action,channel,sku,trend,ref)=>{
    const name=duties[action];
    const label=[channel,sku!==own ? ctx.products[sku] : null,name].filter(Boolean).join(" · ");
    work["W"+(Object.keys(work).length+1)]={action,channel,sku,trend,label,ref};
  };
  for (const panel of inputs.panels) {
    const channel=panel.channel;
    const options=Object.values(ctx.options).filter(o=>o.channel===channel);
    const anchor=options.find(o=>o.sku===own);
    if (!anchor) continue;
    const {trend}=anchor;
    const sizes=panel.totals.map(r=>+r.units);
    const sum=xs=>xs.reduce((x,y)=>x+y,0);
    add({kind:"market",sku:own,channel,trend,text:ctx.facts[anchor.market].text,
      fixed:[panel.comparable,panel.members],units:[sum(sizes.slice(0,4)),sum(sizes.slice(4))],
      path:channelFacts(panel,scope)});
    for (const o of options) offer(o.action,channel,o.sku,o.trend,o.ref);
    if (panel.comparable<panel.members && !options.some(o=>o.action==="sample"))
      offer("sample",channel,own,trend,anchor.ref);
    for (const r of plan.index) {
      const m=r.markets.find(v=>v.channel===channel);
      if (!m) continue;
      const {sku}=r, relation=directions[r.role];
      const focus=r.focus.some(v=>v.channel===channel && v.kind==="pressure");
      const priceRef=r.priceReference.includes(channel);
      // Keep every same-market comparison, independent of the purchase-study shortlist.
      const comparable=panel.included.includes(sku);
      const selectable=comparable || m.weak || r.focus.length;
      if (!selectable && !priceRef) continue;
      const ref=Object.keys(ctx.facts).find(k=>ctx.facts[k].channel===channel &&
        ctx.facts[k].sku===sku && ctx.facts[k].kind===r.role);
      const ranges=pairScope(inputs,scope,{channel,sku});
      add({kind:"pair",sku,channel,relation,focus,priceRef,shift:m.shift,delta:m.delta,
        gap:m.gap,higher:m.higher,share:m.share,joint:m.joint,without:m.without,ranges,
        text:relation+"对照 · 本款"+chain(m.own)+"，对照"+chain(m.other)+
          "，本款减对照成交均价差"+chain(m.gap)+"元，结构差"+show(m.delta)});
      if (!selectable) continue;
      const series=recent(panel,scope,sku);
      const checks=priceChecks(series);
      add({kind:"period",sku,channel,series,text:"近四周成交均价差 "+chain(series.map(t=>t.gap))+
        " 元，固定组份额 "+chain(series.map(t=>t.share))+"%，双款内部占比 "+chain(series.map(t=>t.mix))+"%"+
        (checks.length ? "。简单价格解释的例外："+checks.join("。") : "")});
      // Checking the conditions of a lead or reversal is not a licence to reprice.
      offer("conditions",channel,sku,trend,ref);
      if (plan.pairs[sku]) offer("value",channel,sku,trend,ref);
    }
    // A channel-wide change can warrant a transaction check with no named rival.
    if (panel.included.includes(own) && panel.comparable>=2 && panel.series[own].every(Boolean))
      offer("conditions",channel,own,trend,anchor.ref);
  }
  for (const [sku,pair] of Object.entries(plan.pairs)) {
    const study=readReceipt(pair,receipts.get(pair.key));
    if (!study) withheld.push(sku);
    studies[sku]=study ? pair.key : null;
    reasons[sku]=material(pair,study,add);
    if (!study) {
      for (const [key,v] of Object.entries(reasons[sku]))
        add({kind:"single",sku,keys:[key],text:(key[0]==="A"?"本款":"对照")+"单方线索 · "+v.benefit});
    }
  }
  const method="action-review-v9";
  const issues=identifyIssues(ctx,inputs,evidence,work);
  const choices=weeklyChoices(trends,issues);
  const key=fingerprint([method,ctx.key,studies,evidence,work,issues,choices,trends]);
  return {key,method,scope,subject:ctx.model,products:ctx.products,work,evidence,reasons,studies,withheld,issues,trends,choices};
}

// Send only original excerpts reachable through this subject's linked paths.
export function modelCase(board, sources) {
  const {scope,subject,products,evidence,reasons}=board;
  const quotes=new Map(Object.values(sources).map(v=>[v.sku+"|"+v.evidence_id,v.value]));
  const profiles={};
  for (const [sku,items] of Object.entries(reasons)) {
    profiles[products[sku]+" ("+sku+")"]=Object.fromEntries(Object.entries(items).map(([id,v])=>[
      id,[v.role,v.benefit,...v.refs.map(ref=>quotes.get(v.sku+"|"+ref)).filter(Boolean)]]));
  }
  return {subject,goal:scope.goal,market:scope.segment,weeks:scope.weeks,choices:choiceView(board),
    issues:board.issues.groups.map(({sku,relation,observations,alternatives})=>({
      product:products[sku],relation,alternatives,
      observations:observations.map(o=>o.halves ? {
        id:o.id,channel:o.channel,inGroup:o.inGroup,fullMix:[o.before.mix,o.now.mix]
      } : {id:o.id,channel:o.channel,own:o.own,fullShare:o.fixedShare,
        fullObserved:o.reportedShare,finalWeekPctOfOwnPeriod:o.lastWeight,
        finalWeekPctOfMarket:o.sensitivity.groupLastPct,
        missingBaseline:o.fixedShare ? undefined : o.recent.map(v=>v.own)}),
      comparison:Object.keys(evidence).filter(k=>evidence[k].sku===sku &&
        ["choice","premium","entry"].includes(evidence[k].kind) && evidence[k].keys?.length)
    })),
    evidence:Object.fromEntries(Object.entries(evidence).filter(([,e])=>!["market","pair","period"].includes(e.kind))
      .map(([id,e])=>[id,{...e,sku:undefined,product:products[e.sku]}])),profiles};
}
