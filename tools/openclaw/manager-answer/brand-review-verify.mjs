import { isDeepStrictEqual as equal } from "node:util";
import { hash } from "./studies/BA-02-verify.mjs";

const check = ok => { if (!ok) throw Error("经营复盘的版本、证据或对象不一致。"); };

// Same fields and order as review_scope.market_week. A SKU without a sale
// still belongs to the population and contributes an explicit null.
export function marketWeek({channel,week,members}) {
  const keys = Object.keys(members).sort((a,b)=>Buffer.compare(Buffer.from(a),Buffer.from(b)));
  return hash([channel,week,keys.map(sku=>{
    const m = members[sku];
    check(m.sku === sku);
    return [sku,m.model,m.brand,m.market,m.role,m.transaction];
  })]);
}

function scopeRow(brand, c, data) {
  const rows = data.changes.filter(r => r.channel === c.channel && r.kind === "scope");
  const row = rows[0], fixed = row.reporting.groups[0];
  check(rows.length === 1 && row.members === brand.market_members &&
    equal(row.observed,c.market) && row.members_sha256 === c.market_members_sha256 &&
    data.market_week_sha256[c.channel] === c.market_week_sha256 &&
    row.market.comparable_skus === c.matched.market_skus);
  for (const d of c.drivers) {
    check(fixed.members_sha256 === d.matched_market_sha256 && fixed.evidence_sha256 === d.market_evidence_sha256 &&
      row.market["previous_"+d.metric] === d.market_before && row.market["current_"+d.metric] === d.market_after);
  }
  return row;
}

function leaders(rows, metric, sign) {
  const delta = r => sign * r.change[metric + "_delta"];
  const present = rows.filter(r => r.change && delta(r) > 0);
  const maximum = present.reduce((best, r) => Math.max(best,delta(r)),0);
  return present.filter(r => delta(r) === maximum).sort((a,b) => a.sku < b.sku ? -1 : 1);
}

function rank(d) {
  const [a,b] = (d.exposure_cny == null ? d.matched : d.three).periods.slice(-2);
  return [d.urgency, Number(d.exposure_cny), Number(b.market_revenue),
    a.share_pct == null || b.share_pct == null ? 0 : b.share_pct - a.share_pct];
}

function checkRisk(brand, c, data, i, environment) {
  const {goal, checks} = data.operating_review, item = checks[i];
  const {products, product_count, next_offset, ...ledger} = c;
  const rows = c.mix.products;
  const group = data.decisions[item.risk_index];
  const members = rows.filter(r => item.group_skus.includes(r.sku) && r.change);
  check(item.channel === c.channel && hash(ledger) === item.brand_sha256 &&
    equal(item.losses, leaders(rows,goal,-1)) && equal(item.offsets,leaders(rows,goal,1)) &&
    equal(item.group_losses,leaders(members,goal,-1)) && item.group_skus.length === members.length);
  if (group) {
    const tied = data.decisions.flatMap((d,j) => d.channel === c.channel && equal(rank(d),rank(group)) ? [j] : []);
    check(equal(item.tied_risks,tied) && hash(members.map(m => m.sku).sort()) === group.matched.brand_sha256 &&
      equal(item.group_skus,members.map(m => m.sku).sort()) && group.matched.brand_skus === members.length);
  } else check(!item.tied_risks.length && !members.length && item.group_index === null);
  if (environment) {
    const changes = environment.changes;
    check(item.environment_sha256 === hash(changes.filter(row => row.channel === c.channel)) &&
      changes[item.scope_index] === scopeRow(brand,c,environment));
    if (group) {
      const g = changes[item.group_index];
      check(["market_name","kind","key","label","channel","members"].every(k=>g[k] === group[k]) &&
        g.reporting.groups[0].members_sha256 === group.matched.members_sha256 &&
        g.market.revenue_delta === group.group_delta && g.market.share_delta_pp === group.weight_delta_pp);
      for (const [j,p] of group.matched.periods.entries()) {
        const period = j ? "current_" : "previous_";
        check(p.market_revenue === g.market[period+"revenue"] && p.market_units === g.market[period+"units"]);
      }
    }
  }
  const driver = c.drivers.find(d => d.metric === goal);
  const conflict = c.drivers.some(d => d.opposite_share || d.opposite_amount) ||
    group?.urgency === "check_sample" || group?.reporting_conflict ||
    environment?.changes[item.scope_index].reporting.conflicts.length;
  const expected = !driver.reconciled ? "coverage" : conflict ? "conflict" :
    goal === "revenue" && ["persistent","sensitive"].includes(group?.urgency) ? group.urgency :
    item.losses.length ? "product" : "observe";
  check(item.reason === expected || (!environment && driver.reconciled && item.reason === "conflict"));
}

// Called before an optional ordering step, then each adapter verifies the
// entire independently issued page (including the analysis ID and evidence).
export function verifyJoin(brand, data, id, environment) {
  const record = id === "PS-03" ? data.pricing_ladder : data;
  check(data.version === brand.version && equal(record.scope,brand.scope) &&
    equal(record.weekly_edition,brand.weekly_edition) && data.analysis_id !== brand.analysis_id);
  const channels = brand.channels.map(c=>c.channel);
  if (id === "PS-03") {
    const roster = brand.channels[0].mix.products;
    const declared = Object.values(record.members).filter(m=>m.brand === brand.brand_name);
    check(!brand.market_name && record.brand === brand.brand_name && equal(channels,[record.channel]) &&
      record.week === brand.windows.current.at(-1) && !record.compare_channel && !data.pricing_review.items.length &&
      Object.keys(record.members).length === brand.market_members && marketWeek(record) === brand.channels[0].market_week_sha256 &&
      declared.length === roster.length && roster.every(r=>{
        const m = record.members[r.sku];
        return m?.model === r.model && m.brand === brand.brand_name && m.market === r.market && m.in_brand_scope === r.own;
      }));
    return;
  }
  check(data.market_edition === brand.market_edition && equal(data.windows,brand.windows));
  if (id === "BA-03") {
    check(equal(data.channels,channels) && data.selection.market === brand.market_name &&
      !data.selection.fields.length && data.selection.coverage === "all");
    for (const c of brand.channels) scopeRow(brand,c,data);
    return;
  }
  check(id === "BA-02" && equal(data.concentration.map(c=>c.channel), channels) &&
    ["brand_name","market_name","brand_members","brand_own_members","market_members"].every(k=>data[k] === brand[k]));
  brand.channels.forEach((c,i)=>checkRisk(brand,c,data,i,environment));
}
