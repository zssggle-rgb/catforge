// Private pre-judgment facts. No action, winner, causal estimate or new graph edge.
import {portfolioInputBatches,supportedReasons} from "./portfolio-input.mjs";
import {performance,recentChange} from "./operating-trends.mjs";

/** @typedef {{sku:string,kind:string,basis:string,alert:boolean,trend:object|null,questions?:object}} Candidate
 * @typedef {{owner:string,other:string,source:string,shared:string[],roles:string[],
 *   gaps:(number|null)[],pooledGaps:(number|null)[],joint:object}} Comparison
 * @typedef {{input:string,scope:object,issues:Candidate[],comparisons:Comparison[],
 *   products:object[],entries:object[],aggregate:object|null,method:string,
 *   confidence:string,review_status:string}} Dossier
 */
const round=n=>Number.isFinite(n)?+n.toFixed(2):null;
const sum=xs=>xs.reduce((a,b)=>a+b,0);
const change=t=>t && ({prior:t.prior,endVsPrior:t.endVsPrior,recent:t.recent});

// A stable direction can survive a crossing of individual weeks. A last-week
// reversal is an independent warning even when the pooled direction is positive.
export function issue(sku,metric) {
  if (!metric) return {sku,kind:"no-baseline",basis:"unknown",alert:false,trend:null};
  const {market,observed,last,values}=metric;
  const a=market.recent,b=observed?.recent;
  const basis=a.direction==null ? "unknown" : b?.direction==null ? "fixed" :
    a.direction!==b.direction ? "conflict" : "both";
  const history=[market.endVsPrior,observed?.endVsPrior].filter(Number.isFinite);
  const position=!history.length ? "unknown" : new Set(history).size>1 ? "conflict" :
    ["below","level","above"][history[0]+1];
  let kind="observe";
  if (basis==="unknown") kind="no-baseline";
  else if (basis==="conflict") kind="check-scope";
  else if (a.direction && !a.sensitive.length && !b?.sensitive.length) {
    if (a.direction<0) kind="pressure";
    else kind=position==="below" ? "recovery" : "growth";
  }
  const trend={market:change(market),observed:change(observed),last,position,
    totals:[sum(values.slice(4,6)),sum(values.slice(6))]};
  return {sku,kind,basis,alert:a.lastStep===-1,trend};
}

// Intersect evidence links across source copies *per quote*. Never attach a
// second clause of a compound reason to the first clause's driver.
function productView(book,sources) {
  const {sku,model,parameters,quotes}=book;
  const copies=[...sources.values()].filter(s=>s.products.has(sku)).map(s=>({
    axes:s.axes,purchase:s.products.get(sku).purchase,
    claims:new Map(s.products.get(sku).sources.filter(v=>v.kind==="claim").map(v=>[v.evidence_id,v]))
  }));
  const reasons=supportedReasons(book).map(({id,benefit,role,refs})=>({id,benefit,role,refs}));
  const links=[];
  for (const reason of reasons) for (const ref of reason.refs) {
    const axes=copies.map(c=>{
      const paths=c.purchase.reasons[reason.id].uses.filter(u=>u.evidence.includes(ref));
      const uses=c.claims.get(ref).links.filter(l=>l.reasons.includes(reason.id) &&
        paths.some(p=>p.standard===l.standard));
      return new Set(uses.flatMap(l=>l.axes??[]).filter(k=>typeof k==="string" && k.trim() && k.trim()!=="-"));
    });
    for (const id of [...axes[0]].sort()) if (axes.every(s=>s.has(id))) {
      const names=copies.map(c=>c.axes[id]);
      links.push({id,name:names.every(x=>x===names[0])?names[0]??null:null,reason:reason.id,ref});
    }
  }
  const used=new Set(reasons.flatMap(r=>r.refs));
  return {sku,model,parameters,reasons,quotes:quotes.filter(q=>used.has(q.id)),links};
}

function prices(rows) {
  const price=part=>{
    const units=sum(part.map(r=>+r.units));
    return units>0 ? sum(part.map(r=>+r.revenue))/units : null;
  };
  return [...rows.map(r=>price([r])),price(rows.slice(0,2)),price(rows.slice(2))];
}

