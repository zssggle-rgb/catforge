// One authorised diagnosis. No dependence on the order of other callers or on
// a previously chosen action. Compare only members of the fixed weekly cohort.
import {issue, portfolioCandidates} from "./portfolio-candidates.mjs";
import {performance} from "./operating-trends.mjs";

const order=(a,b)=>a.sku.localeCompare(b.sku);
const total=(rows,key)=>rows.reduce((sum,r)=>sum+Number(r[key]),0);
const price=rows=>total(rows,"units")>0 ? total(rows,"revenue")/total(rows,"units") : null;
const round=n=>Number.isFinite(n) ? +n.toFixed(2) : null;
const gain=p=>p.kind==="growth" || p.kind==="recovery";
const byGain=(a,b)=>b.delta-a.delta || order(a,b);

function observations(panel,scope,products,subject) {
  const rows=panel.series;
  const fixed=panel.totals.map(t=>+t.units);
  const reported=panel.reported?.map(t=>t==null?null:+t.units);
  return products.filter(p=>panel.included.includes(p.sku)).map(p=>{
    const sales=rows[p.sku];
    const values=sales.map(t=>+t.units);
    const stats={values,...performance(values,fixed,reported,scope.weeks)};
    const {early,late}=stats.market.recent;
    const prices=[4,6].map(i=>price(sales.slice(i,i+2)));
    const gaps=prices.map((v,j)=>{
      const own=price(rows[subject].slice(4+2*j,6+2*j));
      return v==null || own==null ? null : round(own-v);
    });
    return {...issue(p.sku,stats),model:p.model,prices:prices.map(round),gaps,
      delta:early==null || late==null ? null : round(late-early)};
  }).filter(p=>p.delta!=null).sort(order);
}

// A growing alternative and an at-risk sibling are separate questions.
// Do not let the best-selling member suppress evidence against another.
function select(own,others,roster) {
  const peers=others.filter(x=>!roster.includes(x.sku)).sort(byGain);
  const falling=peers.filter(x=>x.kind==="pressure").at(-1);
  const siblings=others.filter(x=>roster.includes(x.sku));
  const gains=siblings.filter(gain).sort(byGain);
  const risks=siblings.filter(x=>x.kind==="pressure").sort((a,b)=>byGain(b,a));
  const reversal=siblings.filter(x=>x.gaps.every(Number.isFinite) && x.gaps[0]*x.gaps[1]<0)
    .sort((a,b)=>Math.abs(b.gaps[1]-b.gaps[0])-Math.abs(a.gaps[1]-a.gaps[0]) || order(a,b));
  const alternative=gains.find(x=>x.gaps[1]>0) ?? gains[0];
  const watch=own.kind==="pressure" ? alternative ?? risks[0] : risks[0] ?? alternative;
  const rising=peers.filter(x=>x.delta>0);
  const peer=rising[0] ?? peers.sort((a,b)=>b.trend.market.recent.late-a.trend.market.recent.late || order(a,b))[0];
  const sustained=rising.find(gain);
  const inside=watch ?? reversal[0] ?? siblings.sort((a,b)=>
    b.trend.market.recent.late-a.trend.market.recent.late || order(a,b))[0];
  const panel=[...new Set([peer,sustained].filter(Boolean))];
  return {peers:panel,counter:rising.length ? falling : null,inside,risks,gains,conflicts:siblings.filter(p=>p.kind==="check-scope"),
    reversal:reversal[0],reference:own.kind==="pressure" && alternative?.gaps[1]>0 ? alternative :
      sustained ?? (peer?.delta>0 ? peer : inside ?? peer)};
}

export function weeklyFacts(ledger) {
  const sku=ledger.own.identity.sku;
  const groups=portfolioCandidates([ledger]);
  return groups.map(({scope,products,aggregate})=>{
    const {channel,roster}=scope;
    const panel=ledger.decision_inputs.panels.find(p=>p.channel===channel);
    const base={channel,scope,products,sku};
    if (panel.comparable<2 || !panel.included.includes(sku)) return base;
    const all=observations(panel,scope,products,sku);
    const own=all.find(p=>p.sku===sku);
    if (!own) return base;
    const others=all.filter(p=>p!==own);
    return {...base,own,aggregate:others.some(p=>roster.includes(p.sku)) ? aggregate : null,
      ...select(own,others,roster)};
  }).sort((a,b)=>a.channel.localeCompare(b.channel));
}
