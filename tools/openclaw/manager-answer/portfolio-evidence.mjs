// A private lookup per pinned batch. Selected directions never grant the reverse direction.
import {isDeepStrictEqual} from "node:util";
import {portfolioBatch} from "./operating-portfolio.mjs";
import {portfolioInputs,readComparison} from "./portfolio-input.mjs";

/** @typedef {{id:string,benefit:string,role:string,uses:object[]}} Reason
 * @typedef {{sku:string,model:string,reasons:Reason[],quotes:object[],parameters:object[],
 *   audience:object|null,headings:object|null,position:string|null,positionRefs:string[]}} Side
 * @typedef {{edge:string|null,owner:string,other:string,signal:string,source:string,bilateral:boolean,weekly:object[]}} Direction
 */
const clean=x=>typeof x==="string" && x.trim() && x.trim()!=="-" ? x : null;
const same=items=>items.every(x=>isDeepStrictEqual(x,items[0])) ? items[0] : null;
const unique=xs=>[...new Set(xs)].sort();
const ratio=(n,d)=>d>0 ? +(n/d).toFixed(2) : null;

// Keep the task, question and source together. Do not allocate a compound claim
// to just one driver. A shared unit or axis never establishes equal performance.
function context(product,axes,reason,permitted) {
  const claims=new Map(product.sources.filter(s=>s.kind==="claim").map(s=>[s.evidence_id,s]));
  return product.purchase.reasons[reason.id].uses.map(u=>{
    const refs=unique(u.evidence);
    const links=refs.flatMap(id=>claims.get(id).links.filter(l=>
      l.standard===u.standard && l.reasons.includes(reason.id)));
    const drivers=unique(links.flatMap(l=>l.axes??[])).map(id=>({id,name:clean(axes[id])}));
    const fields=unique(links.flatMap(l=>l.parameters??[])).filter(k=>permitted.has(k));
    return {standard:u.standard,question:clean(u.question),task:clean(u.task),scene:clean(u.scene),
      criterion:clean(u.criterion),refs,drivers,fields};
  });
}

// Repeated appearances may grant less information. Use only shared receipts
// and withhold conflicting optional context without discarding the source text.
function sideOf(side,sources) {
  const {sku,model,parameters}=side;
  const copies=[...sources.values()].filter(x=>x.products.has(sku));
  const collect=fn=>same(copies.map(x=>fn(x.products.get(sku),x.axes)));
  const fields=new Set(parameters.map(p=>p.field));
  const reasons=side.reasons.map(r=>({id:r.id,role:r.role,benefit:r.benefit,
    refs:r.evidence.map(v=>v.id),uses:collect((p,axes)=>context(p,axes,r,fields))??[]}));
  const quotes=[...new Map(side.reasons.flatMap(r=>r.evidence.map(e=>[e.id,e]))).values()];
  const notes=field=>reasons.length ? collect(p=>p.purchase[field]??null) : null;
  return {sku,model,position:clean(notes("position")),positionRefs:notes("position_refs")??[],
    audience:notes("audience"),headings:notes("headings"),reasons,quotes,parameters};
}

function weekly(scope,panel,owner,other,gaps) {
  const field=scope.goal==="销额"?"revenue":"units";
  return scope.weeks.map((week,i)=>{
    const market=+panel.totals[i][field];
    const obs=sku=>{
      const sale=panel.series[sku][i];
      return {units:+sale.units,revenue:+sale.revenue,price:ratio(+sale.revenue,+sale.units),
        share:ratio(100*sale[field],market)};
    };
    return {week,market,owner:obs(owner),other:obs(other),ownerMinusOther:gaps[i]};
  });
}

export function comparisonReader(cases,agenda) {
  const goal=agenda[0]?.facts.scope.goal;
  const inputs=structuredClone(cases);
  if(!goal || !isDeepStrictEqual(portfolioInputs(inputs,goal),agenda)) throw Error("资料与组合输入不匹配");
  const batches=new Map(portfolioBatch(inputs,goal).map(g=>[g.facts.key,g.sources]));
  const keys=new Map(agenda.map(r=>[r.key,r.facts.key]));
  return (row,facts,edges)=>{
    const {key,scope}=row.facts;
    if(keys.get(row.key)!==key) throw Error("组合版本已变化");
    const sources=batches.get(key),members=new Map(),directions=[];
    function add(edge,owner,other){
      const pair=readComparison(row,owner,other);
      if(!pair.direction.joint || (edge && pair.direction.model!==facts.edges[edge].model))
        throw Error("对照不在可比范围");
      for(const side of pair.sides) if(!members.has(side.sku))
        members.set(side.sku,sideOf(side,sources));
      directions.push({edge,owner,other,signal:pair.direction.signal,source:pair.evidence,bilateral:pair.bilateral,
        weekly:weekly(scope,sources.get(owner).panel,owner,other,pair.direction.gap)});
    }
    for(const edge of unique((edges??Object.keys(facts.edges)).filter(k=>k!==null))){
      if(!Object.hasOwn(facts.edges,edge)) throw Error("对照未授权");
      const e=facts.edges[edge];
      add(edge,facts.members[e.owner].sku,e.external?e.other:facts.members[e.other].sku);
    }
    // Only a private inventory may include non-voting directions. A scope
    // disagreement is retained for review, never promoted to a recommendation.
    if(edges===undefined) for(const entry of row.facts.entries) for(const c of entry.comparisons)
      if(c.joint && !directions.some(d=>d.owner===entry.sku && d.other===c.sku))
        add(null,entry.sku,c.sku);
    return {method:"portfolio-evidence-v1",input:row.key,channel:scope.channel,goal,segment:scope.segment,
      confidence:"conditional",review_status:"internal",directions,products:[...members.values()]};
  };
}

// Keep long source IDs in the private catalogue. In each product the quote
// indices point into its own material, never into another product's text.
export function evidenceView(facts,packet) {
  const products=packet.products.map(p=>{
    const index=new Map(p.quotes.map((q,i)=>[q.id,i]));
    const reasons=p.reasons.map(r=>({id:r.id,role:r.role,benefit:r.benefit,
      quotes:r.refs.map(k=>index.get(k)),uses:r.uses.map(u=>({
        question:u.question,task:u.task,scene:u.scene,criterion:u.criterion,
        quotes:u.refs.map(k=>index.get(k)),drivers:u.drivers.map(a=>a.name??a.id),fields:u.fields}))}));
    return {sku:p.sku,model:p.model,position:p.position,audience:Object.values(p.audience??{}),
      headingsForReview:Object.values(p.headings??{}),reasons,quotes:p.quotes.map(q=>q.value),
      parameters:p.parameters.map(({field,label,value,boundary})=>({field,label,value,boundary}))};
  });
  const selected=new Set(products.map(p=>p.sku));
  const values=Object.fromEntries(Object.entries(facts.values).filter(([key])=>
    !selected.has(facts.members[key]?.sku??key)));
  const directions=packet.directions.map(({edge,owner,other,signal,bilateral,weekly})=>
    ({edge,owner,other,signal,bilateral,weekly}));
  return {...facts,values,comparison:{directions,products}};
}
