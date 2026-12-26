import { buildFacts } from "./decision-facts.mjs";
import { inspectReceipt } from "./follow-binding.mjs";
import { randomUUID } from "node:crypto";

const sum = (rows,k) => rows.reduce((s,x)=>s+Number(x[k]),0);
const round = x => x==null ? "未知" : String(+x.toFixed(2));
const windows = [[0,4],[4,8],[4,6],[6,8],[6,7],[7,8]];
const change = (a,b) => a==null || b==null ? null : b-a;

// Only fixed members can use this denominator. A tracked alternative outside
// the market can still have a valid transaction and price comparison.
function measure(panel,sku) {
  return windows.map(([a,b])=>{
    const rows=panel.series[sku].slice(a,b);
    if (!rows.every(Boolean)) return {};
    const units=sum(rows,"units"), total=sum(panel.totals.slice(a,b),"units");
    return {units,price:units>0 ? sum(rows,"revenue")/units : null,
      share:total>0 && panel.included.includes(sku) ? units*100/total : null};
  });
}

function trend(rows,key) {
  const pair=i=>round(rows[i][key])+"→"+round(rows[i+1][key]);
  return [pair(0),pair(2),pair(4)].join(" / ");
}

function trading(plan,panel,own,peers,add) {
  const {channel,evidence_sha256:digest}=panel;
  const subject=measure(panel,own.sku);
  const want=k=>plan.needs.includes(k);
  const metrics=[["volume","units","销量(台)"],["share","share","固定组份额(%)"],["gap","price","均价(元)"]];
  for (const item of [own,...peers]) {
    const other=item!==own;
    const rows=other ? measure(panel,item.sku) : subject;
    const kinds=[], parts=[], quantities={"台":[],"%":[],"元":[]};
    for (const [kind,key,label] of metrics) {
      if (!want(kind) || !rows.some(r=>r[key]!=null)) continue;
      kinds.push(kind);
      const unit={units:"台",share:"%",price:"元"}[key];
      quantities[unit].push(...rows.map(r=>r[key]));
      parts.push(label+trend(rows,key));
    }
    if (!parts.length) continue;
    if (want("share") && !panel.included.includes(item.sku)) parts.push("不在固定组");
    if (other && want("gap")) {
      const gaps=rows.map((r,i)=>({diff:change(r.price,subject[i].price)}));
      quantities["元"].push(...gaps.map(r=>r.diff));
      parts.push("本品减对方(元)"+trend(gaps,"diff"));
    }
    if (other && want("pressure") && [rows,subject].every(v=>v[2].units!=null && v[3].units!=null)) {
      kinds.push("pressure");
      quantities["台"].push(change(rows[2].units,rows[3].units));
      parts.push("近期净增"+round(change(rows[2].units,rows[3].units))+"台");
    }
    const measures=Object.fromEntries(Object.entries(quantities).map(([unit,values])=>
      [unit,values.filter(Number.isFinite).map(v=>Math.abs(Number(round(v))))]));
    add(kinds,channel+" "+item.model+" "+parts.join("，"),[digest],other?item.sku:null,channel,measures);
  }
}

function buying(own,peers,comparisons,add,claims) {
  for (const item of [own,...peers]) {
    const peer=item===own?null:item.sku;
    if (peer) for (const row of comparisons[peer]??[]) {
      if (!row.left || !row.right || !row.left_ids?.length || !row.right_ids?.length) continue;
      add(["value","claim"],row.topic+"（仅核宣传交集） "+own.model+"「"+row.left+"」与"+
        item.model+"「"+row.right+"」",[...row.left_ids,...row.right_ids],peer);
    }
    // Keep label and applicability with the quote, including component limits.
    const groups=new Map();
    for (const s of claims && (!peer || peers.length===1) ? item.sources : []) {
      if (s.kind!=="claim" || !s.value || !s.evidence_id) continue;
      const key=s.label+(s.boundary?"（"+s.boundary+"）":"");
      if (!groups.has(key)) groups.set(key,[]);
      groups.get(key).push(s);
    }
    for (const [label,list] of groups)
      add(["claim"],item.model+" "+label+"　"+list.map(s=>s.value).join("、"),list.map(s=>s.evidence_id),peer);
    const profile=item.purchase;
    if (profile?.position && profile.position_refs?.length)
      add(["value"],item.model+" 定位线索 "+profile.position,profile.position_refs,peer);
  }
}

// The multi-purpose diagnosis already carries eight weeks, tracked peers,
// linked claims and original sources. No new call per supporting question.
export function collectEvidence(plan,inputs) {
  const {products,panels,edition,weeks,comparisons}=inputs;
  const subject=plan.subjects.find(s=>s.role==="own"), named=plan.subjects.find(s=>s.role==="competitor");
  const own=products.find(p=>p.role==="subject" && p.sku===subject.sku);
  if (!own || !edition || plan.subjects.some(s=>s.edition && s.edition!==edition))
    throw Error("unbound purpose evidence");
  const peers=products.filter(p=>p.role==="peer" && (!named || p.sku===named.sku));
  const scoped=panels.filter(p=>!plan.channel || plan.channel===p.channel);
  const evidence=[];
  function add(kinds,text,refs,peer=null,channel=null,measures) {
    if (!refs.length || !refs.every(Boolean)) return;
    evidence.push({id:"F"+(evidence.length+1),sku:subject.sku,version:subject.version,edition,
      peer,channel,kinds,text,refs,measures});
  }
  if (plan.needs.some(k=>["volume","share","gap"].includes(k)))
    for (const panel of scoped) trading(plan,panel,own,peers,add);
  if (plan.needs.some(k=>["value","claim"].includes(k)))
    buying(own,peers,comparisons,add,plan.needs.includes("claim") || !!named);
  const missing=plan.needs.filter(k=>!evidence.some(f=>f.kinds.includes(k)));
  const periods=[0,2,4].map(i=>windows.slice(i,i+2).map(([a,b])=>
    weeks[a]+(b-a>1?"–"+weeks[b-1]:"")).join(" 对 ")).join(" / ");
  const scope=inputs.market+"。"+periods+"。"+
    scoped.map(p=>p.channel+"固定"+p.comparable+"/"+p.members+"款").join("，");
  return {evidence,scope,missing,unmatched:!!named && !peers.length};
}

export async function readPurpose(plan,read,signal,withReceipt=false) {
  const own=plan.subjects.find(s=>s.role==="own");
  const args={view:"diagnosis",lookup:"model",own:own.model,category_code:own.category_code,version:own.version};
  const task={tool:"analyze_key_product_performance",question:"BA-06",args,id:randomUUID()};
  const receipt=await read(task.tool,structuredClone(args),signal);
  const {data,cohorts}=inspectReceipt(task,receipt);
  if (!buildFacts(data,args,own.model,"销量及市场份额")) return;
  const pack=collectEvidence(plan,data.decision_inputs);
  return {...pack,source:data.analysis_id,version:data.version,...(withReceipt?{receipt:data,cohorts}:{})};
}
