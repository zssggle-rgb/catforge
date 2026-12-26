// Eight-week BA-06 ledger. Keep arithmetic separate from interpretation.
import { priceChecks } from "./operating-case.mjs";
import { stressTest } from "./counterevidence.mjs";
import { recentChange } from "./operating-trends.mjs";

const valid=x=>["number","string"].includes(typeof x) && /^\d+(\.\d+)?$/.test(String(x)) && Number.isFinite(+x);
const round=x=>Number.isFinite(x) ? Number(x.toFixed(2))+0 : null;
const ratio=(x,y)=>x!=null && y>0 ? x/y : null;
const diff=(x,y)=>x==null || y==null ? null : x-y;
const sum=(rows,key)=>rows.every(r=>valid(r?.[key])) ? rows.reduce((s,r)=>s + +r[key],0) : null;

function window(rows,totals,fixed) {
  const units=sum(rows,"units"), group=sum(totals,"units");
  const relative=fixed ? ratio(units,group) : null;
  return {units,price:ratio(sum(rows,"revenue"),units),group,share:relative==null ? null : relative*100};
}

function series(rows,totals,fixed) {
  const slice=(a,b)=>window(rows.slice(a,b),totals.slice(a,b),fixed);
  return {early:slice(4,6),late:slice(6,8),weeks:[4,5,6,7].map(i=>slice(i,i+1))};
}

function transition(a,b,c,d) {
  const own=round(diff(b.price,a.price)), other=round(diff(d.price,c.price));
  const before=round(diff(a.price,c.price)), after=round(diff(b.price,d.price));
  const driver=own==null || other==null || before===after ? null :
    Math.abs(own)===Math.abs(other) ? "both" : Math.abs(own)>Math.abs(other) ? "own" : "other";
  return {before,after,own,other,driver};
}

// Longer context for the choice reader. Preserve the sealed discovery schema.
export function fourWeekContext(panel,sku,peer=null) {
  const halves=id=>[0,4].map(i=>window(panel.series[id].slice(i,i+4),
    panel.totals.slice(i,i+4),panel.included.includes(id)));
  const own=halves(sku), rows=peer ? halves(peer) : own;
  const result={units:rows.map(r=>r.units),price:rows.map(r=>round(r.price)),share:rows.map(r=>round(r.share))};
  if (peer) result.gap=transition(...own,...rows);
  return result;
}

function pair(subject,other,weeks,sku) {
  const a=subject.weeks,b=other.weeks;
  const weekly=a.map((r,i)=>{
    const mix=r.units!=null && b[i].units!=null ? ratio(r.units,r.units+b[i].units) : null;
    return {week:weeks[i],gap:round(diff(r.price,b[i].price)),share:round(r.share),
      mix:mix==null ? null : round(mix*100)};
  });
  const recent=transition(subject.early,subject.late,other.early,other.late);
  const last=transition(a[2],a[3],b[2],b[3]);
  // Check grouped prices against the very same weeks, without replacing pooled prices.
  const reversals=[];
  for (const [index,gap] of [[0,recent.before],[2,recent.after]]) {
    const part=weekly.slice(index,index+2);
    if (gap && part.every(r=>r.gap!=null && gap*r.gap<0))
      reversals.push({weeks:part.map(r=>r.week),pooled:gap,weekly:part.map(r=>r.gap),
        ownUnits:a.slice(index,index+2).map(r=>r.units),otherUnits:b.slice(index,index+2).map(r=>r.units)});
  }
  const cheaperButLosing=weekly.slice(1).flatMap((r,i)=>{
    const prev=weekly[i];
    return [prev,r].every(x=>x.gap!=null && x.gap<0 && x.share!=null) && r.share<prev.share ?
      [[prev.week,r.week]] : [];
  });
  return {sku,units:[other.early.units,other.late.units],recent,last,weekly,reversals,cheaperButLosing,
    contrary:priceChecks(weekly)};
}

function standings(book,own,peers,panel) {
  const origin=book.members[own];
  const candidates=Object.entries(book.members).filter(([sku])=>sku!==own).sort(([a],[b])=>a.localeCompare(b))
    .map(([sku,member])=>{
      const x=series(member.series,panel.totals,true);
      const gain=x.late.units-x.early.units, final=x.weeks[3].units-x.weeks[2].units;
      const points=diff(x.late.share,x.early.share);
      const role=peers.includes(sku) ? "tracked" : !origin?.brand || !member.brand ? "unknown" :
        member.brand===origin.brand ? "sibling" : "watch";
      return {sku,model:member.model,role,units:x.weeks.map(r=>r.units),price:round(x.weeks[3].price),
        scale:x.late.units,gain,final,points:round(points),signals:[]};
    });
  // Maxima answer different questions. Keep ties and separate range changes from substitution.
  for (const key of ["scale","gain","points","final"]) {
    const best=Math.max(0,...candidates.map(r=>r[key]??0));
    if (best>0) for (const row of candidates) if (row[key]===best) row.signals.push(key);
  }
  const leaders=candidates.filter(r=>r.signals.length);
  for (const r of leaders) {
    const other=book.members[r.sku];
    r.shared=Object.keys(origin?.leads??{}).sort().filter(k=>origin.leads[k].topic===other.leads[k]?.topic)
      .map(k=>({code:k,topic:origin.leads[k].topic,left:origin.leads[k].benefits,right:other.leads[k].benefits}));
  }
  return {leaders,growing:candidates.filter(r=>r.final>0).length,evidence:book.evidence_sha256,
    graphWeeks:book.graph_weeks};
}

export function marketContrasts(inputs,panel,sku,peers,book) {
  const {totals,series:raw,included,channel,cohort}=panel;
  const fixed=included.includes(sku), rows=raw[sku];
  const subject=series(rows,totals,fixed), {early,late,weeks}=subject;
  const dates=inputs.weeks.slice(-4);
  const trend=fixed ? recentChange(weeks.map(r=>r.units),weeks.map(r=>r.group),dates) : null;
  const oneUnit=Number.isInteger(early.units) && Number.isInteger(late.units) &&
    Math.abs(early.units-late.units)===1;
  // Add/remove the one sale in the denominator too. Never manufacture a data point.
  const tiedTotal=oneUnit && late.group!=null ? late.group+early.units-late.units : null;
  const tiedShare=oneUnit && fixed && late.group!=null && tiedTotal>0 ? round(100*early.units/tiedTotal) : null;
  const products=[{sku,role:"subject"}];
  const stable=fixed && [...rows,...totals].every(r=>valid(r?.units) && valid(r?.revenue)) ?
    stressTest({products,panels:[panel],weeks:inputs.weeks},"销量").rows[0] : null;
  const pairs=peers.map(id=>pair(subject,series(raw[id],totals,included.includes(id)),dates,id));
  return {channel,cohort,evidence:panel.evidence_sha256,units:[early.units,late.units],
    group:[early.group,late.group],lastGroup:weeks.slice(2).map(r=>r.group),trend,
    weeklyUnits:weeks.map(r=>r.units),lastPrice:round(weeks[3].price),
    oneUnit,tiedShare,fourWeekTurns:stable?.turns??null,pairs,
    competition:book ? standings(book,sku,peers,panel) : null};
}
