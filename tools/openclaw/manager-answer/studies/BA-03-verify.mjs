import { createHash } from "node:crypto";
import { isDeepStrictEqual as equal } from "node:util";
import { monday } from "./CR-03-verify.mjs";

function check(value) {
  if (!value) throw Error("经营环境回执的范围、同款、分母或引用不一致。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const hash = v => createHash("sha256").update(canonical(v)).digest("hex");
const digest = v => /^[a-f0-9]{64}$/u.test(v);
const count = n => Number.isSafeInteger(n) && n >= 0;
const unique = xs => new Set(xs).size === xs.length;
const same = (a, b) => a == null || b == null ? a === b :
  Math.abs(Number(a) - Number(b)) <= 1e-10 * Math.max(1, Math.abs(Number(a)), Math.abs(Number(b)));
const delta = (a, b) => a == null || b == null ? null : Number(b) - Number(a);
const share = (a, b) => a == null || !(Number(b) > 0) ? null : Number(a) * 100 / Number(b);
const sum = xs => xs.every(x => x === null) ? null : xs.reduce((a, x) => a + Number(x), 0);
const kinds = { scope: "全范围", market: "基础市场", battlefield: "价值战场", need: "需求关联货品" };
const weekMs = 604800000;

function identity(data, args) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...payload } = data;
  const query = { view: "environment", market: args.market ?? null, fields: args.fields ?? [], operation: "intersection",
    coverage: "all", week: args.week ?? null, weeks: args.weeks ?? 1, compare_week: args.compare_week ?? null,
    channel: args.channel ?? null, category_code: args.category_code, dimension: "market", offset: args.offset ?? 0,
    limit: args.limit ?? 5, displayed_summary: args.displayed_summary ?? null, brand: null };
  check(Object.keys(args).every(k => Object.hasOwn(query, k) ? equal(args[k], query[k]) :
    k === "version" ? args.version === data.version : k === "ai" && args.ai === false));
  check(args.view === query.view && args.category_code === data.scope.category_code &&
    schema_version === "1.2" && ["rules", "fallback"].includes(generation) && !reply &&
    provenance.snapshot_id === data.scope.snapshot && provenance.weekly_version === data.weekly_edition.version &&
    digest(data.market_edition) && digest(provenance.weekly_version) && equal(gaps, data.limitations) &&
    data.question_id === "BA-03" && data.method_version === "1.0" && data.change_version === "1.0" &&
    equal(data.source_methods, { "MR-04": "1.0", "CI-03": "1.0", "CR-03": "1.1" }));
  check(hash(["suggestions-v1", "EnvironmentPage", payload, query, report, follow_ups, provenance.evidence]) === analysis_id);
  return query;
}

function windows(data, q) {
  const labels = new Map(data.weekly_edition.weeks.map(w => [monday(w), w]));
  check(!labels.has(NaN) && labels.size && labels.size === data.weekly_edition.weeks.length &&
    count(q.weeks) && q.weeks > 0 && q.weeks <= 13);
  const end = q.week ? monday(q.week) : Math.max(...labels.keys());
  const prior = q.compare_week ? monday(q.compare_week) : end - q.weeks * weekMs;
  const period = last => Array.from({ length: q.weeks }, (_, i) => labels.get(last - (q.weeks - 1 - i) * weekMs));
  const now = period(end), before = period(prior);
  check(now.every(Boolean) && equal(data.windows.current, now) && prior <= end - q.weeks * weekMs &&
    (before.every(Boolean) ? equal(data.windows.previous, before) : !q.compare_week && !data.windows.previous.length));
  return labels.get(end - weekMs);
}

function direction(amount, points, identical) {
  if (amount === null || points === null) return "unknown";
  if (identical) return "same_scope";
  if (!Number(amount) || !Number(points)) return "flat";
  if (amount > 0) return points > 0 ? "expansion" : "lagging";
  return points > 0 ? "resilient" : "contraction";
}

function movement(m, denominator) {
  check(count(m.comparable_skus));
  for (const k of ["revenue", "units"]) {
    const a = m["previous_" + k], b = m["current_" + k];
    check([a, b].every(x => m.comparable_skus ? x !== null && Number(x) >= 0 : x === null) &&
      same(m[k + "_delta"], delta(a, b)));
  }
  check(same(m.current_share_pct, share(m.current_revenue, denominator.current_revenue)) &&
    same(m.previous_share_pct, share(m.previous_revenue, denominator.previous_revenue)) &&
    same(m.share_delta_pp, delta(m.previous_share_pct, m.current_share_pct)));
}

