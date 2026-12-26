// Recompute from sealed rows. No discovery functions, model responses or case IDs.
import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { contrasts } from "./business-panel.mjs";

const hash=ids=>createHash("sha256").update(JSON.stringify(ids)).digest("hex");
const cents=n=>Number.isFinite(n) ? +n.toFixed(2) : null;
const keys=rows=>rows.map(x=>x.sku).sort();
const known=v=>v!=null && /^\d+(\.\d+)?$/.test(String(v));
const delta=(a,b)=>a!=null && b!=null ? cents(b-a) : null;
const qty=r=>known(r?.units) ? +r.units : null;
const price=r=>qty(r)>0 && known(r.revenue) ? r.revenue/r.units : null;
const rate=(a,b)=>a!=null && b>0 ? cents(100*a/b) : null;
const usable=refs=>Array.isArray(refs) && refs.length && refs.every(s=>typeof s==="string" && s.trim());
const add=ns=>ns.every(Number.isFinite) ? ns.reduce((a,b)=>a+b,0) : null;

function checkPair(actual,ref,weekly,other,dates,check) {
  const gap=weekly.map((r,i)=>delta(price(other[i]),price(r)));
  check(same(actual.weekly.map(r=>r.gap),gap),"weekly-price");
  const flips=[];
  for (const j of [0,1]) {
    const pooled=ref.ownMinusPeer[j], section=gap.slice(j*2,j*2+2);
    if (pooled && section.every(v=>v!=null) &&
        (pooled<0 && Math.min(...section)>0 || pooled>0 && Math.max(...section)<0))
      flips.push({pooled,weekly:section,weeks:dates.slice(j*2,j*2+2),
        ownUnits:weekly.slice(j*2,j*2+2).map(qty),otherUnits:other.slice(j*2,j*2+2).map(qty)});
  }
  check(same(actual.reversals,flips),"composition");
  const [a,b]=ref.recentPriceChanges;
  for (const [key,i,x,y] of [["recent",0,a,b],["last",2,delta(price(weekly[2]),price(weekly[3])),
    delta(price(other[2]),price(other[3]))]]) {
    const [before,after]=ref.ownMinusPeer.slice(i,i+2);
    const driver=x==null || y==null || before===after ? null :
      Math.abs(x)>Math.abs(y) ? "own" : Math.abs(x)<Math.abs(y) ? "other" : "both";
    // JSON stores a rounded -0 as 0. Numeric equality still rejects missing,
    // stringified and nonzero changes and preserves the complete field set.
    const expected={before,after,own:x,other:y,driver};
    check(Object.keys(actual[key]).length===Object.keys(expected).length &&
      Object.entries(expected).every(([k,v])=>actual[key][k]===v),"price-source");
  }
  check(same(actual.units,ref.units.slice(0,2)),"peer-volume");
}

