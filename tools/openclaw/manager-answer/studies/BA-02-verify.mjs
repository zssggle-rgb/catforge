import { createHash } from "node:crypto";
import { isDeepStrictEqual as equal } from "node:util";
import { monday } from "./BA-04-verify.mjs";

function check(ok) {
  if (!ok) throw Error("品牌风险的范围、名单、分母、排序或证据不一致。");
}
function canonical(v) {
  if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
  if (v && typeof v === "object") return "{" + Object.keys(v).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(v[k])).join(",") + "}";
  return JSON.stringify(v);
}
export const hash = v => createHash("sha256").update(canonical(v)).digest("hex");
const digest = v => /^[a-f0-9]{64}$/u.test(v);
const count = v => Number.isSafeInteger(v) && v >= 0;
const unique = xs => xs.length === new Set(xs).size;
const decimal = v => typeof v === "string" && v.trim() && Number.isFinite(Number(v));
const same = (a, b, scale = 1) => a == null || b == null ? a === b :
  Math.abs(a - b) <= 1e-10 * Math.max(scale, Math.abs(a), Math.abs(b));
const change = (before, now) => before === null || now === null ? null : now - before;
const ratio = (x, y) => x === null || !Number(y) ? null : 100 * x / y;
const weekMs = 604800000;

function identity(data, args) {
  const {schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...payload} = data;
  const query = { view: "brand_risk", brand: args.brand, market: args.market ?? null, fields: [],
    operation: "intersection", coverage: "all", week: args.week ?? null, weeks: args.weeks ?? 1,
    compare_week: args.compare_week ?? null, channel: args.channel ?? null, category_code: args.category_code,
    dimension: "market", offset: args.offset ?? 0, limit: args.limit ?? 5, displayed_summary: args.displayed_summary ?? null };
  if (Object.hasOwn(args, "operating_goal")) {
    check(["units","revenue"].includes(args.operating_goal) && data.operating_review?.method_version === "1.0" &&
      data.operating_review.goal === args.operating_goal && data.operating_review.checks.length === data.reviews.length);
    query.operating_goal = args.operating_goal;
  } else check(data.operating_review == null);
  check(Object.keys(args).every(k => Object.hasOwn(query, k) ? equal(args[k], query[k]) :
    k === "version" ? data.version === args.version : k === "ai" && args.ai === false));
  check(data.question_id === "BA-02" && schema_version === "1.2" && data.method_version === "1.0" &&
    data.decision_version === "1.0" && generation === "rules" && !reply && equal(gaps, data.limitations) &&
    data.version && args.brand && args.view === query.view && args.brand === data.brand_name &&
    data.market_name === query.market && args.category_code === data.scope.category_code &&
    data.scope.snapshot === provenance.snapshot_id && digest(data.market_edition) && digest(provenance.weekly_version) &&
    data.weekly_edition.version === provenance.weekly_version && data.category_dependence === "selected_category_only" &&
    data.channel_dependence === "unverified_additivity" &&
    hash(["suggestions-v1", "BrandRiskPage", payload, query, report, follow_ups, provenance.evidence]) === analysis_id);
  return query;
}

function windows(data, q) {
  const labels = new Map(data.weekly_edition.weeks.map(w => [monday(w), w]));
  check(!labels.has(NaN) && labels.size === data.weekly_edition.weeks.length && labels.size &&
    count(q.weeks) && q.weeks >= 1 && q.weeks <= 13);
  const end = q.week ? monday(q.week) : Math.max(...labels.keys());
  const prior = q.compare_week ? monday(q.compare_week) : end - q.weeks * weekMs;
  const period = last => Array.from({length:q.weeks}, (_, i) => labels.get(last - (q.weeks - 1 - i) * weekMs));
  const now = period(end), before = period(prior), older = period(prior - q.weeks * weekMs);
  check(now.every(Boolean) && equal(now, data.windows.current) && prior <= end - q.weeks * weekMs &&
    (before.every(Boolean) ? equal(before, data.windows.previous) : !q.compare_week && !data.windows.previous.length) &&
    equal(data.earlier_window, prior === end - q.weeks * weekMs && before.every(Boolean) && older.every(Boolean) ? older : []));
}

