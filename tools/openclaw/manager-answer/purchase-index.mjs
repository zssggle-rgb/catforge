// Research only. Neither an adverse trend nor a common quote is required to read a pair.
import { compare } from "./action-options.mjs";
import { compareValues } from "./value-comparison.mjs";

const order = (a,b) => a.sku.localeCompare(b.sku);
const unique = xs => [...new Set(xs)].sort();

// A price observation identifies a channel, never an official price change or WTP.
function market(row, pair, panel, goal, own) {
  const qty = goal==="销额" ? "revenue" : "units";
  const {shift, delta, spread, premium} = compare(panel.series[own],panel.series[pair.sku],qty);
  const [previous, current, ...omit] = pair.gaps;
  const window = [current,...omit];
  const higher = window.every(x=>x!=null && x>0) ? "A" :
    window.every(x=>x!=null && x<0) ? "B" : null;
  return {channel:row.channel, shift, delta, gap:[previous,current], last:pair.byWeek.at(-1),
    higher, spread, premium, weak:!!shift && shift[1]<0, other:pair.other, own:row.observed,
    share:row.shares, joint:pair.joint, without:pair.without};
}

function select(rows, key) {
  return rows.slice().sort((a,b)=>key(a)-key(b) || order(a,b))[0];
}

export function indexPurchases(context, inputs) {
  const {sku,goal} = context.scope;
  const rows = inputs.products.filter(p=>p.sku!==sku).sort(order).map(p=>{
    const pair = compareValues(context,p.sku);
    const common = pair?.shared.filter(s=>s.example).map(s=>s.name) ?? [];
    const markets = [];
    for (const row of context.stress.rows) {
      const match = row.pairs?.find(r=>r.sku===p.sku);
      if (!match) continue;
      const panel = inputs.panels.find(r=>r.channel===row.channel);
      markets.push(market(row,match,panel,goal,sku));
    }
    return {sku:p.sku,model:p.model,role:p.role,rank:p.rank,common:unique(common),
      markets:markets.sort((a,b)=>a.channel.localeCompare(b.channel)), focus:[], priceReference:[]};
  });
  // Keep pressure, value learning and price proximity separate. Never sum channels.
  for (const role of unique(rows.map(p=>p.role))) {
    const group = rows.filter(p=>p.role===role);
    for (const ch of unique(group.flatMap(p=>p.markets.map(m=>m.channel)))) {
      const record = p=>p.markets.find(m=>m.channel===ch);
      const comparable = group.filter(record);
      const weak = comparable.filter(p=>record(p).weak);
      const pressure = select(weak,p=>record(p).delta);
      if (pressure) pressure.focus.push({kind:"pressure",channel:ch});
      const priced = comparable.filter(p=>record(p).gap[1]!=null);
      select(priced,p=>Math.abs(record(p).gap[1]))?.priceReference.push(ch);
    }
    // For a missing value reference, prefer the same pressure direction.
    // For a winning subject use the reverse contrast. Volume only breaks a lack of signal.
    if (!group.some(p=>p.focus.length && p.common.length)) {
      const common = group.filter(p=>p.common.length);
      const options = common.length ? common : group.filter(p=>!p.focus.length);
      if (options.length && (common.length || !group.some(p=>p.focus.length))) {
        const adverse = options.some(p=>p.markets.some(m=>m.weak));
        const magnitude = p=>Math.max(0,...p.markets.filter(m=>adverse ? m.weak : m.shift?.[0]>0)
          .map(m=>Math.abs(m.delta)));
        const key = options.some(magnitude) ? p=>-magnitude(p) :
          p=>-Math.max(0,...p.markets.map(m=>m.other[1]));
        select(options,key).focus.push({kind:"reference"});
      }
    }
  }
  return rows;
}

// Keep originating SKU and statement IDs even if two benefits have the same title.
export function profileFor(product, prefix) {
  const profile = product.purchase;
  const uses = {};
  if (!profile) return null;
  if (profile.sku!==product.sku || profile.review_status!=="internal") throw Error("画像归属错误");
  const claims = new Map(product.sources.filter(s=>s.kind==="claim").map(s=>[s.evidence_id,s]));
  for (const [id,reason] of Object.entries(profile.reasons).sort(([a],[b])=>a.localeCompare(b))) {
    const paths = reason.uses.map(u=>{
      const refs = unique(u.evidence);
      const sources = refs.map(ref=>claims.get(ref));
      if (!refs.length || !u.standard.startsWith(product.sku+"/") ||
          !sources.every(s=>s?.links.some(l=>l.standard===u.standard && l.reasons.includes(id))))
        throw Error("购买理由缺少本款原文路径");
      const fields = unique(sources.flatMap(s=>s.links.filter(l=>
        l.standard===u.standard && l.reasons.includes(id)).flatMap(l=>l.parameters)));
      return {...u,evidence:refs,originals:sources.map(s=>s.value),fields};
    });
    if (paths.length) uses[prefix+id] = {sku:product.sku,id,role:reason.role,benefit:reason.benefit,paths};
  }
  return {sku:product.sku,position:profile.position,positionRefs:profile.position_refs,
    audience:profile.audience,headings:profile.headings ?? {},uses};
}