function checkBook(actual,panel,book,scope,peers,check) {
  const ids=Object.keys(book.members).sort(), own=book.members[scope.sku], rows=[];
  check(hash(ids)===panel.cohort && panel.cohort===book.cohort && ids.length===panel.comparable &&
    book.channel===panel.channel && book.sku===scope.sku &&
    ["version","edition","instance","source_id","category_code","project_id","weeks"]
      .every(k=>same(scope[k],book[k])),"census-binding");
  check(actual.evidence===book.evidence_sha256 && same(actual.graphWeeks,book.graph_weeks),"census-source");
  for (const sku of panel.included) check(same(book.members[sku]?.series,panel.series[sku]),"member");
  for (const [i,t] of panel.totals.entries()) for (const key of ["units","revenue"]) {
    const total=ids.reduce((s,id)=>s+Number(book.members[id].series[i][key]),0);
    check(Math.abs(total-Number(t[key]))<1e-6,"census-total");
  }
  const totals=panel.totals.slice(-4).map(qty);
  const left=totals[0]+totals[1],right=totals[2]+totals[3];
  for (const sku of ids.filter(id=>id!==scope.sku)) {
    const m=book.members[sku],units=m.series.slice(-4).map(qty),[a,b,c,d]=units;
    const points=left && right ? cents(100*(c+d)/right-100*(a+b)/left) : null;
    rows.push({sku,units,points,gain:c+d-a-b,final:d-c,scale:c+d,price:cents(price(m.series[7]))});
  }
  check(actual.growing===rows.filter(r=>r.final>0).length,"growing");
  const winners=[];
  for (const row of rows) {
    const fields=["scale","gain","points","final"].filter(k=>row[k]>0 && !rows.some(r=>r[k]>row[k]));
    if (!fields.length) continue;
    const target=book.members[row.sku], member=actual.leaders.find(m=>m.sku===row.sku);
    winners.push(row.sku);
    if (!member) continue;
    const shared=Object.entries(target.leads).filter(([k,t])=>own?.leads[k]?.topic===t.topic)
      .map(([code,r])=>({code,topic:r.topic,left:own.leads[code].benefits,right:r.benefits}))
      .sort((a,b)=>a.code.localeCompare(b.code));
    const role=peers.includes(row.sku) ? "tracked" : !own?.brand || !target.brand ? "unknown" :
      own.brand===target.brand ? "sibling" : "watch";
    check(same(member.shared,shared),"shared-evidence");
    check(member.role===role && member.model===target.model && same(member.signals,fields) &&
      Object.keys(row).every(k=>same(member[k],row[k])),"leader-position");
  }
  check(same(keys(actual.leaders),winners.sort()),"leader-omission");
}

