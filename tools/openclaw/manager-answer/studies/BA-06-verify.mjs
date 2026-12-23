import { createHash } from "node:crypto";
import { isDeepStrictEqual as equal } from "node:util";
import { monday, weekMs } from "./MR-05-verify.mjs";

function check(ok) {
  if (!ok) throw Error("单品诊断的主体、渠道周窗、市场或原始引用不符。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}

// Verify the exact full-view Writer payload, including the original questions and answers.
// Only the common runtime binds this checked copy to a trusted read.
function identity(data, q) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...payload } = data;
  const query = { view: "diagnosis", channel: q.channel ?? null, displayed_summary: null };
  const original = ["suggestions-v1", "ReviewedDiagnosis", payload, query, report, follow_ups, provenance.evidence];
  check(schema_version === "1.2" && generation === "rules" && !reply && equal(gaps, data.assessment.limitations) &&
    createHash("sha256").update(canonical(original)).digest("hex") === analysis_id);
}

function scaled(value) {
  const parts = /^(\d+)(?:\.(\d{1,4}))?$/u.exec(value);
  check(parts);
  return BigInt(parts[1] + (parts[2] ?? "").padEnd(4, "0"));
}

function period(p, end, observations) {
  check(p.expected_weeks === 4 && monday(p.last_week) === end && monday(p.first_week) === end - 3 * weekMs);
  const rows = observations.filter(r => (end - monday(r.week)) / weekMs >= 0 && end - monday(r.week) < 4 * weekMs);
  check(equal(p.evidence_ids, rows.map(r => r.evidence_id)));
  for (const [name, field, count] of [["units", "quantity", "reported_volume_weeks"],
                                     ["revenue", "amount", "reported_revenue_weeks"]]) {
    const values = rows.filter(r => r[field] !== null).map(r => scaled(r[field]));
    check(values.length === p[count] && (values.length === 4 ?
      values.reduce((a, b) => a + b) === scaled(p[name]) : p[name] === null));
  }
  const qty = p.units && scaled(p.units);
  if (!qty || p.revenue === null) check(p.average_cny === null);
  else check(scaled(p.average_cny) === (scaled(p.revenue) * 200n + qty) / (2n * qty) * 100n);
}

function split(c, row, place, key) {
  const item = row[key], m = c.market, a = c.own.previous, b = c.own.current;
  check(item.metric === key && item.unit === (key === "units" ? "台" : "元") &&
    item.previous === a[key] && item.current === b[key] &&
    equal(item.evidence_ids, [...a.evidence_ids, ...b.evidence_ids]));
  const full = ![a.units, a.revenue, b.units, b.revenue].includes(null);
  if (!m) {
    check(item.status === (full ? "no_market" : "incomplete") && item.cohort_sha256 === null &&
      item.check_first === "unknown" && item.relative_delta === null && item.market_delta === null);
    return;
  }
  const g = place.size.growth, comp = place.comparison[key], point = m[key];
  check(full && g.matched_skus > 1 && g.matched_skus === m.comparable_other_skus + 1 &&
    item.market_evidence_sha256 === place.size.evidence_sha256 && item.cohort_sha256 === m.cohort_sha256 &&
    [comp.previous, comp.current].every(p => p.fixed_sha256 === item.cohort_sha256) &&
    point.previous_share_pct === comp.previous.fixed_share_pct && point.current_share_pct === comp.current.fixed_share_pct &&
    comp.fixed_pp === point.delta_pp && comp.product_change === item.actual &&
    item.market_previous === g["previous_" + key] && item.market_current === g["current_" + key] &&
    item.others_delta === m["other_" + key + "_delta"] && item.benchmark === point.at_previous_share &&
    item.relative_delta === point.gap);
  const x = scaled(a[key]), y = scaled(b[key]), before = scaled(item.market_previous), now = scaled(item.market_current);
  const market = x * (before - now), own = x * now - y * before;
  const first = (!before || !now) ? "unknown" : market <= 0n && own <= 0n ? "neither" :
    market === own ? "both" : market > own ? "market" : "own";
  check(item.check_first === first && item.status === (before && now ? "comparable" : "no_denominator"));
}

function channel(data, i, end) {
  const c = data.channels[i], name = c.channel, row = data.assessment.channels[i], pos = data.position;
  const own = data.own, observations = own.retail.observations.filter(r => r.channel === name);
  const weeks = observations.map(r => monday(r.week));
  check(row.channel === name && equal(own.channel_trends[name].recent, c.own) &&
    weeks.every((v, i) => Number.isFinite(v) && v <= end && (!i || v > weeks[i-1])));
  period(c.own.previous, end - 4 * weekMs, observations);
  period(c.own.current, end, observations);
  const sites = pos?.places.filter(p => p.field === null && p.size.channel === name) ?? [];
  const place = sites[0];
  if (pos) {
    const ledgers = pos.retail.filter(r => r.channel === name);
    check(ledgers.length === 1 && equal(ledgers[0].retail, c.own.current) &&
      (!pos.windows.previous.length || equal(ledgers[0].previous, c.own.previous)));
  }
  check(sites.length <= 1 && row.market === (place?.market ?? null) &&
    (place?.comparison?.status === "comparable") === !!c.market);
  for (const key of ["units", "revenue"]) split(c, row, place, key);
  check(row.signal === (c.market?.signal ?? "unknown") &&
    equal(row.below_baseline, ["units", "revenue"].filter(k => c.market?.[k].recovery === "below")));
  for (const change of [c.sibling, ...data.peers.map(p => p.trends[name])].filter(Boolean))
    for (const k of ["current", "previous"]) check(change[k].first_week === c.own[k].first_week &&
      change[k].last_week === c.own[k].last_week && change[k].expected_weeks === 4);
  check((!c.sibling || data.sibling) && equal(Object.keys(c.peer_alignment).sort(), data.peers.map(p => p.identity.sku).sort()) &&
    equal(c.checks.map(r => r.factor), ["market", "sibling", "competition", "own_price", "consumer"]));
}

