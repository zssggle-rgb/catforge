// Internal question index. Keep receipts in the pinned dossier, never in a proposal.
// An analytical comparison within the roster does not confer an external direction.
import {isDeepStrictEqual} from "node:util";
import {portfolioCase} from "./portfolio-judgment.mjs";
import {portfolioCandidates} from "./portfolio-candidates.mjs";
import {portfolioInputBatches} from "./portfolio-input.mjs";

/** @typedef {{fixed: (number|null)[], reported: (number|null)[]|null}} Changes
 * @typedef {{id:string, owner:string, other:string, source:string, receipt:string, access:string, signal:string|null,
 *    gap:(number|null)[], joint:Changes, counterpart:Changes, shared:string[], roles:string[]}} Direction
 * @typedef {{sku:string, kind:string, changes:Changes|null, alternatives:string[],
 *   externalGains:string[], reserve:string[], counterexamples:{driver:string, via:string[]}[]}} Question
 * @typedef {{method:string,input:string,scope:object,review_status:string,confidence:string,
 *    windows:string[][],aggregate:Changes|null,questions:Question[],directions:Direction[]}} QuestionBook
 */
const sum=xs=>xs.reduce((a,b)=>a+b,0);
const round=x=>Number.isFinite(x)?+x.toFixed(2) || 0:null;
const halves=[[4,5],[6,7]];

// Full change in percentage points, then once without each recent week.
// Do not re-partition the surviving weeks or subtract rounded percentages.
function changes(values,base) {
  if (!values) return null;
  function run(totals) {
    return [-1,4,5,6,7].map(skip=>{
      const shares=halves.map(group=>{
        const ids=group.filter(i=>i!==skip);
        const d=sum(ids.map(i=>totals[i]));
        return d>0 ? 100*sum(ids.map(i=>values[i]))/d : NaN;
      });
      return round(shares[1]-shares[0]);
    });
  }
  return {fixed:run(base.market),reported:base.reported && run(base.reported)};
}

function gaps(left,right) {
  const price=(rows,ids)=>{
    const n=sum(ids.map(i=>+rows[i].units));
    return n>0 ? sum(ids.map(i=>+rows[i].revenue))/n : NaN;
  };
  return [...halves,[4],[5],[6],[7]].map(ids=>round(price(left,ids)-price(right,ids)));
}

function organize(rows,{row,sources},candidate) {
  const {scope,common,entries}=row.facts;
  const field=scope.goal==="销额"?"revenue":"units";
  const base=common.denominators[field], {members,edges}=portfolioCase(rows,row);
  const sku=alias=>members[alias]?.sku??alias;
  const directions=[],pending=new Map();
  const key=(owner,other)=>JSON.stringify([owner,other]);
  for(const c of candidate.comparisons) pending.set(key(c.owner,c.other),c);
  const drivers=new Map(candidate.products.map(p=>[p.sku,new Set(p.links.map(l=>l.id))]));
  function add(id,owner,other,source,signal) {
    const pair=pending.get(key(owner,other));
    pending.delete(key(owner,other));
    const receipt=source==="within-roster"?entries[0].sku:owner;
    const {series}=sources.get(receipt).panel;
    const left=series[owner],right=series[other];
    const values=right.map(r=>+r[field]);
    directions.push({id,owner,other,source,signal,receipt,access:pair?"candidate":"lookup",
      gap:gaps(left,right),joint:changes(values.map((x,i)=>x+(+left[i][field])),base),
      counterpart:changes(values,base),roles:pair?.roles??[],
      shared:[...drivers.get(owner)].filter(k=>drivers.get(other).has(k)).sort()});
  }
  for(const [id,d] of Object.entries(edges))
    add(id,sku(d.owner),d.external?d.other:sku(d.other),d.external?"peer":"sibling",d.signal);
  let index=0;
  for(const p of pending.values()) {
    if(p.source!=="within-roster") throw Error("候选超出共同输入");
    add("C"+(++index),p.owner,p.other,p.source,null);
  }
  const questions=common.products.map(({sku,metrics},i)=>{
    const own=directions.filter(d=>d.owner===sku);
    const ids=filter=>own.filter(filter).map(d=>d.id);
    const counterexamples=[...drivers.get(sku)].sort().map(driver=>
      ({driver,via:ids(d=>d.shared.includes(driver))})).filter(v=>v.via.length);
    return {sku,kind:candidate.issues[i].kind,changes:changes(metrics?.[field].values,base),
      alternatives:ids(d=>d.source!=="peer"),externalGains:ids(d=>d.roles.includes("external-gain")),
      reserve:ids(d=>d.access==="lookup"),counterexamples};
  });
  return {method:"portfolio-questions-v1",input:row.key,scope,review_status:"internal",confidence:"conditional",
    windows:[...halves,[4],[5],[6],[7]].map(ids=>ids.map(i=>scope.weeks[i])),
    aggregate:changes(common.aggregate?.[field].values,base),questions,directions};
}

/** Rebuild authorization before joining by scope key, independently of input order.
 * @returns {QuestionBook[]} */
export function portfolioQuestions(cases,agenda,candidates,goal="销量及市场份额") {
  const batches=portfolioInputBatches(cases,goal);
  const rows=batches.map(b=>b.row),expected=portfolioCandidates(cases,goal);
  const same=(actual,reference,key)=>{
    const items=new Map(actual.map(r=>[r[key],r]));
    // A signed zero from rounding a tiny negative change is unsigned in JSONL.
    return actual.length===reference.length && reference.every(r=>{
      const stored=items.get(r[key]);
      return isDeepStrictEqual(stored,r) || isDeepStrictEqual(stored,JSON.parse(JSON.stringify(r)));
    });
  };
  if (!same(agenda,rows,"key") || !same(candidates,expected,"input")) throw Error("共同输入或候选版本不符");
  return batches.map((b,i)=>organize(rows,b,expected[i]));
}

/** Bind the period and both endpoints before returning any price fact.
 * Reversing the wording never creates another authorized direction.
 * @param {QuestionBook} book
 * @param {{input:string,via:string,left:string,right:string,weeks:string[]}} request */
export function questionPrice(book,{input,via,left,right,weeks}) {
  const pair=book.directions.find(d=>d.id===via);
  const i=book.windows.findIndex(w=>isDeepStrictEqual(w,weeks));
  if(input!==book.input || !pair || i<0) throw Error("比较范围或期间不符");
  const sign=left===pair.owner && right===pair.other ? 1 :
    left===pair.other && right===pair.owner ? -1 : 0;
  if(!sign) throw Error("比较对象不符");
  const delta=pair.gap[i];
  return {input,via,source:pair.source,receipt:pair.receipt,left,right,weeks:[...weeks],
    metric:"成交均价差",unit:"元",value:delta==null?null:delta*sign || 0};
}