function compare(left,right,source,series,views,base,field,weeks) {
  const owner=left.sku,other=right.sku;
  const x=series[owner].slice(4),y=series[other].slice(4);
  const a=prices(x),b=prices(y);
  const diff=a.map((p,i)=>p==null || b[i]==null ? null : round(p-b[i]));
  const axes=sku=>new Set(views.get(sku).links.map(l=>l.id));
  const supported=axes(other),shared=[...axes(owner)].filter(id=>supported.has(id)).sort();
  const joint=recentChange(x.map((r,i)=>+r[field]+(+y[i][field])),base.market.slice(4),weeks.slice(4));
  const roles=[];
  if (left.kind==="pressure") {
    if (source==="peer" && ["growth","recovery"].includes(right.kind)) roles.push("external-gain");
    if (source!=="peer" && (diff[3]>0 || diff[5]>0)) roles.push("lower-priced-sibling");
    if (right.kind==="pressure") roles.push("also-under-pressure");
  }
  if (shared.length) roles.push("shared-value");
  return {owner,other,source,roles,shared,gaps:diff.slice(0,4),pooledGaps:diff.slice(4),joint,
    otherTrend:source==="peer" ? right : null};
}

// Keep both sides of the price ladder, with all ties and no zero-sales prices.
function neighbors(pairs,gap) {
  const siblings=pairs.filter(p=>p.source!=="peer" && gap(p)!=null);
  function nearest(sign) {
    const deltas=siblings.map(p=>sign*gap(p)).filter(d=>d>0);
    const distance=Math.min(...deltas);
    return siblings.filter(p=>sign*gap(p)===distance).map(p=>p.other);
  }
  return {lower:nearest(1),higher:nearest(-1),equal:siblings.filter(p=>gap(p)===0).map(p=>p.other)};
}

// Index counterexamples by the benefit being examined. Similarity counts are
// not a ranking: a single shared benefit may defeat a particular sales claim.
function questions(pairs) {
  const matching=role=>pairs.filter(c=>c.roles.includes(role)).map(c=>c.other);
  const axes=[...new Set(pairs.flatMap(c=>c.shared))].sort();
  return {externalGains:matching("external-gain"),lowerPricedSiblings:matching("lower-priced-sibling"),
    lastPrices:neighbors(pairs,p=>p.gaps[3]),latePrices:neighbors(pairs,p=>p.pooledGaps[1]),
    alsoUnderPressure:matching("also-under-pressure"),
    checkClaims:axes.map(id=>({id,others:pairs.filter(c=>c.shared.includes(id)).map(c=>c.other)}))};
}

function dossier(row,sources,field) {
  const {scope,entries,common}=row.facts;
  const views=new Map(row.materials.map(p=>[p.sku,productView(p,sources)]));
  const issues=new Map(common.products.map(p=>[p.sku,issue(p.sku,p.metrics?.[field])]));
  const base=common.denominators[field],comparisons=[];
  const selected=new Set(row.comparisons.map(c=>JSON.stringify([c.owner,c.other])));
  // Keep previous directions. A pressured member can also be a non-caller.
  // Only that member's own panel can supply its external comparisons.
  for (const {sku:owner,kind} of issues.values()) {
    const direct=entries.find(e=>e.sku===owner)?.comparisons.filter(c=>c.joint)??[];
    const panel=sources.get(owner)?.panel??sources.get(entries[0].sku).panel;
    const pairs=[];
    const add=(other,source,otherIssue)=>{
      const original=selected.has(JSON.stringify([owner,other]));
      if (!original && kind!=="pressure") return;
      const pair=compare(issues.get(owner),otherIssue??issues.get(other),source,panel.series,views,base,field,scope.weeks);
      if (original || pair.roles.length || source!=="peer") pairs.push(pair);
    };
    if (!common.members.includes(owner)) continue;
    for (const other of common.members) if (owner!==other)
      add(other,direct.some(c=>c.sku===other)?"sibling":"within-roster");
    for (const c of direct) if (c.role==="peer") {
      const values=panel.series[c.sku].map(r=>+r[field]);
      add(c.sku,"peer",issue(c.sku,{values,...performance(values,base.market,base.reported,scope.weeks)}));
    }
    if (kind==="pressure") issues.get(owner).questions=questions(pairs);
    comparisons.push(...pairs);
  }
  return {method:"portfolio-candidates-v1",input:row.key,scope,confidence:"conditional",review_status:"internal",
    entries:entries.map(({sku,evidence})=>({sku,evidence})),aggregate:issue(null,common.aggregate?.[field]).trend,
    issues:[...issues.values()],comparisons,products:[...views.values()]};
}

/** @returns {Dossier[]} */
export function portfolioCandidates(cases,goal="销量及市场份额") {
  const field=goal==="销额"?"revenue":"units";
  return portfolioInputBatches(cases,goal).map(({row,sources})=>dossier(row,sources,field));
}
