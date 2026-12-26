// Internal preparation only. The separately checked fact ledger is the source
// for every reference. Do not pass answer fields, reviewer notes or a winner.
import {createHash} from "node:crypto";
import {alternatives,bounds} from "./choice-contract.mjs";
import {fourWeekContext} from "./market-contrasts.mjs";

const known=Number.isFinite;
const unique=a=>[...new Set(a)].sort();
const markets=new Set(["follow","adjust","premium","trial"]);
const compare=(a,b)=>a<b?-1:a>b?1:0;

function priceSignals(pair,loss,add) {
  const {recent,last,weekly,reversals,cheaperButLosing,contrary}=pair;
  const wider=[recent.before,recent.after].every(known) && recent.after>recent.before;
  if (loss && wider) add("wider-loss",recent);
  if (wider && recent.own>0 && recent.driver==="own") add("own-rise",recent);
  if (wider && known(recent.other) && recent.other<0) add("peer-cut",recent);
  if ([last.before,last.after].every(known) && last.before>last.after &&
      last.driver==="other" && last.other>0) add("peer-rebound",last);
  if (reversals.length) add("composition",reversals);
  if (cheaperButLosing.length) add("cheaper-loss",cheaperButLosing);
  if (contrary.length) add("exception",contrary);
  // A lower price level need not be sufficient, even when changes in the
  // gap move opposite to both shares. Keep these distinct, without causality.
  const inverse=weekly.slice(1).flatMap((b,i)=>{
    const a=weekly[i], keys=["gap","share","mix"];
    if (!keys.every(k=>known(a[k]) && known(b[k]))) return [];
    const move=b.gap-a.gap;
    return move*(b.share-a.share)<0 && move*(b.mix-a.mix)<0 ? [[a.week,b.week]] : [];
  });
  if (inverse.length) add("inverse",inverse);
}

function competitionSignals(row,emit) {
  const {competition,trend,weeklyUnits,lastGroup}=row;
  if (!competition) {
    if (row.roster!=="out-of-scope") emit("roster-gap",row.roster);
    return;
  }
  for (const peer of competition.leaders) {
    const add=(kind,value)=>emit(kind,value,peer.sku);
    const role={tracked:"tracked",watch:"outside",unknown:"uncertain",sibling:"sibling"}[peer.role];
    const {model,units,price,signals,scale,gain,final,points}=peer;
    add(role,{model,units,price,signals,graphWeeks:competition.graphWeeks,
      evidence:competition.evidence,growing:competition.growing});
    if (role==="tracked" && (signals.includes("scale") || signals.includes("gain"))) add("base",{scale,gain});
    if (signals.includes("points") || signals.includes("final")) add("movement",{points,final});
    if (peer.shared.length) add("overlap",peer.shared);
    // Only vary the denominator when both were members in the two weeks.
    if (!trend || ![...weeklyUnits.slice(2),...lastGroup,...units.slice(2)].every(known)) continue;
    const rest=lastGroup.map((n,i)=>n-units[i+2]);
    if (rest.some((n,i)=>n<=0 || n<weeklyUnits[i+2])) continue;
    const stress=rest.map((n,i)=>+(100*weeklyUnits[i+2]/n).toFixed(2));
    const [a,b]=trend.weekly.slice(2);
    if ([a,b].every(known) && (b-a)*(stress[1]-stress[0])<0)
      add("flip",{remaining:rest,share:stress});
  }
}