function reporting(row, periods, scope) {
  const { market: m, observed: o, reporting: r, own } = row;
  const parts = [own, row.unbranded, ...row.rivals.map(v => v.movement)];
  movement(m, scope.market);
  parts.forEach(v => movement(v, m));
  const sign = own.share_delta_pp;
  check(row.own_position === (sign === null ? "unknown" : sign > 0 ? "gained_share" : sign < 0 ? "lost_share" : "stable_share") &&
    unique(row.rivals.map(v => v.brand)) && row.rivals.every(v => !!v.brand && v.movement.comparable_skus > 0) &&
    sum(parts.map(v => v.comparable_skus)) === m.comparable_skus &&
    row.direction === direction(m.revenue_delta, m.share_delta_pp, m.comparable_skus === scope.market.comparable_skus));
  check(o.channel === row.channel && o.growth.matched_skus === m.comparable_skus &&
    equal(r.groups.map(g => g.status), ["matched", "current_only", "previous_only", "partial", "absent"]) &&
    r.groups.every(g => count(g.members) && digest(g.members_sha256) && digest(g.evidence_sha256)) &&
    sum(r.groups.map(g => g.members)) === row.members && r.groups[0].members === m.comparable_skus &&
    r.groups[0].evidence_sha256 === row.matched_evidence_sha256);
  const conflicts = [];
  for (const k of ["units", "revenue"]) {
    for (const p of ["current", "previous"]) {
      const key = p + "_" + k;
      check(o[p].expected_cells === row.members * periods[p].length &&
        sum(r.groups.map(g => g[p][k + "_cells"])) === o[p][k + "_cells"] &&
        same(sum(r.groups.map(g => g[p][k])), o[p][k]) &&
        same(sum(parts.map(v => v[key])), m[key]) && same(o.growth[key], m[key]) &&
        same(r.groups[0][p][k], m[key]));
    }
    const raw = r.observed_delta[k], fixed = r.matched_delta[k];
    check(same(raw, delta(o.previous[k], o.current[k])) && same(fixed, m[k + "_delta"]) &&
      same(r.reporting_delta[k], delta(fixed, raw)));
    if (Number(raw) * Number(fixed) < 0) conflicts.push(k);
  }
  check(equal(r.conflicts, conflicts));
}

function contrast(row, scope, last, prior) {
  const c = row.contrast;
  if (!prior) return check(c === null);
  check(c.prior_week === prior && c.last_week === last &&
    c.common_long.group_sha256 === c.common_short.group_sha256 &&
    c.common_long.scope_sha256 === c.common_short.scope_sha256 &&
    c.common_long.group_skus === c.common_short.group_skus && c.common_long.group_skus <= row.market.comparable_skus &&
    c.common_short.group_skus <= c.short.group_skus &&
    c.membership_changed === (scope.reporting.groups[0].members_sha256 !== c.short.scope_sha256));
  for (const key of ["short", "common_long", "common_short"]) {
    const a = c[key], ref = scope.contrast[key];
    check(digest(a.evidence_sha256) && digest(a.group_sha256) && a.scope_sha256 === ref.group_sha256 &&
      a.scope_skus === ref.group_skus && a.scope_previous === ref.previous && a.scope_current === ref.current &&
      a.group_skus <= a.scope_skus && a.group_skus <= row.members &&
      same(delta(a.previous, a.current), a.revenue_delta) &&
      same(delta(share(a.previous, a.scope_previous), share(a.current, a.scope_current)), a.weight_delta_pp) &&
      a.direction === direction(a.revenue_delta, a.weight_delta_pp, a.group_skus === a.scope_skus));
  }
  const reverse = (a, b) => ["revenue_delta", "weight_delta_pp"].filter(k => a[k] * b[k] < 0);
  check(equal(c.reversed_metrics, reverse({ ...row.market, weight_delta_pp: row.market.share_delta_pp }, c.short)) &&
    equal(c.common_reversed_metrics, reverse(c.common_long, c.common_short)) &&
    c.short_only_expansion === (c.short.direction === "expansion" && !["expansion", "unknown"].includes(row.direction)));
}