function checkMarket(row,panel,inputs,scope,books,check) {
  const {sku,peer,weeks}=scope;
  const ref=contrasts(inputs,panel,sku,peer);
  const all=panel.series[sku], own=all.slice(-4), totals=panel.totals.slice(-4).map(qty);
  const dates=weeks.slice(-4),fixed=panel.included.includes(sku);
  const shares=own.map((r,i)=>fixed ? rate(qty(r),totals[i]) : null);
  check(row.evidence===panel.evidence_sha256 && row.cohort===panel.cohort,"ledger");
  check(same(row.units,ref.ownQty.slice(0,2)) && same(row.weeklyUnits,own.map(qty)) &&
    same(row.group,ref.totals.slice(0,2)) && same(row.lastGroup,totals.slice(2)) &&
    row.lastPrice===cents(price(own[3])),"market");
  const [a,b]=ref.ownQty;
  const tie=[a,b].every(Number.isInteger) && Math.abs(b-a)===1;
  check(row.oneUnit===tie && row.tiedShare===(tie && fixed ? rate(a,ref.totals[1]+a-b) : null),"unit-test");
  check(fixed ? same(row.trend.weekly,shares) &&
    same([row.trend.early,row.trend.late],ref.ownShare.slice(0,2)) : row.trend===null,"share");
  if (fixed && shares.every(Number.isFinite)) {
    const sign=(left,right)=>Math.sign(right-left);
    const raw=own.map((r,i)=>qty(r)/totals[i]),[prior,current]=[a/ref.totals[0],b/ref.totals[1]];
    const direction=sign(prior,current);
    const sensitive=dates.filter((_,i)=>direction && (i<2 ? sign(raw[1-i],current) :
      sign(prior,raw[5-i]))!==direction);
    check(direction===row.trend.direction && same(row.trend.sensitive,sensitive),"recent-direction");
  }
  if (fixed && panel.comparable>1 && all.every(r=>known(r?.units) && known(r?.revenue))) {
    const base=add(all.slice(0,4).map(qty)),total=add(panel.totals.slice(0,4).map(qty));
    const residual=i=>add(own.map(qty).filter((_,j)=>j!==i))-base*add(totals.filter((_,j)=>j!==i))/total;
    if (total>0 && add(totals)>0) check(same(row.fourWeekTurns,dates.filter((_,i)=>
      add(totals)!==totals[i] && cents(residual(i))*cents(residual(-1))<0)),"week-turn");
  }
  const peers=inputs.products.filter(p=>p.role==="peer" && (!peer || peer===p.sku));
  check(same(keys(row.pairs),keys(peers)),"peer-scope");
  const alerts=new Map();
  function alert(kind,id) {
    if (!alerts.has(kind)) alerts.set(kind,[]);
    if (id) alerts.get(kind).push(id);
  }
  if (tie) alert("one-unit");
  const pricing=["follow","premium","trial","adjust"].includes(scope.goal);
  for (const p of peers) {
    const r=row.pairs.find(v=>v.sku===p.sku);
    if (!r) continue;
    const other=panel.series[p.sku].slice(-4);
    checkPair(r,ref.peers[peers.indexOf(p)],own,other,dates,check);
    const low=[],against=[];
    for (let j=0;j<4;j++) {
      const sum=add([qty(own[j]),qty(other[j])]),x=r.weekly[j];
      check(x.share===shares[j] && x.mix===rate(qty(own[j]),sum) && x.week===dates[j],"weekly-basis");
      if (!j) continue;
      const y=r.weekly[j-1];
      if (![x.gap,y.gap,shares[j],shares[j-1]].every(Number.isFinite)) continue;
      if (x.gap<0 && y.gap<0 && shares[j]<shares[j-1]) low.push([dates[j-1],dates[j]]);
      const move=x.gap-y.gap;
      if (!move) continue;
      const measures=[];
      if ((x.share-y.share)*move>=0) measures.push("固定组份额");
      if (x.mix!=null && y.mix!=null && (x.mix-y.mix)*move>=0) measures.push("双款内部占比");
      if (measures.length) against.push(dates[j-1]+"→"+dates[j]+" 相对成交价"+
        (move>0 ? "上升" : "下降")+"，"+measures.join("与")+(move>0 ? "未降" : "未升"));
    }
    check(same(r.cheaperButLosing,low) && same(r.contrary,against),"price-counter");
    if (r.reversals.length) alert("price-composition",p.sku);
    if ((pricing || peer) && low.length) alert("cheaper-losing",p.sku);
    if (pricing && against.length) alert("price-counter",p.sku);
    if (pricing && (r.recent.driver || r.last.driver)) alert("price-source",p.sku);
    if (fixed && ref.totals[0]>0 && ref.totals[1]>0 && a!=null && b!=null &&
        a*ref.totals[1]>b*ref.totals[0] && r.recent.before!=null && r.recent.after>r.recent.before &&
        r.recent.after!=null) alert("gap-up-share-down",p.sku);
  }
  if (peer || scope.goal==="facts") check(row.roster==="out-of-scope" && !row.competition,"named-only");
  else {
    const roster=books.filter(x=>x.sku===sku && x.channel===row.channel);
    if (roster.length || row.competition) {
      check(roster.length===1 && row.roster==="verified" && !!row.competition,"roster");
      if (row.competition) {
        checkBook(row.competition,panel,roster[0],scope,keys(peers),check);
        for (const m of row.competition.leaders) alert(m.role,m.sku);
      }
    } else check(row.roster==="unavailable","roster");
  }
  if (row.fourWeekTurns?.length || row.trend?.sensitive.length) alert("week-sensitive");
  if (row.trend?.direction && row.trend.direction*(b-a)<=0) alert("relative-divergence");
  if (scope.goal==="facts") alerts.clear();
  check(row.focus.length===alerts.size && [...alerts].every(([kind,ids])=>
    same(row.focus.find(r=>r.kind===kind)?.peers,ids.sort())),"priority");
}

