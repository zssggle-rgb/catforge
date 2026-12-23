// Issue selection and optional work have independent lifetimes.
export const choiceMethod="portfolio-choice-v3";
const check=(ok,message)=>{if(!ok) throw Error(message);};
const text=v=>typeof v==="string" && v.trim().length>=2 && v.length<=400 && !/[<>\r\n]/u.test(v);
const sum=xs=>xs.reduce((a,b)=>a+Number(b),0);
const round=n=>Number.isFinite(n)?Number(n.toFixed(2)) || 0:null;

/** @typedef {{member:string,metric:string,direction:string,effect:string}} Condition
 * @typedef {{focus:string,edge:string|null,decision:string,why:string,defer:string,
 * tradeoff:string|null,refs:string[][]}} Choice
 * @typedef {Choice & {response:string,work:string|null,use:string|null,switchWhen:Condition|null}} Decision
 * @typedef {{hold:boolean,omit:string[],note:string}} Verdict */

function observations(rows,base,field){
  const windows=[[0,1,2,3],[4,5],[6,7],[4],[5],[6],[7]];
  return windows.map(ids=>{
    const total=k=>sum(ids.map(i=>rows[i][k]));
    const market=sum(ids.map(i=>base[i]));
    return [total(field),market?round(100*total(field)/market):null,
      total("units")?round(total("revenue")/total("units")):null];
  });
}

// Only the common ledger and approved directions enter the model. No proposals,
// requesting SKU, old reviews, or expected decisions are features of this packet.
export function choiceFacts({row,sources},book,dossier){
  check(row.key===book.input && book.input===dossier.input,"问题版本不符");
  const {scope,common,entries}=row.facts;
  const field=scope.goal==="销额"?"revenue":"units";
  const base=common.denominators[field].market;
  const names=new Map(scope.roster.map((k,i)=>[k,"M"+(i+1)]));
  const panels=new Map(scope.roster.map(s=>[s,sources.get(entries[0].sku).panel]));
  const issues=new Map(dossier.issues.map(t=>[t.sku,t]));
  const facts={},edges={},products={};
  let i=0;
  for(const d of book.directions){
    if(!names.has(d.other)) names.set(d.other,"P"+(++i));
    if(!panels.has(d.other)) panels.set(d.other,sources.get(d.receipt).panel);
    edges[d.id]={owner:names.get(d.owner),other:names.get(d.other),source:d.source,
      access:d.access,roles:d.roles,gap:d.gap,joint:d.joint};
  }
  for(const q of book.questions){
    const v=issues.get(q.sku);
    facts[names.get(q.sku)]={kind:q.kind,basis:v.basis,position:v.trend?.position??null,
      changes:q.changes,externalGains:q.externalGains,alternatives:q.alternatives};
  }
  for(const p of dossier.products){
    if(!names.has(p.sku)) continue;
    const panel=panels.get(p.sku), rows=panel.series[p.sku];
    const quotes=new Map(p.quotes.map(q=>[q.id,q.value]));
    const reasons=p.reasons.map(r=>[r.id,r.benefit,r.refs.map(ref=>quotes.get(ref))]);
    const params=p.parameters.map(t=>[t.label||t.field,t.value,t.boundary??null]);
    products[names.get(p.sku)]={model:p.model,series:panel.included.includes(p.sku) && panel.comparable>=2
      ?observations(rows,base,field):null,params,reasons};
  }
  const commonAxes=new Map();
  for(const p of dossier.products){
    if(!names.has(p.sku)) continue;
    for(const l of p.links){
      if(!commonAxes.has(l.id)) commonAxes.set(l.id,{name:l.name,refs:new Set()});
      commonAxes.get(l.id).refs.add(names.get(p.sku)+"."+l.reason);
    }
  }
  const shared=[...commonAxes.values()].filter(a=>new Set([...a.refs].map(x=>x.split(".")[0])).size>1)
    .map(a=>[a.name,[...a.refs]]);
  return {goal:scope.goal,channel:scope.channel,segment:scope.segment,weeks:scope.weeks,market:base,
    aggregate:book.aggregate,members:facts,edges,products,shared};
}

const fields=["tradeoff","work","switchWhen"];
export function parseChoice(raw,phase,facts,plan,lastAttempt=false){
  const p=JSON.parse(raw.trim().replace(/^\x60{3}(?:json)?\s*|\s*\x60{3}$/gu,""));
  if(phase==="audit"){
    const {hold,omit,note}=p;
    check(typeof hold==="boolean" && Array.isArray(omit) && text(note) &&
      omit.every(k=>fields.includes(k) && plan[k]),"hold 为布尔值，omit 仅列确实有内容的可撤项，note 给出审查理由");
    return {hold,omit:[...new Set(omit)],note};
  }
  const {focus,edge,decision,why,defer,tradeoff=null,refs=[]}=p;
  // A final ruling can stand without these independent sections. Keep the
  // original receipt and let the blind auditor judge what remains.
  const withheld=[];
  function optional(key,valid,message){
    if(valid) return true;
    check(phase==="decide" && lastAttempt,message);
    withheld.push(key);
    return false;
  }
  check(Object.hasOwn(facts.members,focus) && facts.products[focus].series && [decision,why,defer].every(text),
    "选用有可比资料的成员键，decision、why、defer 各为 2 至 400 字单行文本");
  const pair=facts.edges[edge];
  check(edge===null || pair && [pair.owner,pair.other].includes(focus),"edge 只用与焦点相关的方向键或 null");
  const supported=optional("tradeoff",Array.isArray(refs) && refs.every(ref=>Array.isArray(ref) && ref.length===2 &&
    ref.every(t=>typeof t==="string") && facts.products[ref[0]]?.reasons?.some(r=>r[0]===ref[1])) &&
    (refs.length ? text(tradeoff) && refs.some(([s])=>[focus,pair?.owner,pair?.other].includes(s)) : tradeoff===null),
    "tradeoff 有内容才写 refs 二元数组，至少一项属于焦点或主对照，理由号须属于本款。无依据时两项留空");
  const base={focus,edge,decision,why,defer,tradeoff:supported?tradeoff:null,refs:supported?refs:[]};
  if(phase!=="decide"){
    check(text(p.risk),"risk 需指出反证会改变什么");
    return {...base,risk:p.risk};
  }
  const {response,work=null,use=null,switchWhen=null}=p;
  check(text(response),"response 必填");
  const useful=optional("work",(work===null && use===null) || text(work) && text(use),
    "work 与 use 同时有内容或同时为 null");
  let next=null;
  if(switchWhen!==null){
    const {member,metric,direction,effect}=switchWhen;
    const slot=["volume","share","price"].indexOf(metric);
    if(optional("switchWhen",typeof member==="string" && Object.hasOwn(facts.members,member) && slot>=0 &&
      facts.products[member].series?.at(-1)?.[slot]!=null && ["up","down"].includes(direction) && text(effect),
      "switchWhen 只能用有末周数据的成员键、volume/share/price、up/down 和 effect，或填 null"))
      next={member,metric,direction,effect};
  }
  return {...base,response,work:useful?work:null,use:useful?use:null,switchWhen:next,
    ...(withheld.length?{withheld}:{})};
}

export function applyChoice(plan,audit){
  if(!audit || audit.hold) return null;
  const active={...plan};
  for(const key of audit.omit){
    active[key]=null;
    if(key==="tradeoff") active.refs=[];
    if(key==="work") active.use=null;
  }
  return active;
}