function dependence(c, data) {
  check(count(c.matched_skus) && c.matched_skus <= data.brand_members &&
    c.growth_count + c.decline_count <= c.matched_skus && typeof c.reporting_conflict === "boolean");
  for (const dir of ["growth", "decline"]) {
    const up = dir === "growth", gross = c["gross_"+dir], leaders = c[dir+"_leaders"];
    const n = c[dir+"_count"], items = c[dir+"_contributors"], pct = c["top_three_"+dir+"_share_pct"];
    check(count(n) && items.length === Math.min(n,3) && leaders.length <= n &&
      (c.matched_skus ? decimal(gross) && (n ? gross > 0 : Number(gross) === 0) : gross === null));
    let total = 0;
    for (const [i,r] of items.entries()) {
      const delta = r.revenue_delta;
      check(decimal(delta) && (up ? delta > 0 : delta < 0) && r.sku && r.model && r.evidence_ids.length &&
        same(r.share_of_gross_pct,ratio(Math.abs(delta),gross)) &&
        (!i || Math.abs(delta) <= Math.abs(items[i-1].revenue_delta)));
      check((Number(delta) === Number(items[0].revenue_delta)) === (leaders[i] === r.model));
      total += Math.abs(delta);
    }
    check(unique(items.map(r => r.sku)) && same(pct,ratio(total,gross)) &&
      (n > 3 ? total <= Number(gross) : !n || same(total,gross)));
  }
  const first = c.growth_contributors[0];
  check(c.largest_growth_share_pct === (first?.share_of_gross_pct ?? null));
  if (c.matched_skus) check(decimal(c.net_revenue) && decimal(c.net_units) &&
    same(c.net_revenue,c.gross_growth-c.gross_decline,Number(c.gross_growth)));
  else check(c.net_units === null && c.net_revenue === null);
  check(same(c.after_one_leader,first ? c.net_revenue-first.revenue_delta : null,Number(c.gross_growth)) &&
    c.half_or_more === (first ? 2*first.revenue_delta >= Number(c.gross_growth) : null) &&
    c.turns_nonpositive === (first ? c.net_revenue > 0 && c.after_one_leader <= 0 : null));
}

function basis(b, dates, d, data) {
  check(count(b.market_skus) && b.market_skus <= d.members && count(b.brand_skus) &&
    b.brand_skus <= Math.min(b.market_skus,data.brand_members) && count(b.own_skus) &&
    b.own_skus <= Math.min(b.brand_skus,data.brand_own_members) && digest(b.members_sha256) &&
    digest(b.brand_sha256) && digest(b.evidence_sha256) && equal(b.periods.map(p=>p.weeks),dates));
  for (const p of b.periods) {
    for (const side of ["market","brand"]) for (const k of ["units","revenue"]) {
      const v = p[side+"_"+k];
      check(b[side+"_skus"] ? decimal(v) && v >= 0 && Number(v) <= Number(p["market_"+k]) : v === null);
    }
    check(same(p.share_pct,ratio(p.brand_revenue,p.market_revenue)) && digest(p.evidence_sha256));
  }
}