function checkValue(result,inputs,scope,check) {
  const products=inputs.products.filter(p=>p.sku===scope.sku ||
    p.role==="peer" && (scope.peer ? scope.peer===p.sku : scope.goal!=="copy"));
  check(same(keys(result.profiles),keys(products)) &&
    same(keys(result.comparisons),keys(products.filter(p=>p.role==="peer"))),"value-scope");
  for (const p of products) {
    const r=result.profiles.find(x=>x.sku===p.sku), profile=p.purchase;
    const reasons=Object.entries(profile?.reasons??{}).filter(([,v])=>v.role!=="待核" &&
      v.uses.some(u=>u.evidence.length));
    check(r?.model===p.model && r.reasons.length===reasons.length &&
      reasons.every(([k,v])=>r.reasons.some(x=>x.code===k && x.role===v.role && x.benefit===v.benefit &&
        same(x.refs,[...new Set(v.uses.flatMap(u=>u.evidence))].sort()))),"reason");
    check(same(r?.position,profile?.position && usable(profile.position_refs) ?
      {text:profile.position,refs:profile.position_refs} : null),"position");
    const sources=(p.sources??[]).filter(s=>s.kind==="claim" && s.value && s.evidence_id);
    check(r?.claims.length===sources.length && sources.every(s=>r.claims.some(c=>
      c.evidence_id===s.evidence_id && c.label===s.label && c.value===s.value &&
      c.boundary===s.boundary)),"claim");
    if (p.role!=="peer") continue;
    const pair=result.comparisons.find(x=>x.sku===p.sku);
    const quotes=inputs.comparisons?.[p.sku]??[];
    if (quotes.length) {
      const valid=quotes.filter(q=>q.topic && q.left && q.right && usable(q.left_ids) && usable(q.right_ids) &&
        ["D","P","R"].includes(q.basis));
      check(valid.length===pair.quotes.length && valid.every(q=>pair.quotes.some(x=>same(x,q))),"pair-strength");
    } else for (const q of pair.quotes) {
      const both=[inputs.products.find(x=>x.sku===scope.sku),p].every((prod,i)=>{
        const side=i ? "right" : "left",refs=q[side+"_ids"];
        return usable(refs) && refs.every(id=>prod.sources.some(s=>s.evidence_id===id && s.kind==="claim" &&
          q[side].includes(s.value)));
      });
      check(both && (q.basis==="R" || (inputs.outcomes?.[p.sku]??[]).some(o=>o.match===q.basis &&
        same(o.left,q.left_ids) && same(o.right,q.right_ids))),"fallback");
    }
    check(same(pair.questions,(inputs.outcomes?.[p.sku]??[]).map(({axis,questions,match,left,right})=>
      ({axis,questions,match,left,right}))),"choice-boundary");
  }
}

/** Check a serialised candidate. No exception details or private passages in findings. */
export function checkFacts(plan,receipt,books,result) {
  const issues=new Set(),check=(ok,key)=>{if (!ok) issues.add(key);};
  try {
    const inputs=receipt.decision_inputs,scope=result.scope,own=plan.subjects.find(s=>s.role==="own");
    const peer=plan.subjects.find(s=>s.role==="competitor")?.sku??null;
    check(result.method==="operating-facts-v1" && result.review_status==="internal" &&
      result.confidence==="conditional" && scope.goal===plan.goal && scope.sku===own.sku &&
      scope.peer===peer && scope.channel===(plan.channel??null) && scope.sku===receipt.own.identity.sku &&
      scope.edition===inputs.edition && scope.version===receipt.version && scope.source===receipt.analysis_id &&
      scope.market===inputs.market && same(scope.weeks,inputs.weeks) &&
      ["instance","category_code","source_id","project_id"].every(k=>scope[k]===receipt.scope[k]) &&
      plan.subjects.every(s=>s.edition===inputs.edition && s.version===receipt.version &&
        s.category_code===scope.category_code),"binding");
    const trade=["overview","monitor","explain","trial","follow","adjust","premium"].includes(plan.goal) ||
      (plan.needs??[]).some(k=>["pressure","volume","share","gap"].includes(k));
    const panels=trade ? inputs.panels.filter(p=>!plan.channel || p.channel===plan.channel) : [];
    check(same(result.channels.map(r=>r.channel).sort(),panels.map(p=>p.channel).sort()) &&
      !result.missingChannels.length && (!trade || panels.length>0),"channel");
    for (const panel of panels) {
      const row=result.channels.find(r=>r.channel===panel.channel);
      if (row) checkMarket(row,panel,inputs,scope,books,check);
    }
    if (plan.goal==="facts" && !plan.needs.some(k=>k==="claim" || k==="value"))
      check(!result.profiles.length && !result.comparisons.length,"unasked-value");
    else checkValue(result,inputs,scope,check);
  } catch {
    issues.add("incomplete");
  }
  return {method:"fact-check-v1",status:issues.size ? "review" : "verified",issues:[...issues]};
}
