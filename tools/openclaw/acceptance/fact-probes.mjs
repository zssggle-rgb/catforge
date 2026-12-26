// Optional, isolated perturbations. Return counts and issue codes only. Never write the input.
import {isDeepStrictEqual as same} from "node:util";
import {discoverFacts} from "../manager-answer/important-facts.mjs";
import {checkFacts} from "./fact-check.mjs";

export function probeFacts(plan,receipt,books) {
  const base=discoverFacts(plan,receipt,books), probes=[];
  const record=(kind,pass,channel)=>probes.push({kind,pass,channel});
  const test=(kind,edit,code,channel)=>{
    const copy=structuredClone(base);
    edit(copy);
    const check=checkFacts(plan,receipt,books,copy);
    record(kind,check.issues.includes(code),channel);
  };
  const alt=structuredClone(receipt);
  alt.decision_inputs.products.reverse();
  record("product-order",same(discoverFacts(plan,alt,books.slice().reverse()),base));
  const sku=base.scope.sku;
  for (const [index,row] of base.channels.entries()) {
    const channel=row.channel;
    const target=f=>f.channels[index];
    const mutate=(kind,fn,code)=>test(kind,f=>fn(target(f)),code,channel);
    if (row.oneUnit) mutate("omit-unit",r=>{r.oneUnit=false;},"unit-test");
    if (row.fourWeekTurns?.length) mutate("omit-week",r=>{r.fourWeekTurns=[];},"week-turn");
    if (row.trend?.direction) mutate("reverse-share",r=>{r.trend.direction*=-1;},"recent-direction");
    if (row.competition) {
      const leaders=row.competition.leaders;
      if (leaders.some(l=>l.role==="watch"))
        mutate("drop-watch",r=>{r.competition.leaders=r.competition.leaders.filter(l=>l.role!=="watch");},
          "leader-omission");
      if (leaders.some(l=>l.shared.length))
        mutate("erase-value",r=>{r.competition.leaders.find(l=>l.shared.length).shared=[];},"shared-evidence");
      const stale=books.map(b=>b.sku===sku && b.channel===channel ? {...b,edition:null} : b);
      const r=target(discoverFacts(plan,receipt,stale));
      record("stale-book",r.roster==="unreconciled" && !r.competition && same(row.pairs,r.pairs),channel);
    }
    if (row.pairs.some(p=>p.cheaperButLosing.length))
      mutate("miss-cheaper-loss",r=>{r.pairs.find(p=>p.cheaperButLosing.length).cheaperButLosing=[];},
        "price-counter");
    if (row.pairs.some(p=>p.recent.driver))
      mutate("erase-price-source",r=>{r.pairs.find(p=>p.recent.driver).recent.driver=null;},"price-source");
    if (row.pairs.some(p=>p.contrary.length))
      mutate("erase-counter",r=>{r.pairs.find(p=>p.contrary.length).contrary=[];},"price-counter");
    for (const [j,p] of row.pairs.entries()) if (p.reversals.length) {
      mutate("erase-reversal",r=>{r.pairs[j].reversals=[];},"composition");
      // Hold weekly prices fixed and use one sale per product per week. Update the
      // fixed denominator in the synthetic copy. Do not use the real census on it.
      const copy=structuredClone(receipt), panel=copy.decision_inputs.panels.find(t=>t.channel===channel);
      for (const id of [sku,p.sku]) for (let w=4;w<8;w++) {
        const cell=panel.series[id][w];
        if (!(cell?.units>0)) continue;
        const replacement={units:1,revenue:cell.revenue/cell.units};
        if (panel.included.includes(id)) for (const k of ["units","revenue"])
          panel.totals[w][k]=+panel.totals[w][k]-cell[k]+replacement[k];
        panel.series[id][w]=replacement;
      }
      const pair=target(discoverFacts(plan,copy)).pairs[j];
      record("equal-week-weights",!pair.reversals.length &&
        same(pair.weekly.map(x=>x.gap),p.weekly.map(x=>x.gap)),channel);
    }
  }
  const i=base.comparisons.findIndex(r=>r.quotes.some(q=>q.basis!=="D"));
  if (i>=0 && receipt.decision_inputs.comparisons?.[base.comparisons[i].sku]?.length)
    test("inflate-comparison",f=>{f.comparisons[i].quotes.find(q=>q.basis!=="D").basis="D";},"pair-strength");
  return probes;
}