function decision(d, data) {
  const dates = [data.windows.previous,data.windows.current];
  check(count(d.members) && d.members <= data.market_members && digest(d.signal_sha256) &&
    ["market","battlefield","need"].includes(d.kind) && d.key && d.label && d.next_check &&
    typeof d.reporting_conflict === "boolean" && typeof d.short_conflict === "boolean");
  basis(d.matched,dates,d,data);
  check(!!d.three === !!data.earlier_window.length);
  if (d.three) {
    basis(d.three,[data.earlier_window,...dates],d,data);
    check(d.three.market_skus <= d.matched.market_skus && d.three.brand_skus <= d.matched.brand_skus);
  }
  const [a,b] = d.matched.periods, delta = change(a.share_pct,b.share_pct);
  check(same(d.group_delta,change(a.market_revenue,b.market_revenue),Number(b.market_revenue)));
  const top = d.biggest_declines[0];
  check(unique(d.biggest_declines.map(x=>x.sku)) && d.biggest_declines.length <= d.matched.brand_skus);
  for (const x of d.biggest_declines)
    check(x.sku && x.model && typeof x.own === "boolean" && Number(x.previous) > Number(x.current) &&
      Number(x.previous) <= Number(a.brand_revenue) && Number(x.current) <= Number(b.brand_revenue) &&
      same(x.previous-x.current,top.previous-top.current) && x.evidence_ids.length === 2*dates[1].length);
  const path = d.three?.periods.map(p=>p.share_pct) ?? [];
  const continuous = d.kind !== "need" && path.length && !path.includes(null) &&
    Number(path[0]) > Number(path[1]) && Number(path[1]) > Number(path[2]);
  if (continuous) {
    const [,ref,end] = d.three.periods;
    check(d.exclusions.length && unique(d.exclusions.map(x=>x.sku)) && d.exposure_cny > 0 &&
      same(d.exposure_cny,ref.brand_revenue*end.market_revenue/ref.market_revenue-end.brand_revenue,Number(end.market_revenue)));
    for (const x of d.exclusions) {
      check(x.sku && x.model && x.revenue.length === 3 && x.remaining_pct.length === 3 &&
        x.evidence_ids.length === 3*dates[1].length && same(x.revenue[2],d.exclusions[0].revenue[2]));
      for (const [i, period] of d.three.periods.entries()) {
        check(decimal(x.revenue[i]) && x.revenue[i] >= 0 && Number(x.revenue[i]) <= Number(period.brand_revenue) &&
          same(x.remaining_pct[i],d.three.brand_skus === 1 ? null :
            ratio(period.brand_revenue-x.revenue[i],period.market_revenue-x.revenue[i])));
      }
      const [p,q,r] = x.remaining_pct.map(Number);
      check(x.still_declining === (x.remaining_pct.includes(null) ? null : p > q && q > r));
    }
    check(d.urgency === (delta === null || delta >= 0 || d.reporting_conflict || d.latest_share_change_pp > 0 ?
      "check_sample" : d.exclusions.every(x=>x.still_declining) ? "persistent" : "sensitive"));
  } else {
    const [old, prior, latest] = path.map(Number);
    check(d.exposure_cny === null && !d.exclusions.length &&
      d.urgency === (d.kind === "need" ? "none" : delta < 0 ? "watch" :
        path.length && !path.includes(null) && old > prior && prior < latest ? "recovered" : "none"));
  }
  if (d.group_delta > 0 && d.weight_delta_pp > 0) {
    check(d.capture === (delta === null ? "unknown" : delta < 0 ? "lagging" :
      Number(b.brand_revenue) > Number(a.brand_revenue) ? "captured" : "unknown"));
  } else check(["short_only","none"].includes(d.capture));
}

function signal(row,d) {
  check(hash(row) === d.signal_sha256 && ["kind","key","label","channel","members","market_name"]
    .every(k => row[k] === d[k]) && row.market_revenue_delta === d.group_delta &&
    row.market_weight_delta_pp === d.weight_delta_pp);
  for (const [s,b] of [[row.matched_brand,d.matched],[row.persistent,d.three]]) {
    if (!b) check(s === null);
    else check(s.market_skus === b.market_skus && s.brand_skus === b.brand_skus &&
      s.evidence_sha256 === b.evidence_sha256 && equal(s.share_pct,b.periods.map(p=>p.share_pct)));
  }
  const delta = change(...row.matched_brand.share_pct);
  check(same(row.brand_share_delta_pp,delta,100) &&
    row.flags.includes("persistent_share_loss") === (d.exposure_cny !== null) &&
    row.flags.includes("share_loss_watch") === (d.urgency === "watch") &&
    row.flags.includes("growing_scope") === (d.group_delta > 0 && d.weight_delta_pp > 0));
}

const risks = ["check_sample","persistent","sensitive","watch","recovered","none"];
const captures = ["captured","lagging","unknown","short_only","none"];
const growthKey = d => [captures.indexOf(d.capture),Number(d.reporting_conflict || d.short_conflict),
  -d.group_delta,-d.weight_delta_pp,d.kind,d.market_name ?? "",d.key];
