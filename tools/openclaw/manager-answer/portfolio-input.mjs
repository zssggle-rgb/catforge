// Private, pre-judgment data. The agenda identifies comparisons, never resource transfers.
import {createHash} from "node:crypto";
import {isDeepStrictEqual} from "node:util";
import {compare} from "./action-options.mjs";
import {portfolioBatch,purchaseProfile} from "./operating-portfolio.mjs";

const method="portfolio-input-v1";
const digest=value=>createHash("sha256").update(JSON.stringify(value)).digest("hex");
const known=v=>typeof v==="string" && v.trim() && v.trim()!=="-";
const order=(a,b)=>a<b ? -1 : a>b ? 1 : 0;

/** @typedef {{sku:string,model:string,profile:object|null,quotes:object[],parameters:object[]}} Material
 * @typedef {{owner:string,other:string,role:string,reasons:string[],missing:string[]}} Comparison
 * @typedef {{sku:string,kind:string,also:string[]}} Review
 * @typedef {{method:string,key:string,facts:object,pending:string[],reviews:Review[],
 * comparisons:Comparison[],materials:Material[]}} PortfolioInput
 */

// One copy per authorised product within a scope. A missing quote cannot certify a benefit.
function material(product) {
  const {sku,model,sources}=product, profile=purchaseProfile(product);
  const refs=new Set(profile?.reasons.flatMap(r=>r.refs));
  const quotes=[],parameters=[];
  for (const {kind,evidence_id:id,label,field,value,boundary} of sources) {
    if (kind==="claim" && refs.has(id) && known(value)) quotes.push({id,value});
    if (kind==="parameter" && known(field) && known(id) && known(value))
      parameters.push({id,field,label:label??null,value,boundary:boundary??null});
  }
  const ids=[...quotes,...parameters].map(r=>r.id);
  if (new Set(ids).size!==ids.length || !ids.every(known)) throw Error("原文标识重复或缺失");
  const sortId=(a,b)=>order(a.id,b.id);
  return {sku,model,profile,quotes:quotes.sort(sortId),parameters:parameters.sort(sortId)};
}

// Repeated sources can grant less evidence. Share only what is available to all
// occurrences. Distinct positive values for the same source are not a missing value.
function commonRecords(lists) {
  const records=new Map(),counts=new Map();
  for (const list of lists) for (const item of list) {
    if (records.has(item.id) && !isDeepStrictEqual(records.get(item.id),item))
      throw Error("同一来源内容冲突");
    records.set(item.id,item);
    counts.set(item.id,(counts.get(item.id)??0)+1);
  }
  return [...records.values()].filter(item=>counts.get(item.id)===lists.length);
}

function library(sources) {
  const books=new Map();
  for (const {products} of sources.values()) for (const p of products.values()) {
    if (!books.has(p.sku)) books.set(p.sku,[]);
    books.get(p.sku).push(material(p));
  }
  return [...books.keys()].sort().map(sku=>{
    const items=books.get(sku),model=items[0].model;
    const profiles=items.map(p=>p.profile).filter(Boolean);
    if (items.some(p=>p.model!==model) || profiles.some(p=>!isDeepStrictEqual(p,profiles[0])))
      throw Error("同款型号或画像冲突");
    return {sku,model,profile:profiles.length===items.length ? profiles[0] : null,
      quotes:commonRecords(items.map(p=>p.quotes)),parameters:commonRecords(items.map(p=>p.parameters))};
  });
}

export function supportedReasons(item) {
  const ids=new Set(item.quotes.map(q=>q.id));
  return (item.profile?.reasons??[]).filter(r=>known(r.benefit) && r.refs.length && r.refs.every(id=>ids.has(id)));
}

// Compare the full roster, including products never asked about. Never combine channel totals.
function reviewKind(metric) {
  if (!metric || metric.market.recent.direction==null) return "no-baseline";
  if (metric.disagreement.includes("recent")) return "check-scope";
  if (metric.market.recent.stability!=="separated") return "observe";
  if (metric.market.recent.direction<0) return "check-decline";
  return metric.market.endVsPrior===-1 && !metric.disagreement.includes("position")
    ? "check-recovery" : "check-growth";
}