function rows(data, q, prior) {
  const { changes, channels, total_shifts: total } = data;
  const end = q.offset + q.limit, n = channels.length;
  check(equal(data.selection, { market: q.market, fields: q.fields, operation: q.operation, coverage: q.coverage }) &&
    q.fields.length <= 1 && (!q.fields.length || q.market) && n && unique(channels) && channels.every(Boolean) &&
    (!q.channel || equal(channels, [q.channel])) && count(total) && total > 0 && changes.length === total * n &&
    data.offset === q.offset && count(q.offset) && (!q.offset || q.channel && q.offset < total) &&
    count(q.limit) && q.limit > 0 && q.limit <= 30 && data.limit === q.limit &&
    data.shifts.length === Math.min(q.limit, total - q.offset) && data.next_offset === (end < total ? end : null));
  const keys = new Set();
  for (const [i, r] of changes.entries()) {
    const scope = changes[i % n], pos = Math.floor(i / n), first = changes[pos * n];
    const id = [r.kind, r.market_name, r.key, r.channel].join("\0");
    check(!keys.has(id) && channels[i % n] === r.channel && (pos === 0) === (r.kind === "scope") &&
      count(r.members) && r.members <= data.coverage.members && scope.members === data.coverage.members &&
      digest(r.members_sha256) && digest(r.member_evidence_sha256) && digest(r.matched_evidence_sha256) &&
      ["kind", "market_name", "key", "label", "members", "members_sha256", "member_evidence_sha256"]
        .every(k => r[k] === first[k]));
    keys.add(id);
    if (q.market && r.kind === "market") check(r.key === q.market);
    if (q.market && r.kind === "battlefield") check(r.market_name === q.market);
    if (r.competition) check(r.kind === "battlefield" && !q.fields.length && r.competition.skus === r.market.comparable_skus);
    else check(!r.head_changes);
    reporting(r, data.windows, scope);
    contrast(r, scope, data.windows.current.at(-1), prior);
    if (pos < q.offset || pos >= end) continue;
    const s = data.shifts[pos - q.offset], channel = s.channels[i % n];
    check(s.channels.length === n && unique(s.members) && s.members.length === r.members &&
      hash([...s.members].sort()) === r.members_sha256 &&
      ["kind", "market_name", "key", "label", "member_evidence_sha256"].every(k => s[k] === r[k]) &&
      hash(channel.evidence_ids) === r.matched_evidence_sha256 && equal(channel.evidence_ids.slice(0, 3), r.evidence_examples));
    const { evidence_ids, gaining_rivals, ...values } = channel;
    check(Object.keys(values).every(k => equal(values[k], r[k])));
  }
  if (q.fields.length) check(changes.some(r => r.kind === "battlefield" && r.key === q.fields[0]));
}

function references(data) {
  const { changes, reviews, report: { findings }, provenance: { evidence } } = data;
  check(reviews.length === data.channels.length * 4 && findings.length === reviews.length + 1);
  let cursor = 0;
  function cite(item, paths, title) {
    check(item.label === title && paths.length && paths.length === item.evidence_refs.length);
    for (const [i, path] of paths.entries()) {
      const e = evidence[cursor++];
      check(e.evidence_id === item.evidence_refs[i] && e.field_path === path && (i || e.excerpt === item.detail));
    }
  }
  for (const [j, r] of reviews.entries()) {
    const ids = changes.flatMap((v, i) => v.channel === r.channel && v.kind === r.kind ? [i] : []);
    check(r.channel === data.channels[Math.floor(j / 4)] && r.kind === Object.keys(kinds)[j % 4] &&
      unique(r.indices) && r.indices.length === ids.length && ids.every(i => r.indices.includes(i)) &&
      unique(r.leaders) && r.leaders.every(i => ids.includes(i)) && !!ids.length === !!r.leaders.length);
    const first = r.leaders[0];
    const paths = ids.length ? [first, ...r.indices.filter(i => i !== first)].map(i => "/changes/" + i) : ["/reviews/" + j];
    cite(findings[j], paths, r.channel + kinds[r.kind]);
  }
  cite(findings.at(-1), ["/coverage"], "范围与交集");
  check(cursor === evidence.length && data.follow_ups.length === 3);
  for (const [i, kind] of ["scope", "battlefield", "need"].entries()) {
    const q = data.follow_ups[i];
    const selected = reviews.findIndex(r => r.kind === kind && q.question.startsWith(r.channel));
    check(selected >= 0 && equal(q.evidence_refs,
      [...findings[selected].evidence_refs, ...(i === 2 ? findings.at(-1).evidence_refs : [])]));
  }
}

export function verify(data, { args }) {
  const q = identity(data, args);
  check(!q.offset || args.version === data.version);
  rows(data, q, windows(data, q));
  references(data);
  return true;
}