function riskKey(d) {
  const [a,b] = (d.exposure_cny === null ? d.matched : d.three).periods.slice(-2);
  return [risks.indexOf(d.urgency),-d.exposure_cny,-b.market_revenue,change(a.share_pct,b.share_pct) ?? 0,
    d.kind,d.market_name ?? "",d.key,d.channel];
}
function compare(a,b) {
  for (const [i,v] of a.entries()) if (v !== b[i]) return v < b[i] ? -1 : 1;
  return 0;
}

function references(data) {
  const {report:{findings}, provenance:{evidence}, reviews, decisions, concentration} = data;
  const checks = data.operating_review?.checks ?? [];
  check(findings.length === reviews.length*3+1+checks.length && evidence.length === findings.length);
  function cite(i, label, path) {
    const row = findings[i], ref = evidence[i];
    check(row.label === label && ref.field_path === path && ref.excerpt === row.detail &&
      equal(row.evidence_refs,[ref.evidence_id]) && ref.evidence_id === "E"+(i+1));
  }
  let next = 0;
  for (const [i,r] of reviews.entries()) {
    const c = concentration[i];
    dependence(c,data);
    const entries = decisions.map((d,j)=>j).filter(j=>decisions[j].channel === c.channel);
    check(r.channel === c.channel && r.missing_brand_groups === entries.filter(j=>!decisions[j].matched.brand_skus).length &&
      r.risk === (entries.find(j=>decisions[j].urgency !== "none") ?? null));
    const candidates = entries.filter(j=>j !== r.risk && decisions[j].capture !== "none");
    candidates.sort((a,b)=> compare(growthKey(decisions[a]),growthKey(decisions[b])));
    check(r.opportunity === (candidates[0] ?? null) && count(r.overlap_skus) &&
      r.overlap_skus <= Math.min(decisions[r.risk]?.members ?? 0,decisions[r.opportunity]?.members ?? 0));
    cite(i*3,c.channel+"增长依赖","/concentration/"+i);
    for (const [index,j,title] of [[r.risk,1,"风险与反证"],[r.opportunity,2,"增长与承接"]]) {
      const path = index === null ? "/reviews/"+i : "/decisions/"+index;
      if (index !== null) signal(data.priority_signals[next++],decisions[index]);
      cite(i*3+j,c.channel+title,path);
    }
  }
  check(next === data.priority_signals.length && data.follow_ups.length === 3);
  cite(3*reviews.length,"授权范围","/brand_members");
  for (const [i,r] of checks.entries()) {
    const slot = 3*reviews.length+1+i;
    check(r.channel === reviews[i].channel && r.risk_index === reviews[i].risk &&
      r.detail === findings[slot].detail && digest(r.brand_sha256) && digest(r.environment_sha256));
    cite(slot,r.channel+"首查与改判","/operating_review/checks/"+i);
  }
  const base = Math.max(0,concentration.findIndex(c=>c.matched_skus));
  for (const [j,q] of data.follow_ups.entries()) {
    const row = findings[3*base+j];
    check(q.question.startsWith(reviews[base].channel) && q.answer === row.detail && equal(q.evidence_refs,row.evidence_refs));
  }
}

export function verify(data,{args}) {
  const q = identity(data,args);
  windows(data,q);
  const {decisions, reviews, concentration, signal_count:n, signals} = data;
  const channels = concentration.map(c=>c.channel);
  check(count(data.market_members) && count(data.brand_members) && count(data.brand_own_members) &&
    data.brand_members <= data.market_members && data.brand_own_members <= data.brand_members &&
    unique(channels) && channels.length && reviews.length === channels.length && (!q.channel || equal(channels,[q.channel])) &&
    count(q.offset) && (!q.offset || args.version && q.offset < n) && q.offset === data.offset &&
    count(q.limit) && q.limit && q.limit <= 30 && q.limit === data.limit && n === decisions.length &&
    signals.length === Math.min(q.limit,n-q.offset) && data.next_offset === (q.offset+q.limit<n ? q.offset+q.limit : null));
  check(unique(decisions.map(d=>canonical([d.kind,d.key,d.market_name,d.channel]))));
  for (const [i,d] of decisions.entries()) {
    check(channels.includes(d.channel) && (!i || compare(riskKey(decisions[i-1]),riskKey(d)) <= 0));
    decision(d,data);
  }
  for (const [i,row] of signals.entries()) signal(row,decisions[i+q.offset]);
  references(data);
  return true;
}
