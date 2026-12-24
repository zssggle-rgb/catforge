// Internal facts only. A common market is not a common licence to compare or act.
import {createHash} from "node:crypto";
import {isDeepStrictEqual} from "node:util";
import {profileFor} from "./purchase-index.mjs";
import {performance, recentChange, trendFacts} from "./operating-trends.mjs";

/** @typedef {{sku:string,model:string,role:"subject"|"sibling"|"peer",purchase:object|null,sources:object[]}} Product
 * @typedef {{units:string|number,revenue:string|number}} Sale
 * @typedef {{channel:string,cohort:string,evidence_sha256:string,totals:Sale[],reported?:Sale[],
 *            comparable:number,members:number,included:string[],series:Record<string,(Sale|null)[]>}} Panel
 * @typedef {{scope:Record<string,string>,version:string,weekly_edition:{version:string,weeks:string[]},
 *   own:{identity:{sku:string,brand:string|null}},decision_inputs:{market:string,edition:string,
 *   weeks:string[],products:Product[],panels:Panel[]}} Diagnosis
 */
const method="operating-portfolio-v1";
const order=(a,b)=>a.sku<b.sku ? -1 : a.sku>b.sku ? 1 : 0;
const known=v=>typeof v==="string" && v.trim() && v.trim()!=="-";
const round=x=>+x.toFixed(2);
const ratio=(x,y)=>y>0 ? round(x/y) : null;
const total=xs=>xs.reduce((a,b)=>a+b,0);

function amounts(rows,field) {
  return rows.map(row=>{
    const x=row?.[field];
    if (!(typeof x==="number" || known(x)) || !Number.isFinite(+x) || +x<0)
      throw Error("固定组量额缺报或无效");
    return +x;
  });
}

// Keep the SKU on every benefit, even when a product was never selected for a pair study.
export function purchaseProfile(product) {
  const p=profileFor(product,"");
  if (!p) return null;
  const reasons=Object.values(p.uses).map(({sku,id,role,benefit,paths})=>({
    sku,id,role,benefit,refs:[...new Set(paths.flatMap(path=>path.evidence))].sort()
  })).sort((a,b)=>a.id<b.id ? -1 : a.id>b.id ? 1 : 0);
  return {position:p.position??null,refs:[...(p.positionRefs??[])].sort(),reasons};
}

function measurement(values,market,reported,weeks,group) {
  const result=performance(values,market,reported,weeks);
  const half=xs=>[total(xs.slice(4,6)),total(xs.slice(6))];
  const [a,b]=half(values), [left,right]=half(market);
  // The contribution to the segment is a difference of pooled shares, not of rounded displays.
  const valid=result.market.recent.direction!=null;
  const points=valid ? round(100*(b/right-a/left)) : null;
  const period={before:round(a),after:round(b),delta:round(b-a),
    marketEffect:valid ? round(a*(right-left)/left) : null};
  const mix=group ? recentChange(values.slice(4),group.slice(4),weeks.slice(4)) : null;
  return {values,period,points,mix,...result};
}

function commonFacts(panel,scope,items) {
  const members=items.filter(p=>panel.comparable>=2 && panel.included.includes(p.sku));
  const mode=members.length>1 ? "portfolio" : members.length ? "single" : "unknown";
  const products=items.map(({sku,model,profile})=>({sku,model,profile,metrics:null}));
  const aggregate=members.length ? {} : null;
  const denominators={};
  for (const field of ["units","revenue"]) {
    const market=amounts(panel.totals,field);
    const reported=panel.reported?.map(r=>r==null ? null : amounts([r],field)[0])??null;
    if (reported?.some((x,i)=>x==null ? panel.comparable>0 : x<market[i]))
      throw Error("已报市场小于固定组");
    denominators[field]={market,reported};
    if (!members.length) continue;
    const series=new Map(members.map(p=>[p.sku,amounts(panel.series[p.sku],field)]));
    const combined=market.map((_,i)=>total([...series.values()].map(xs=>xs[i])));
    if (combined.some((v,i)=>v>market[i]+1e-6)) throw Error("同品牌合计超出固定组");
    aggregate[field]=measurement(combined,market,reported,scope.weeks,null);
    for (const p of products) {
      if (!series.has(p.sku)) continue;
      p.metrics??={};
      p.metrics[field]=measurement(series.get(p.sku),market,reported,scope.weeks,
        mode==="portfolio" ? combined : null);
    }
  }
  for (const m of [aggregate,...products.map(p=>p.metrics)].filter(Boolean)) {
    m.prices=m.revenue.values.map((v,i)=>ratio(v,m.units.values[i]));
  }
  return {mode,members:members.map(p=>p.sku),marketSize:panel.members,comparable:panel.comparable,
    counts:panel.reported?.map(v=>v?.observed_skus??null)??null,denominators,aggregate,products};
}