function signals(facts,receipt) {
  const out=[];
  const put=(kind,value,peer=null,channel=null)=>out.push({kind,peer,channel,value});
  for (const row of facts.channels) {
    const panel=receipt.decision_inputs.panels.find(p=>p.channel===row.channel);
    if (receipt.analysis_id!==facts.scope.source || panel?.evidence_sha256!==row.evidence ||
        panel.cohort!==row.cohort) throw Error("unbound series");
    const history=peer=>fourWeekContext(panel,facts.scope.sku,peer);
    const emit=(kind,value,peer)=>put(kind,value,peer,row.channel);
    const {units,group,lastGroup,weeklyUnits,lastPrice,trend,cohort,evidence}=row;
    emit("trade",{fourWeek:history(),units,group,lastGroup,weeklyUnits,lastPrice,cohort,evidence,
      share:trend ? [trend.early,trend.late] : null,weekly:trend?.weekly??null});
    const direct=facts.scope.goal==="facts";
    for (const p of row.pairs) {
      const add=(kind,value)=>emit(kind,value,p.sku);
      add("pair",{fourWeek:history(p.sku),recent:p.recent,last:p.last,weekly:p.weekly,units:p.units});
      if (markets.has(facts.scope.goal)) priceSignals(p,trend?.direction<0,add);
    }
    if (direct) continue;
    if (trend?.direction) emit(trend.direction<0?"loss":"gain",[trend.early,trend.late]);
    if (row.oneUnit) emit("one-unit",{units,tiedShare:row.tiedShare});
    if (row.focus.some(f=>f.kind==="relative-divergence")) emit("divergence",units);
    if (row.focus.some(f=>f.kind==="week-sensitive"))
      emit("week-sensitive",{recent:trend?.sensitive??null,broader:row.fourWeekTurns});
    competitionSignals(row,emit);
  }
  for (const p of facts.profiles) {
    // Keep claim boundaries and original references in the linked ledger.
    const claims=p.claims.map(c=>c.evidence_id);
    if (p.position || p.reasons.length || claims.length)
      put("product",{model:p.model,position:p.position,reasons:p.reasons,claims},p.sku);
  }
  for (const pair of facts.comparisons) {
    if (!pair.quotes.length) put("unmatched",null,pair.sku);
    for (const [basis,kind] of [["D","bilateral"],["P","partial"],["R","lead"]]) {
      const quotes=pair.quotes.filter(q=>q.basis===basis);
      if (quotes.length) put(kind,quotes,pair.sku);
    }
  }
  const key=r=>JSON.stringify([r.channel,r.peer,r.kind]);
  return out.sort((a,b)=>compare(key(a),key(b))).map((v,i)=>({ref:"S"+(i+1),...v}));
}

/** @param {{prompt:string,plan:object,receipt:object}} request Confirmed question and same-version series.
 * @param {object} facts Same-edition operating-facts-v1 passed through fact-check-v1.
 */
export function prepareChoice({prompt,plan,receipt},facts) {
  const {scope}=facts, {goal,subjects,anchors,needs}=plan;
  const peer=subjects.find(s=>s.role==="competitor")?.sku??null;
  if (facts.method!=="operating-facts-v1" || !Object.hasOwn(alternatives,goal) ||
      !prompt?.trim() || !anchors?.length || !anchors.every(s=>typeof s==="string" && s.trim() && prompt.includes(s)) ||
      !Array.isArray(needs) || !needs.length || (goal==="follow" && !peer) ||
      scope.goal!==goal || scope.channel!==(plan.channel??null) || scope.peer!==peer ||
      subjects.length!==(peer ? 2 : 1) || subjects.find(s=>s.role==="own")?.sku!==scope.sku ||
      !subjects.every(s=>s.edition===scope.edition && s.category_code===scope.category_code && s.version===scope.version))
    throw Error("unbound question");
  const templates=Object.entries(alternatives[goal]);
  const mode=!templates.length?"direct":["overview","explain"].includes(goal)?"explanation":"decision";
  const problem={prompt,anchors:unique(anchors),needs:unique(needs),scope,mode};
  const evidence=signals(facts,receipt);
  const boundaries=Object.fromEntries(Object.entries(bounds).filter(([k])=>evidence.some(e=>e.kind===k)));
  const links=kinds=>evidence.filter(r=>kinds.includes(r.kind) &&
    (r.kind!=="product" || r.peer===scope.sku)).map(r=>r.ref);
  const options=templates.map(([id,o])=>({id,label:o.label,condition:o.condition,
    support:links(o.support),limits:links(o.limits)}));
  return structuredClone({method:"choice-input-v1",review_status:"internal",confidence:"conditional",
    ledger:createHash("sha256").update(JSON.stringify(facts)).digest("hex"),problem,evidence,boundaries,options});
}
