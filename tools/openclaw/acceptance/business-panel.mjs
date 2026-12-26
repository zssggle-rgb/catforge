// Recompute from the sealed ledger, never from the writer's explanation.
// The optional roster has volumes for previous four, early two, late two and final week.
import assert from "node:assert/strict";

const valid = x => (typeof x==="string" || typeof x==="number") &&
  String(x).trim() !== "" && Number.isFinite(Number(x)) && +x >= 0;
const round = n => Number.isFinite(n) ? +n.toFixed(2) : null;
const percent = (n, total) => n != null && total > 0 ? 100*n/total : null;
const diff = (a,b) => a == null || b == null ? null : a-b;

function windows(series) {
  assert.equal(series.length,8);
  return [[4,6],[6,8],[6,7],[7,8]].map(([start,end])=>{
    const rows=series.slice(start,end);
    const sum=k=>rows.every(r=>valid(r?.[k])) ? rows.reduce((n,r)=>n+Number(r[k]),0) : null;
    const units=sum("units"), revenue=sum("revenue");
    return {units,price:units>0 && revenue!=null ? revenue/units : null};
  });
}

function roster(panel, extra) {
  if (!extra) return;
  const {rank,totals}=extra;
  if (rank.length!==panel.comparable || new Set(rank.map(r=>r.sku)).size!==rank.length) return;
  const quantities=rows=>[rows.slice(0,4),rows.slice(4,6),rows.slice(6),rows.slice(7)]
    .map(part=>part.every(r=>valid(r?.units)) ? part.reduce((s,r)=>s+Number(r.units),0) : null);
  const equal=(a,b)=>b.length===4 && a.every((n,i)=>n!=null && n===b[i]);
  if (!equal(quantities(panel.totals),totals) ||
      !rank.every(r=>r.sku && r.model && r.nums.every(n=>Number.isFinite(n) && n>=0) &&
        r.nums.length===4 && r.nums[3]<=r.nums[2]) ||
      !totals.every((n,i)=>rank.reduce((v,r)=>v+r.nums[i],0)===n)) return;
  for (const sku of panel.included) {
    const row=rank.find(r=>r.sku===sku);
    if (!row || !equal(quantities(panel.series[sku]),row.nums)) return;
  }
  return rank;
}

export function contrasts(inputs, panel, own, peer, extra) {
  const totals=windows(panel.totals).map(r=>r.units);
  assert.ok(totals.every(n=>n!=null));
  const subject=windows(panel.series[own]);
  const peers=inputs.products.filter(p=>p.role==="peer" && (!peer || p.sku===peer));
  const visible=[own,...peers.map(p=>p.sku)];
  const fixed=sku=>panel.included.includes(sku);
  const ownQty=subject.map(x=>x.units);
  const data={channel:panel.channel, fixedCount:panel.comparable, shown:visible.filter(fixed).length,
    totals, ownQty, ownPrice:subject.map(x=>round(x.price)),
    ownShare:fixed(own) ? ownQty.map((n,i)=>round(percent(n,totals[i]))) : null};
  data.peers=peers.map(p=>{
    const series=windows(panel.series[p.sku]);
    const gap=series.map((r,i)=>diff(subject[i].price,r.price));
    const row={model:p.model,fixed:fixed(p.sku),units:series.map(r=>r.units),
      prices:series.map(r=>round(r.price)),ownMinusPeer:gap.map(round),
      recentPriceChanges:[diff(subject[1].price,subject[0].price),diff(series[1].price,series[0].price),
        diff(gap[1],gap[0])].map(round)};
    if (fixed(p.sku) && fixed(own)) row.ownShareExcludingPeer=series.map((r,i)=>
      round(percent(ownQty[i],diff(totals[i],r.units))));
    return row;
  });
  // Named comparisons cannot expand to a different competitor. Accept a separate
  // census only for the same snapshot/channel and after independently reconciling totals.
  if (peer || !extra || extra.sku!==own || extra.edition!==inputs.edition || extra.channel!==panel.channel)
    return data;
  const all=roster(panel,extra);
  if (!all) return {...data,rosterMismatch:true};
  const rows=all.filter(r=>r.sku!==own).map(({sku,model,nums:[,a,b,c]})=>{
    const shares=[a,b,b-c,c].map((n,i)=>percent(n,totals[i]));
    return {sku,model,shown:visible.includes(sku),units:[a,b,b-c,c],gain:b-a,
      sharePoints:round(diff(shares[1],shares[0])),shares:shares.map(round)};
  });
  const leaders=new Set();
  for (const key of ["gain","sharePoints"]) {
    const best=Math.max(0,...rows.map(r=>r[key]??0));
    for (const row of rows) if (best>0 && row[key]===best) leaders.add(row);
  }
  return {...data,leaders:[...leaders]};
}

// Mechanical sensitivity checks are leads, not errors in the answer.
export function observations(panel) {
  const [before,after]=panel.ownQty;
  const direction=(a,b)=>a==null || b==null ? null : Math.sign(b-a);
  const signals=[];
  const note=(kind,model)=>signals.push({channel:panel.channel,kind,model});
  if (Number.isInteger(before) && Number.isInteger(after) && Math.abs(after-before)===1)
    note("one-unit-sensitive");
  for (const member of panel.leaders??[]) if (!member.shown)
    note("outside-shortlist",member.model);
  for (const p of panel.peers) {
    const [own,peer,gap]=p.recentPriceChanges;
    if (gap && Math.abs(own)>Math.abs(peer)) note("own-led-gap",p.model);
    if (!panel.ownShare) continue;
    if (gap>0 && after!=null && before!=null && after<before && direction(...panel.ownShare)===-1)
      note("widening-gap-with-loss",p.model);
    if (p.ownShareExcludingPeer) {
      const sign=direction(...panel.ownShare.slice(2));
      if (sign && direction(...p.ownShareExcludingPeer.slice(2))===-sign)
        note("last-share-sensitive",p.model);
    }
  }
  return signals;
}