// Pair direction, ranks and source hashes are private to the entry, not voting weights.
function entry(sku,trend,products) {
  const comparisons=trend.pairs.map(({sku:other,role,signal,joint,gap,mix})=>{
    const p=products.get(other);
    return {sku:other,model:p.model,role,rank:p.rank??null,signal,
      other:trend.products[other].result?.market.recent??null,
      joint:joint?.market.recent??null,mix:joint ? mix.recent : null,gap};
  });
  return {sku,comparable:!!trend.products[sku].result,evidence:trend.evidence,comparisons};
}

function checkPanel(panel,products) {
  const {members,comparable,included,totals,series}=panel;
  if (!known(panel.channel) || !known(panel.cohort) || !known(panel.evidence_sha256) ||
      !Number.isInteger(members) || !Number.isInteger(comparable) || comparable<0 || comparable>members ||
      included.length>comparable || included.length!==new Set(included).size ||
      included.some(s=>!products.has(s)) || totals.length!==8 ||
      [...products.keys()].some(s=>series[s]?.length!==8))
    throw Error("渠道范围或周序列不符");
  for (const key of ["units","revenue"]) {
    const base=amounts(totals,key);
    for (const s of included) {
      if (amounts(series[s],key).some((v,i)=>v>base[i])) throw Error("可比机型超出市场");
    }
  }
}

/** Group a pinned batch, or a single entry with its authorised siblings.
 * @param {Diagnosis[]} cases
 * @param {string} goal
 */
export function portfolioFacts(cases,goal="销量及市场份额") {
  return portfolioBatch(cases,goal,purchaseProfile).map(row=>row.facts);
}

// Keep source associations in memory. Never infer a reverse tracking edge from a sibling.
// The input builder resolves profiles once, in its per-scope evidence library.
export function portfolioBatch(cases,goal,profile=()=>null) {
  if (!cases.length) throw Error("缺少组合输入");
  const groups=new Map();
  for (const data of cases) {
    const {instance,source_id,project_id,category_code,snapshot,fact_manifest_hash}=data.scope;
    const {sku,brand}=data.own.identity;
    const inputs=data.decision_inputs;
    const {weeks,edition,market:segment,panels}=inputs;
    const products=new Map(inputs.products.map(p=>[p.sku,p]));
    const items=inputs.products.filter(p=>p.role!=="peer").sort(order);
    const roster=items.map(p=>p.sku);
    const base={instance,source_id,project_id,category_code,snapshot,fact_manifest_hash,
      version:data.version,edition,weekly:data.weekly_edition.version,goal,segment};
    if (!Object.values(base).every(known) || !weeks.every(known) ||
        !isDeepStrictEqual(data.weekly_edition.weeks.slice(-8),weeks) ||
        !panels.length || new Set(panels.map(p=>p.channel)).size!==panels.length ||
        products.size!==inputs.products.length || products.get(sku)?.role!=="subject" ||
        inputs.products.some(p=>!known(p.sku) || !known(p.model) ||
          (p.sku!==sku && !["sibling","peer"].includes(p.role))) ||
        (!known(brand) && roster.length>1)) throw Error("经营范围、名单或周版不符");
    for (const panel of panels) checkPanel(panel,products);
    const profiles=items.map(p=>({...p,profile:profile(p)}));
    const trends=trendFacts(inputs,{sku,weeks,goal});
    for (const [i,panel] of panels.entries()) {
      const scope={...base,brand:known(brand)?brand:null,weeks,roster,channel:panel.channel,cohort:panel.cohort};
      const key=createHash("sha256").update(JSON.stringify([method,...Object.values(scope)])).digest("hex");
      const common=commonFacts(panel,scope,profiles);
      const existing=groups.get(key)?.facts;
      if (existing && !isDeepStrictEqual(common,existing.common)) throw Error("同一组合的共同事实冲突");
      const group=existing??{method,key,scope,confidence:"conditional",review_status:"internal",common,entries:[]};
      if (group.entries.some(row=>row.sku===sku)) throw Error("重复组合入口");
      group.entries.push(entry(sku,trends.channels[i],products));
      const sources=groups.get(key)?.sources ?? new Map();
      sources.set(sku,{panel,products,axes:inputs.axes??{}});
      groups.set(key,{facts:group,sources});
    }
  }
  for (const {facts} of groups.values()) facts.entries.sort(order);
  return [...groups.values()].sort((a,b)=>a.facts.key.localeCompare(b.facts.key));
}
