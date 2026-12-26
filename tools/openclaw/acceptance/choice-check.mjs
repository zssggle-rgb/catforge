// No generator, draft answer or expected winner. Check a serialised packet
// against the independently reconciled ledger and the confirmed question.
import {isDeepStrictEqual as same} from "node:util";
import {createHash} from "node:crypto";
import {alternatives,bounds} from "../manager-answer/choice-contract.mjs";

const fields=(x,keys)=>same(Object.keys(x).sort(),keys.split(" ").sort());
const distinct=a=>[...new Set(a)].sort();
const shape=(o,keys)=>Object.fromEntries(keys.split(" ").map(k=>[k,o[k]]));

function verifyPrices(p,trend,read) {
  const {recent:r,last:t,weekly:w}=p;
  if (Number.isFinite(r.after) && Number.isFinite(r.before) && r.after-r.before>0) {
    if (trend?.direction===-1) read("wider-loss",r);
    if (r.own>Math.abs(r.other) && Number.isFinite(r.other)) read("own-rise",r);
    if (r.other<0) read("peer-cut",r);
  }
  if ([t.before,t.after,t.own,t.other].every(Number.isFinite) && t.before>t.after &&
      t.other>Math.abs(t.own)) read("peer-rebound",t);
  const weeks=[];
  for (let i=1;i<w.length;i++) {
    const a=w[i-1],b=w[i];
    if (![a.gap,b.gap,a.mix,b.mix,a.share,b.share].every(Number.isFinite)) continue;
    if ((a.gap<b.gap && a.share>b.share && a.mix>b.mix) ||
        (a.gap>b.gap && a.share<b.share && a.mix<b.mix)) weeks.push([a.week,b.week]);
  }
  if (weeks.length) read("inverse",weeks);
  for (const [kind,list] of [["exception",p.contrary],["cheaper-loss",p.cheaperButLosing],
    ["composition",p.reversals]]) if (list.length) read(kind,list);
}

// Pool raw receipt cells independently. Direction is evaluated on changes
// in pooled prices, never by subtracting two displayed prices.
function history(panel,sku,peer) {
  const cents=v=>v==null?null:Number(v.toFixed(2))+0;
  const delta=(a,b)=>a==null || b==null?null:cents(b-a);
  const halves=id=>[0,4].map(start=>{
    const total=(rows,k)=>{
      const cells=rows.slice(start,start+4).map(x=>x?.[k]);
      return cells.length===4 && cells.every(n=>/^\d+(\.\d+)?$/.test(String(n))) ?
        cells.reduce((s,x)=>s+Number(x),0) : null;
    };
    const n=total(panel.series[id],"units"), amount=total(panel.series[id],"revenue");
    const group=total(panel.totals,"units");
    return {n,price:n>0 && amount!=null?amount/n:null,
      share:panel.included.includes(id) && n!=null && group>0?cents(100*n/group):null};
  });
  const rows=halves(peer??sku);
  const result={units:rows.map(r=>r.n),price:rows.map(r=>cents(r.price)),share:rows.map(r=>r.share)};
  if (peer) {
    const [a,b]=halves(sku).map(r=>r.price),[c,d]=rows.map(r=>r.price);
    const before=delta(c,a),after=delta(d,b),own=delta(a,b),other=delta(c,d);
    const driver=own==null || other==null || before===after ? null :
      Math.abs(own)>Math.abs(other)?"own":Math.abs(other)>Math.abs(own)?"other":"both";
    result.gap={before,after,own,other,driver};
  }
  return result;
}

function verifyMarket(row,scope,receipt,take) {
  const {goal,sku}=scope;
  const {channel,competition,trend,units}=row;
  const panel=receipt.decision_inputs.panels.find(p=>p.channel===channel);
  if (receipt.analysis_id!==scope.source || panel.evidence_sha256!==row.evidence ||
      panel.cohort!==row.cohort || !same(receipt.decision_inputs.weeks,scope.weeks)) throw Error("source");
  const read=(kind,value,id=null)=>take(kind,value,id,channel);
  read("trade",{fourWeek:history(panel,sku),...shape(row,"units group lastGroup weeklyUnits lastPrice cohort evidence"),
    share:trend ? [trend.early,trend.late] : null,weekly:trend?.weekly??null});
  for (const p of row.pairs) {
    read("pair",{fourWeek:history(panel,sku,p.sku),...shape(p,"recent last weekly units")},p.sku);
    if (["trial","follow","adjust","premium"].includes(goal))
      verifyPrices(p,trend,(k,v)=>read(k,v,p.sku));
  }
  if (goal==="facts") return;
  if (trend?.direction) {
    read(trend.direction===1?"gain":"loss",[trend.early,trend.late]);
    if (trend.direction*(units[1]-units[0])<=0) read("divergence",units);
  }
  if (row.oneUnit) read("one-unit",{units,tiedShare:row.tiedShare});
  if (row.fourWeekTurns?.length || trend?.sensitive.length)
    read("week-sensitive",{recent:trend?.sensitive??null,broader:row.fourWeekTurns});
  if (!competition && row.roster!=="out-of-scope") read("roster-gap",row.roster);
  for (const m of competition?.leaders??[]) {
    read(({watch:"outside",unknown:"uncertain"})[m.role]??m.role,
      {...shape(m,"model units price signals"),...shape(competition,"graphWeeks evidence growing")},m.sku);
    if (m.role==="tracked" && m.signals.some(k=>["scale","gain"].includes(k)))
      read("base",shape(m,"scale gain"),m.sku);
    if (m.signals.some(k=>["final","points"].includes(k))) read("movement",shape(m,"points final"),m.sku);
    if (m.shared.length) read("overlap",m.shared,m.sku);
    if (!trend) continue;
    const weekly=trend.weekly.slice(-2), own=row.weeklyUnits.slice(-2), other=m.units.slice(-2);
    if (![...weekly,...own,...other,...row.lastGroup].every(Number.isFinite)) continue;
    const remaining=[row.lastGroup[0]-other[0],row.lastGroup[1]-other[1]];
    if (!remaining.every((v,i)=>v>=own[i] && v>0)) continue;
    const share=own.map((u,i)=>Number((100*u/remaining[i]).toFixed(2)));
    if (weekly[0]<weekly[1] && share[0]>share[1] || weekly[0]>weekly[1] && share[0]<share[1])
      read("flip",{remaining,share},m.sku);
  }
}