function shortlist({facts,sources},field,reviews,materials) {
  const ready=new Set(materials.filter(p=>supportedReasons(p).length).map(p=>p.sku));
  const risk=new Set(reviews.filter(r=>r.kind==="check-decline").map(r=>r.sku));
  const selected=[];
  for (const entry of facts.entries) {
    const owner=entry.sku,{series}=sources.get(owner).panel;
    for (const c of entry.comparisons) {
      if (!c.joint) continue;
      const other=c.sku, reasons=[];
      if (c.signal==="relative_pressure") reasons.push("recent-pressure");
      // This is a separate historical context. A reversal must not become current pressure.
      const {shift}=compare(series[owner],series[other],field);
      if (shift && shift[1]<0) reasons.push("long-mix-loss");
      if (c.role==="sibling") {
        if (c.signal==="both_up") reasons.push("joint-growth");
        if (risk.has(owner) || risk.has(other)) reasons.push("check-tradeoff");
        if (c.signal==="subject_up" || c.signal==="other_up") reasons.push("compare-growth");
      }
      if (reasons.length) selected.push({owner,other,role:c.role,reasons,
        missing:[owner,other].filter(s=>!ready.has(s))});
    }
  }
  return selected;
}

function prepare(batch,field) {
  const {facts,sources}=batch,materials=library(sources);
  const pending=facts.scope.roster.filter(s=>!sources.has(s));
  const reviews=facts.common.products.map(p=>({sku:p.sku,kind:reviewKind(p.metrics?.[field]),also:[]}));
  const comparisons=shortlist(batch,field,reviews,materials);
  return {method,facts,pending,reviews,comparisons,materials};
}

/** @returns {PortfolioInput[]} */
export function portfolioInputs(cases,goal="销量及市场份额") {
  return portfolioInputBatches(cases,goal).map(b=>b.row);
}

// Keep raw panels private and bound to the exact row that selected them.
export function portfolioInputBatches(cases,goal) {
  if (!["销量及市场份额","销额"].includes(goal)) throw Error("未知组合目标");
  const field=goal==="销额" ? "revenue" : "units";
  const batches=portfolioBatch(cases,goal);
  const rows=batches.map(batch=>prepare(batch,field));
  const signals=new Map();
  for (const row of rows) {
    const {channel,cohort,...base}=row.facts.scope;
    for (const review of row.reviews) {
      if (review.kind!=="check-decline") continue;
      const key=digest([base,review.sku]);
      if (!signals.has(key)) signals.set(key,[]);
      signals.get(key).push({channel,review,key:row.facts.key});
    }
  }
  for (const links of signals.values()) for (const r of links)
    r.review.also=links.filter(x=>x.channel!==r.channel).map(x=>x.key).sort();
  return rows.map((row,i)=>({row:{...row,key:digest(row)},sources:batches[i].sources}));
}

// Both sides must resolve the same pinned input. A sibling without an entry is not a caller.
export function inputFor(rows,scopeKey,sku) {
  const matches=rows.filter(r=>r.facts.key===scopeKey);
  const [{key,...input}={}]=matches;
  if (matches.length!==1 || input.method!==method || key!==digest(input) ||
      !input.facts.entries.some(e=>e.sku===sku)) throw Error("组合入口不可用或输入已变化");
  return matches[0];
}

// Hydrate one authorised edge on demand. Keep the full library out of the model prompt.
export function readComparison(row,owner,other) {
  const {facts,comparisons,materials}=inputFor([row],row.facts.key,owner);
  const entry=facts.entries.find(e=>e.sku===owner);
  const direction=entry.comparisons.find(c=>c.sku===other);
  if (!direction) throw Error("比较方向不在本款范围内");
  const pick=comparisons.find(c=>c.owner===owner && c.other===other);
  const sides=[owner,other].map(sku=>{
    const item=materials.find(p=>p.sku===sku);
    const quotes=new Map(item.quotes.map(q=>[q.id,q]));
    const reasons=supportedReasons(item).map(({id,role,benefit,refs})=>
      ({id,role,benefit,evidence:refs.map(id=>quotes.get(id))}));
    return {sku,model:item.model,reasons,parameters:item.parameters};
  });
  return {key:row.key,channel:facts.scope.channel,evidence:entry.evidence,direction,
    selection:pick?.reasons??[],bilateral:sides.every(s=>s.reasons.length>0),sides};
}
