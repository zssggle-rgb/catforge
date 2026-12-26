// Separate pre-decision read. Accept a confirmed question plan, never a draft answer.
import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { marketContrasts } from "./market-contrasts.mjs";
import { comparisonOptions } from "./value-comparison.mjs";

const nonempty=s=>typeof s==="string" && !!s.trim();
const linked=a=>Array.isArray(a) && a.length && a.every(nonempty);
const order=(a,b)=>a.sku.localeCompare(b.sku);
const digest=x=>createHash("sha256").update(JSON.stringify(x)).digest("hex");
const trading=new Set(["overview","adjust","follow","trial","premium","monitor","explain"]);

function reconcile(books,scope,panel) {
  const matches=books.filter(b=>b?.sku===scope.sku && b.channel===panel.channel);
  if (!matches.length) return {status:"unavailable"};
  const [book]=matches, invalid={status:"unreconciled"};
  if (matches.length!==1 || !["project_id","category_code","instance","source_id","version","edition","weeks"]
    .every(k=>scope[k]!=null && same(book[k],scope[k])) || !book.members ||
      !book.evidence_sha256 || book.cohort!==panel.cohort) return invalid;
  const ids=Object.keys(book.members).sort();
  if (ids.length!==panel.comparable || digest(ids)!==panel.cohort ||
      !panel.included.every(s=>same(book.members[s]?.series,panel.series[s]))) return invalid;
  for (const id of ids) {
    const m=book.members[id];
    if (!m?.model || m.series?.length!==8 || !m.leads) return invalid;
  }
  for (const [i,r] of panel.totals.entries()) for (const key of ["units","revenue"]) {
    const cells=ids.map(id=>book.members[id].series[i]?.[key]);
    if (!cells.every(n=>/^\d+(\.\d+)?$/.test(String(n))) || r?.[key]==null ||
        Math.abs(cells.reduce((n,x)=>n+Number(x),0)-Number(r[key]))>1e-6) return invalid;
  }
  return {status:"verified",book};
}

function profile(p) {
  const x=p.purchase;
  const position=x?.position && linked(x.position_refs) ? {text:x.position,refs:x.position_refs} : null;
  const reasons=Object.entries(x?.reasons??{}).flatMap(([code,r])=>{
    const refs=[...new Set(r.uses.flatMap(u=>u.evidence).filter(nonempty))].sort();
    return refs.length && r.benefit && r.role!=="待核" ? [{code,role:r.role,benefit:r.benefit,refs}] : [];
  });
  const claims=(p.sources??[]).filter(s=>s.kind==="claim" && s.value && s.evidence_id)
    .map(({label,value,evidence_id,boundary})=>({label,value,evidence_id,boundary}));
  return {sku:p.sku,model:p.model,position,reasons,claims};
}

function comparison(inputs,sku) {
  const quotes=comparisonOptions(inputs,sku).filter(row=>["D","P","R"].includes(row.basis) &&
    row.topic && row.left && row.right && linked(row.left_ids) && linked(row.right_ids));
  const questions=(inputs.outcomes?.[sku]??[]).map(r=>({
    axis:r.axis,questions:r.questions,match:r.match,left:r.left,right:r.right
  }));
  return {sku,quotes,questions};
}

// The index groups repeated triggers. Details stay in the linked ledger rather than
// being repeated once per rival. A question about a named pair never adds a third SKU.
function highlights(row,goal,named) {
  const groups=[];
  const add=(kind,peers=[])=>groups.push({kind,peers});
  if (row.oneUnit) add("one-unit");
  if (row.fourWeekTurns?.length || row.trend?.sensitive.length) add("week-sensitive");
  if (row.trend?.direction && row.trend.direction*(row.units[1]-row.units[0])<=0) add("relative-divergence");
  const pricing=["adjust","follow","trial","premium"].includes(goal);
  const tests={
    "price-composition":p=>p.reversals.length,
    "price-source":p=>pricing && (p.recent.driver || p.last.driver),
    "cheaper-losing":p=>p.cheaperButLosing.length,
    "price-counter":p=>pricing && p.contrary.length,
    "gap-up-share-down":p=>row.trend?.direction<0 && p.recent.before!=null &&
      p.recent.after!=null && p.recent.after>p.recent.before
  };
  for (const [kind,test] of Object.entries(tests)) {
    const ids=row.pairs.filter(test).map(p=>p.sku);
    if (!named && !pricing && !["price-composition","gap-up-share-down"].includes(kind)) continue;
    if (ids.length) add(kind,ids);
  }
  for (const role of ["tracked","sibling","watch","unknown"]) {
    const ids=(row.competition?.leaders??[]).filter(r=>r.role===role).map(r=>r.sku);
    if (ids.length) add(role,ids);
  }
  return groups;
}

