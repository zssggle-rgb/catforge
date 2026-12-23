import {fingerprint} from "./operating-case.mjs";
import {inputFor} from "./portfolio-input.mjs";
import {evidenceView} from "./portfolio-evidence.mjs";
import {valueFacts,valueMethod,parseImpact} from "./portfolio-value.mjs";
import {choiceMethod,parseChoice,applyChoice} from "./portfolio-choice.mjs";

const method="portfolio-judgment-v1";
const moves=["verify","compare","prepare","observe"];
const check=(ok,message)=>{if(!ok) throw Error(message);};
const text=v=>typeof v==="string" && v.trim().length>=2 && v.length<=400 && !/[<>\r\n]/u.test(v);
const own=(obj,k)=>typeof k==="string" && Object.hasOwn(obj,k);

/** @typedef {{focus:string,edge:string|null,move:string,why:string,action:string}} Proposal
 * @typedef {Proposal & {response:string,switchWhen:string,local:Record<string,string>}} Ruling
 * @typedef {{hold:boolean,omit:string[],note:string}} Review
 */

// Keep source identifiers in the evidence ledger. Do not disclose the entry or prior judgments.
function values(book) {
  const refs=new Map(book.quotes.map(q=>[q.id,q.value]));
  const benefits=(book.profile?.reasons??[]).filter(r=>r.refs.length && r.refs.every(k=>refs.has(k)))
    .map(r=>[r.benefit,...r.refs.map(k=>refs.get(k))]);
  return {model:book.model,benefits,parameters:book.parameters.map(p=>[p.label||p.field,p.value])};
}

function movement(data,field) {
  if (!data) return null;
  const item=data[field],{prior,recent}=item.market;
  return {prior,early:recent.early,late:recent.late,delta:item.points,weekly:recent.weekly,
    volume:[item.period.before,item.period.after],price:data.prices.slice(-4),
    sensitive:recent.sensitive,disagreement:item.disagreement};
}

export function portfolioCase(rows,row) {
  const {facts,reviews,materials,comparisons}=row;
  const {scope,common,entries}=facts;
  const field=scope.goal==="销额"?"revenue":"units";
  const keys=Object.fromEntries(common.products.map((p,i)=>[p.sku,"M"+(i+1)]));
  const members={},edges={},products=new Set(scope.roster);
  for(const p of common.products){
    const review=reviews.find(r=>r.sku===p.sku);
    const also=review.also.map(k=>rows.find(t=>t.facts.key===k)?.facts.scope.channel);
    check(also.every(Boolean),"缺少关联渠道");
    members[keys[p.sku]]={sku:p.sku,model:p.model,check:review.kind,also,trend:movement(p.metrics,field)};
  }
  for(const e of entries) for(const c of e.comparisons) {
    if(!c.joint) continue;
    const selected=comparisons.find(x=>x.owner===e.sku && x.other===c.sku);
    if(!selected && c.role==="sibling") continue;
    if(selected) products.add(c.sku);
    edges["E"+(Object.keys(edges).length+1)]={owner:keys[e.sku],other:keys[c.sku]??c.sku,
      model:c.model,external:c.role==="peer",signal:c.signal,selection:selected?.reasons??[],
      share:[c.other.early,c.other.late],joint:[c.joint.early,c.joint.late],
      mix:[c.mix.early,c.mix.late],gap:c.gap.slice(-4)};
  }
  const books=materials.filter(p=>products.has(p.sku)).map(p=>[keys[p.sku]??p.sku,values(p)]);
  return {goal:scope.goal,channel:scope.channel,segment:scope.segment,weeks:scope.weeks,
    total:movement(common.aggregate,field),members,edges,values:Object.fromEntries(books)};
}