function verifyOptions({options,evidence},goal,own,check) {
  const required=alternatives[goal];
  check(same(options.map(r=>r.id).sort(),Object.keys(required).sort()),"alternatives");
  const byRef=new Map(evidence.map(e=>[e.ref,e]));
  for (const o of options) {
    const spec=required[o.id];
    check(fields(o,"id label condition support limits") && spec?.label===o.label &&
      spec.condition===o.condition,"conditional");
    if (!spec) continue;
    for (const side of ["support","limits"]) {
      const links=o[side];
      check(links.every(id=>byRef.has(id)) && links.length===new Set(links).size,"links");
      for (const item of evidence) {
        const expected=spec[side].includes(item.kind) && (item.kind!=="product" || item.peer===own);
        check(links.includes(item.ref)===expected,side);
      }
    }
  }
}

/** Returns structural/semantic issues only, never a preferred answer. */
export function checkChoice({prompt,plan,receipt},facts,candidate) {
  const issues=new Set(),check=(ok,key)=>{if (!ok) issues.add(key);};
  try {
    const {problem,evidence}=candidate,{goal}=plan,{scope}=facts;
    check(fields(candidate,"method review_status confidence ledger problem evidence boundaries options") &&
      candidate.method==="choice-input-v1" && candidate.review_status==="internal" &&
      candidate.confidence==="conditional","unjudged");
    check(candidate.ledger===createHash("sha256").update(JSON.stringify(facts)).digest("hex"),"ledger");
    const mode=["monitor","adjust","premium","trial","message","follow"].includes(goal) ?
      "decision":["explain","overview"].includes(goal)?"explanation":"direct";
    check(plan.anchors.length && plan.anchors.every(k=>k.trim() && prompt.includes(k)) &&
      plan.needs.length && (goal!=="follow" || scope.peer) && Object.hasOwn(alternatives,goal) && same(problem,{prompt,mode,scope,
      needs:distinct(plan.needs),anchors:distinct(plan.anchors)}) && scope.goal===goal &&
      (plan.channel??null)===scope.channel && plan.subjects.find(r=>r.role==="own")?.sku===scope.sku &&
      (plan.subjects.find(r=>r.role==="competitor")?.sku??null)===scope.peer &&
      plan.subjects.length===(scope.peer?2:1) && plan.subjects.every(r=>r.category_code===scope.category_code &&
        r.version===scope.version && r.edition===scope.edition),"question");
    const index=(kind,peer,channel)=>JSON.stringify([kind,peer,channel]);
    const pending=new Map(evidence.map(r=>[index(r.kind,r.peer,r.channel),r]));
    check(pending.size===evidence.length && new Set(evidence.map(r=>r.ref)).size===evidence.length &&
      evidence.every(r=>fields(r,"ref peer channel kind value") && /^S[1-9][0-9]*$/.test(r.ref)),"unique");
    const take=(kind,value,peer=null,channel=null)=>{
      const key=index(kind,peer,channel);
      check(pending.has(key) && same(pending.get(key).value,value),"evidence-"+kind);
      pending.delete(key);
    };
    for (const r of facts.channels) verifyMarket(r,scope,receipt,take);
    for (const p of facts.profiles) {
      if (p.position || p.reasons.length || p.claims.length)
        take("product",{...shape(p,"model position reasons"),claims:p.claims.map(x=>x.evidence_id)},p.sku);
    }
    for (const p of facts.comparisons) {
      if (!p.quotes.length) take("unmatched",null,p.sku);
      for (const code of new Set(p.quotes.map(q=>q.basis)))
        take(({P:"partial",R:"lead",D:"bilateral"})[code],p.quotes.filter(q=>q.basis===code),p.sku);
    }
    check(!pending.size,"extra-evidence");
    const limits={};
    for (const {kind} of evidence) if (Object.hasOwn(bounds,kind)) limits[kind]=bounds[kind];
    check(same(candidate.boundaries,limits),"overreach");
    verifyOptions(candidate,goal,scope.sku,check);
  } catch {
    issues.add("incomplete");
  }
  return {method:"choice-check-v1",status:issues.size?"review":"verified",issues:[...issues]};
}