function references(data) {
  const evidence = data.provenance.evidence, rows = data.report.findings;
  let i = 0;
  function take(label, path) {
    const e = evidence[i], r = rows[i++];
    check(e.evidence_id === "E" + i && r.label === label && equal(r.evidence_refs, [e.evidence_id]) &&
      e.field_path === path && e.excerpt === r.detail);
  }
  take("保销量", "/assessment/units_order");
  take("保销额", "/assessment/revenue_order");
  take("当下核查", "/assessment/channels");
  for (const [k, c] of data.channels.entries()) {
    take(c.channel + "销量拆分", "/assessment/channels/" + k + "/units");
    take(c.channel + "销额拆分", "/assessment/channels/" + k + "/revenue");
    take(c.channel + "反例与核查", "/channels/" + k);
  }
  for (const [k, c] of data.channels.entries()) {
    take(c.channel + "成交", "/own/channel_trends/" + c.channel.replaceAll("~", "~0").replaceAll("/", "~1"));
    if (c.brand && data.assessment.channels[k].units.status !== "incomplete") take(c.channel + "品牌", "/channels/" + k + "/brand");
  }
  const plan = data.business_review;
  if (plan) {
    check(plan.watch.sku === data.own.identity.sku && plan.watch.version === data.version &&
      ["hold", "price_test", "copy_test"].includes(plan.action) &&
      (plan.action !== "copy_test" || (plan.proof_use === "draft" && plan.proof?.quote && plan.basis.includes(plan.proof.quote))) &&
      (!["analysis", "internal"].includes(plan.proof_use) || plan.action === "hold") &&
      (plan.channel === null || data.own.channels.includes(plan.channel)) &&
      equal(plan.watch.channels.map(r => r.channel), data.own.channels));
    for (const [label, key] of [["下周只做一件事", "choice"], ["取舍依据", "basis"], ["怎么验证", "verify"]]) {
      check(rows[i].detail === plan[key]);
      take(label, "/business_review/" + key);
    }
    for (const [k, item] of plan.watch.channels.entries()) {
      check(equal(item.subject, data.channels[k].own) && rows[i].detail === item.detail);
      take(item.channel + "重点跟踪", "/business_review/watch/channels/" + k);
    }
  }
  check(i === rows.length && i === evidence.length && data.follow_ups.length === 3);
}

export function verify(data, { args: q }) {
  const { own, position, scope, version, weekly_edition: weekly, sibling, assessment } = data;
  check(q.view === "diagnosis" && q.lookup === "model" && q.own && !q.compact && !data.compact &&
    Object.keys(q).every(k => ["own", "sibling", "lookup", "view", "channel", "category_code", "version"].includes(k)) &&
    data.question_id === "BA-06" && data.method_version === "1.1" && assessment.method_version === "1.0" &&
    own.role === "own" && own.identity.sku === own.retail.sku && !!q.sibling === !!sibling &&
    (!sibling || sibling.sku !== own.identity.sku) && equal(own.scope, scope) && scope.snapshot === data.provenance.snapshot_id &&
    (!q.category_code || q.category_code === scope.category_code) && version === own.version && (!q.version || q.version === version) &&
    equal(own.weekly_edition, weekly) && (weekly?.version ?? null) === data.provenance.weekly_version);
  if (position) check(position.question_id === "MR-05" && position.version === version && position.role === "own" &&
    equal(position.weekly_edition, weekly) && Object.keys(scope).every(k => position.scope[k] === scope[k]) &&
    ["sku","brand","model","node"].every(k => position.product[k] === own.identity[k]));
  const names = data.channels.map(c => c.channel);
  check(names.length === new Set(names).size && equal(names, own.channels) && names.length === assessment.channels.length &&
    (!q.channel || equal(names, [q.channel])) && own.retail.observations.every(r => r.sku === own.identity.sku && names.includes(r.channel)) &&
    data.peers.length <= 3 && data.peers.every(p => p.identity.sku !== own.identity.sku && p.relation_evidence_ids.length));
  const end = weekly ? monday(weekly.weeks.at(-1)) : Math.max(...own.retail.observations.map(r => monday(r.week)));
  for (const i of names.keys()) channel(data, i, end);
  check(equal(assessment.units_order[0] ?? [], data.largest_unit_gaps) &&
    equal(assessment.channels.filter(r => r.signal === "investigate").map(r => r.channel).sort(),
      [...data.investigate_channels].sort()));
  references(data);
  identity(data, q);
  return true;
}