function parse(raw,phase,facts,plan,value) {
  const p=JSON.parse(raw.trim().replace(/^\x60{3}(?:json)?\s*|\s*\x60{3}$/gu,""));
  const member=k=>own(facts.members,k);
  if(phase==="audit"){
    if(value) return parseImpact(p,plan);
    check(typeof p.hold==="boolean" && Array.isArray(p.omit) && p.omit.every(k=>own(plan.local,k))
      && text(p.note),"hold 为布尔，omit 只列 local 中的键，note 非空");
    return {hold:p.hold,omit:[...new Set(p.omit)],note:p.note};
  }
  const {focus,edge,move,why,action}=p;
  check(member(focus) && moves.includes(move) && text(why) && text(action),
    "请完整返回 focus、edge、move、why、action。move 必填，选 verify、compare、observe 或 prepare");
  const pair=own(facts.edges,edge)?facts.edges[edge]:null;
  check(edge===null ? move!=="compare" : pair && (pair.owner===focus || !pair.external && pair.other===focus),
    "edge 必须与 focus 直接相关，无对照填 null 且不能选 compare");
  check(facts.members[focus].trend || ["verify","observe"].includes(move),"无基线只能核实或观察");
  const decision={focus,edge,move,why,action};
  if(value){
    const {tradeoff,refs}=p;
    check(tradeoff===null || text(tradeoff),"tradeoff 为具体取舍或 null");
    check(Array.isArray(refs) && refs.every(ref=>Array.isArray(ref) && ref.length===2 &&
      own(facts.values,ref[0]) && facts.values[ref[0]].reasons?.some(r=>r[0]===ref[1])),
      "refs 只列已有产品键、本款理由编号的二元数组，例如 [[\"M1\",\"H2\"]]，缺依据用 []");
    check((tradeoff!==null)===Boolean(refs.length),"产品取舍必须有本款理由引用，纯市场判断用 null 和 []");
    if(refs.length){
      const actors=new Set([focus,pair?.owner,pair?.other]);
      check(refs.some(([key])=>actors.has(key)),"购买理由至少一项来自焦点或主对照");
    }
    Object.assign(decision,{tradeoff,refs});
  }
  if(phase!=="decide"){
    check(text(p.risk),"请给出可能影响动作的反例");
    return {...decision,risk:p.risk};
  }
  check(text(p.response) && text(p.switchWhen) && p.local && typeof p.local==="object" &&
    !Array.isArray(p.local) && Object.entries(p.local).every(([k,t])=>member(k)&&text(t)),
    "给出回应及改变条件，local 只用成员键对应任务短句");
  return {...decision,response:p.response,switchWhen:p.switchWhen,local:p.local};
}

// No implicit re-vote. Initial and challenge see only the same facts in separate calls.
export async function judgePortfolio(rows,row,complete,signal,readEvidence=null,version=method) {
  const value=version===valueMethod;
  check(version===method || value && readEvidence,"缺少对应版本的比较依据");
  const base=portfolioCase(rows,row);
  const facts=value ? valueFacts(row,base,readEvidence) : base;
  return rounds(row,complete,signal,version,facts,Boolean(facts.total),readEvidence);
}

export function judgeChoice(row,facts,complete,signal){
  return rounds(row,complete,signal,choiceMethod,facts,Boolean(facts.aggregate));
}