/** @param {{subjects:object[], goal:string, channel?:string, needs?:string[]}} plan
 * @param {{scope:object,version:string,analysis_id:string,own:object,decision_inputs:object}} receipt
 * @param {object[]} books Internal, same-edition authorised fixed cohorts.
 */
export function discoverFacts(plan,receipt,books=[]) {
  const own=plan.subjects.find(s=>s.role==="own"), named=plan.subjects.find(s=>s.role==="competitor");
  const inputs=receipt.decision_inputs;
  if (!inputs || !own || plan.subjects.length!==(named ? 2 : 1) || !receipt.analysis_id ||
      own.sku!==receipt.own.identity.sku || !receipt.scope?.project_id || !inputs.edition ||
      inputs.weeks.length!==8 || new Set(inputs.weeks).size!==8 ||
      new Set(inputs.products.map(p=>p.sku)).size!==inputs.products.length ||
      !plan.subjects.every(s=>s.version===receipt.version && s.edition===inputs.edition &&
        s.category_code===receipt.scope.category_code && inputs.products.some(p=>p.sku===s.sku &&
          p.role===(s===own?"subject":"peer")))) throw Error("经营对象或资料版本不一致");
  const {project_id,category_code,source_id,instance}=receipt.scope;
  const scope={project_id,category_code,source_id,instance,version:receipt.version,edition:inputs.edition,
    sku:own.sku,peer:named?.sku??null,goal:plan.goal,channel:plan.channel??null,weeks:inputs.weeks,
    source:receipt.analysis_id,market:inputs.market};
  const peers=inputs.products.filter(p=>p.role==="peer" &&
    (named ? named.sku===p.sku : plan.goal!=="copy")).sort(order);
  const subject=inputs.products.find(p=>p.sku===own.sku);
  const needs=plan.needs??[];
  const trade=trading.has(plan.goal) || needs.some(k=>["volume","gap","share","pressure"].includes(k));
  const value=plan.goal!=="facts" || needs.some(k=>["value","claim"].includes(k));
  const channels=[];
  if (trade) for (const panel of inputs.panels) {
    if (plan.channel && panel.channel!==plan.channel) continue;
    if (channels.some(c=>c.channel===panel.channel)) throw Error("重复渠道");
    const ids=peers.map(p=>p.sku).filter(id=>panel.series[id]?.length===8);
    if (!panel.evidence_sha256 || panel.totals?.length!==8 || panel.series[own.sku]?.length!==8) continue;
    const scan=!named && trading.has(plan.goal) ? reconcile(books,scope,panel) : {status:"out-of-scope"};
    const row=marketContrasts(inputs,panel,own.sku,ids,scan.book);
    channels.push({...row,roster:scan.status,focus:plan.goal==="facts" ? [] : highlights(row,plan.goal,named)});
  }
  return {method:"operating-facts-v1",scope,confidence:"conditional",review_status:"internal",
    channels,missingChannels:trade ? (plan.channel ? [plan.channel] : inputs.panels.map(p=>p.channel))
      .filter(c=>!channels.some(row=>row.channel===c)) : [],
    profiles:value ? [subject,...peers].map(profile) : [],
    comparisons:value ? peers.map(p=>comparison(inputs,p.sku)) : []};
}