async function rounds(row,complete,signal,version,facts,eligible,readEvidence){
  const calls=[],choice=version===choiceMethod,value=version===valueMethod;
  async function ask(phase,extra={}) {
    // Only the v1 diagnostic replay expands evidence after voting. In v2 all
    // eligible alternatives are present before either independent proposal.
    const choices=phase==="decide" ? [extra.initial,extra.challenge] : phase==="audit" ? [extra.plan] : [];
    const view=!value && readEvidence && choices.length
      ? evidenceView(facts,readEvidence(row,facts,choices.map(c=>c.edge))) : facts;
    let invalid;
    for (let i=0;i<2;i++){
      signal.throwIfAborted();
      const request={method:version,phase,facts:view,...extra,invalid};
      const input=fingerprint(request);
      let raw;
      try { raw=await complete(request,signal); }
      catch(error) {
        signal.throwIfAborted();
        calls.push({phase,input,unavailable:true});
        return null;
      }
      calls.push({phase,input,raw});
      try {return choice ? parseChoice(raw,phase,facts,extra.plan,i===1) : parse(raw,phase,facts,extra.plan,value);}
      catch(e) {
        invalid=e instanceof SyntaxError?"仅提交完整 JSON":e.message;
        calls.at(-1).invalid=invalid;
      }
    }
    return null;
  }
  const initial=eligible ? await ask("initial") : null;
  const challenge=eligible ? await ask("challenge") : null;
  const plan=initial && challenge ? await ask("decide",{initial,challenge}) : null;
  const audit=plan ? await ask("audit",{plan}) : null;
  const active=choice ? applyChoice(plan,audit) : audit && !audit.hold ? {...plan,local:Object.fromEntries(
    Object.entries(plan.local).filter(([k])=>!audit.omit.includes(k)))} : null;
  const status=!eligible?"no-baseline":active?"reviewed":"held";
  const body={method:version,input:row.key,scope:row.facts.scope,confidence:"conditional",review_status:"internal",
    initial,challenge,plan,audit,active,status,calls};
  if(choice){
    body.packet=fingerprint(facts);
    body.pair=active?.edge ? facts.edges[active.edge] : null;
    body.otherModel=body.pair ? facts.products[body.pair.other].model : null;
  }
  return {...body,id:fingerprint(body)};
}

// Render the same decision for every permitted entry. Never restore a withheld local instruction.
export function portfolioAnswer(rows,result,sku) {
  const row=rows.find(r=>r.key===result.input);
  const {id,...body}=result;
  const choice=result.method===choiceMethod;
  check(row && [method,valueMethod,choiceMethod].includes(result.method) && id===fingerprint(body),"共同决定与输入不符");
  inputFor(rows,row.facts.key,sku);
  const facts=portfolioCase(rows,row),p=result.active;
  if(choice && result.pair){
    const {owner,other}=result.pair;
    const t=facts.members[other]?.trend;
    facts.edges[p.edge]={...facts.edges[p.edge],owner,other,model:result.otherModel,
      share:t?[t.early,t.late]:facts.edges[p.edge]?.share};
  }
  const local=Object.keys(facts.members).find(k=>facts.members[k].sku===sku);
  const focus=p ? facts.members[p.focus] : null;
  const risks=Object.values(facts.members).filter(m=>m.check==="check-decline")
    .map(m=>({sku:m.sku,model:m.model,delta:m.trend.delta,also:m.also}));
  const pair=p?.edge ? facts.edges[p.edge] : null;
  const comparison=pair && pair.owner!==p.focus ? facts.members[pair.owner].model : pair?.model;
  const labels=Object.fromEntries(Object.entries(facts.members).map(([k,v])=>[k,v.model]));
  if(choice && pair) labels[pair.other]=result.otherModel;
  for(const [k,v] of Object.entries(facts.edges)) labels[k]="（"+labels[v.owner]+" 与 "+v.model+"）";
  const shares=trend=>trend ? [trend.early,trend.late] : null;
  const basis={weeks:facts.weeks.slice(-4),goal:facts.goal,segment:facts.segment,
    total:shares(facts.total),focus:shares(focus?.trend),
    comparison:pair && pair.owner!==p.focus ? shares(facts.members[pair.owner].trend) : pair?.share??null};
  return {channel:facts.channel,sku,id,status:result.status,focus:focus?.sku??null,
    ...(choice ? {method:choiceMethod,decision:p?.decision??null,defer:p?.defer??null,
      tradeoff:p?.tradeoff??null,work:p?.work??null,use:p?.use??null,
      ...(p?.withheld?{withheld:p.withheld}:{}),
      gaps:result.pair?.gap.map(v=>v===null?null:pair.owner===p.focus?v:-v || 0)??null} : {}),
    ...(result.method===valueMethod ? {method:valueMethod,tradeoff:p?.tradeoff??null} : {}),
    model:focus?.model??null,comparison:comparison??null,basis,labels,move:p?.move??null,why:p?.why??null,
    review:result.audit?.note??null,
    action:p?.action??null,response:p?.response??null,switchWhen:p?.switchWhen??null,
    task:p?.local?.[local]??null,risks};
}
