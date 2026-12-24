import { createHash } from "node:crypto";
import { monday, weekMs } from "./MR-05-verify.mjs";
import { requireInput } from "../study-kit.mjs";

function check(condition) {
  if (!condition) throw Error("品牌增长空间的主体、比较条件、位置或凭据不符。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const hash = value => createHash("sha256").update(canonical(value)).digest("hex");
const equal = (a, b) => canonical(a) === canonical(b);
const digest = value => /^[0-9a-f]{64}$/u.test(value);
const distinct = items => new Set(items).size === items.length;
const count = value => Number.isSafeInteger(value) && value >= 0;
const same = (a, b) => equal([...a].sort(), [...b].sort());
const defaults = { min_market_revenue: null, min_matched_pct: "80", fast_growth_pct: "0", slow_growth_pct: "0" };
const gap = "渠道准入、在售及供货能力未核实。不能由已有成交推断可进入或承诺未来销量。";

function identity(data, args) {
  const { analysis_id, schema_version, report, follow_ups, gaps, provenance, reply, generation, ...page } = data;
  const b = data.brand_position;
  check(schema_version === "1.2" && !reply && generation === "rules" && data.question_id === "MR-02" &&
    b.question_id === "MR-01" && [b, data, data.review].every(item => item.method_version === "1.0") &&
    args.view === "opportunity" && args.opportunity_review === true && b.brand_name === args.brand &&
    args.category_code === b.scope.category_code && data.version === b.version && (!args.version || data.version === args.version) &&
    b.scope.snapshot === provenance.snapshot_id && b.weekly_edition.version === provenance.weekly_version &&
    data.summary.startsWith(b.brand_name + " · ") && data.review.market === (args.market ?? null));
  const { version, rules, ...rest } = args;
  const conditions = { ...defaults, ...rules };
  check(equal(data.rules, conditions) && data.review.reference_coverage_pct === defaults.min_matched_pct &&
    Number(conditions.min_matched_pct) > 0 && Number(conditions.min_matched_pct) <= 100 &&
    (conditions.min_market_revenue === null || Number(conditions.min_market_revenue) > 0) &&
    Number(conditions.fast_growth_pct) >= 0 && Number(conditions.slow_growth_pct) >= -100 &&
    Number(conditions.slow_growth_pct) <= Number(conditions.fast_growth_pct));
  const query = { market: null, fields: [], operation: "intersection", coverage: "all", week: null, weeks: 1,
    compare_week: null, displayed_summary: null, channel: null, dimension: "market", offset: 0, limit: 5,
    ...rest, rules: rules ? conditions : null };
  check(hash(["suggestions-v1", "OpportunityPage", page, query, report, follow_ups, provenance.evidence]) === analysis_id);
  check(data.review.channels.length && equal(gaps, [gap]));
  return { ...query, version };
}

function checkWindows(b, q) {
  const labels = new Map(b.weekly_edition.weeks.map(w => [monday(w), w]));
  const last = q.week ? monday(q.week) : Math.max(...labels.keys());
  const prior = q.compare_week ? monday(q.compare_week) : last - q.weeks * weekMs;
  check(labels.size && !labels.has(NaN) && labels.size === b.weekly_edition.weeks.length &&
    count(q.weeks) && q.weeks > 0 && q.weeks <= 13 && last - prior >= q.weeks * weekMs);
  const range = end => Array.from({ length: q.weeks }, (_, i) => labels.get(end - (q.weeks - i - 1) * weekMs));
  const before = range(prior);
  check(range(last).every(Boolean) && equal(b.windows.current, range(last)) &&
    (before.every(Boolean) ? equal(b.windows.previous, before) : !q.compare_week && !b.windows.previous.length));
}

// Arithmetic checks are for validation only. The original Decimal result remains the sole source of findings.
function near(value, expected) {
  return expected === null ? value === null : value != null && Number.isFinite(Number(value)) &&
    Math.abs(Number(value) - expected) < 1e-8 * Math.max(1, Math.abs(expected));
}
const ratio = (num, den) => num == null || !Number(den) ? null : Number(num) * 100 / Number(den);
// Subtract decimal strings before converting to Number. Adjacent large amounts can
// differ by only 0.0001 yuan and repeated fractions can have a very small gap.
function diff(x, y) {
  if (x == null || y == null) return null;
  const pair = [x, y].map(value => {
    const [, digits, fraction = "", exponent = "0"] = /^(-?\d+)(?:\.(\d+))?(?:[Ee]([+-]?\d+))?$/u.exec(value);
    const scale = fraction.length - Number(exponent);
    check(Math.abs(scale) <= 300);
    return { n: BigInt(digits + fraction), scale };
  });
  const scale = Math.max(...pair.map(v => v.scale));
  const [a, b] = pair.map(v => v.n * 10n ** BigInt(scale - v.scale));
  return Number((a - b) + "e" + -scale);
}

function screen(r, rules, minCoverage) {
  const p = r.position, growth = p.market_growth.revenue_pct, gap = p.revenue_share_gap_pp;
  const size = diff(p.denominator.revenue, r.capacity_floor_cny);
  const coverage = diff(r.comparable_members_pct, minCoverage);
  if (size === null || growth === null || gap === null || coverage === null || coverage < 0) return "unknown";
  if (size >= 0 && diff(growth, rules.fast_growth_pct) > 0 && Number(gap) < 0) return "growth_candidate";
  return Number(gap) > 0 && diff(growth, rules.slow_growth_pct) <= 0 ? "strong_low_growth" : "other";
}

function entry(e, base, group, b, q) {
  const { row: r, bridge: f } = e, p = r.position, g = p.market_growth;
  const anchor = base.brand?.revenue_share_pct ?? null;
  check(digest(e.members_sha256) && digest(p.weekly_evidence_sha256) && p.market && !p.band &&
    (!p.brand || p.brand.key === q.brand) && (!q.market || p.market === q.market) &&
    p.baseline_revenue_share_pct === anchor && group.capacity_floor === r.capacity_floor_cny &&
    count(g.matched_skus) && g.matched_skus * q.weeks <= p.denominator.expected_cells &&
    near(r.comparable_members_pct, ratio(g.matched_skus * q.weeks, p.denominator.expected_cells)) &&
    near(p.brand?.revenue_share_pct ?? null, ratio(p.brand?.revenue, p.denominator.revenue)));
  const previous = g.previous_revenue, current = g.current_revenue;
  check(b.windows.previous.length ? digest(f.evidence_sha256) : f.evidence_sha256 === null && !g.matched_skus);
  check(near(f.market_delta, diff(current, previous)) && near(f.brand_delta, diff(f.brand_current, f.brand_previous)) &&
    near(g.revenue_pct, ratio(f.market_delta, previous)) &&
    near(f.share_previous_pct, ratio(f.brand_previous, previous)) && near(f.share_current_pct, ratio(f.brand_current, current)) &&
    near(f.share_delta_pp, diff(f.share_current_pct, f.share_previous_pct)) &&
    near(p.revenue_share_gap_pp, diff(p.brand?.revenue_share_pct, anchor)));
  if (f.share_delta_pp === null) check(f.market_effect === null && f.share_effect === null);
  else {
    check(Number(previous) > 0 && Number(current) > 0 && f.brand_delta !== null &&
      near(f.market_effect, Number(f.market_delta) * Number(f.share_previous_pct) / 100) &&
      near(f.share_effect, Number(current) * Number(f.share_delta_pp) / 100));
  }
  const rules = q.rules ?? defaults;
  check(r.status === screen(r, rules, rules.min_matched_pct) &&
    e.default_coverage_status === screen(r, rules, defaults.min_matched_pct) &&
    (r.status === "unknown") === Boolean(r.missing.length) &&
    e.low_base === (previous === null || group.previous_median === null ? null : diff(previous, group.previous_median) < 0));
}

function checkTable(data, q) {
  const { entries, channels, rows_sha256 } = data.review;
  const b = data.brand_position, rows = entries.map(e => e.row), stop = q.offset + q.limit;
  check(count(q.offset) && (!q.offset || q.version && q.offset < rows.length) && count(q.limit) && q.limit > 0 && q.limit <= 30 &&
    equal(rows.slice(q.offset, stop), data.rows) && rows.length === data.row_count && hash(rows) === rows_sha256 &&
    data.next_offset === (stop < rows.length ? stop : null) && distinct(rows.map(({ position: p }) =>
      canonical([p.channel, p.market, p.field]))) && distinct(channels.map(c => c.channel)) &&
    b.rows.length === channels.length && (!q.channel || channels.length === 1 && channels[0].channel === q.channel) &&
    rows.every(r => channels.some(c => c.channel === r.position.channel)));
  const footprints = [];
  for (const [index, c] of channels.entries()) {
    const base = b.rows[index];
    check(base.channel === c.channel && !base.market && !base.field && !base.band && c.access === "unverified" &&
      (!base.brand || base.brand.key === q.brand) && digest(base.weekly_evidence_sha256) &&
      distinct(c.benchmarks.map(v => v.market)) && c.benchmarks.every(v => digest(v.evidence_sha256)));
    const ids = rows.flatMap((r, i) => r.position.channel === c.channel ? [i] : []);
    for (const i of ids) {
      entry(entries[i], base, c, b, q);
      const p = rows[i].position;
      const benchmark = c.benchmarks.find(item => item.market === p.market);
      check(benchmark && (p.field || benchmark.observed === p.denominator.revenue &&
        benchmark.fixed_previous === p.market_growth.previous_revenue && benchmark.evidence_sha256 === p.weekly_evidence_sha256));
    }
    const status = name => ids.filter(i => rows[i].status === name);
    check(same(c.candidates, status("growth_candidate")) && same(c.strong_slow, status("strong_low_growth")) &&
      same(c.incomplete, status("unknown")) && same(c.losing_share, ids.filter(i =>
        Number(entries[i].bridge.market_delta) > 0 && Number(entries[i].bridge.share_delta_pp) < 0)) &&
      equal(c.added, c.candidates.filter(i => entries[i].default_coverage_status !== "growth_candidate")) &&
      equal(c.removed, c.incomplete.filter(i => entries[i].default_coverage_status === "growth_candidate")));
    const selected = [], seen = new Set();
    for (const [i] of [c.candidates, c.losing_share, c.strong_slow, c.incomplete]) {
      if (i === undefined || seen.has(entries[i].members_sha256)) continue;
      selected.push(i);
      seen.add(entries[i].members_sha256);
    }
    check(selected.length ? equal(selected, c.selected) : c.selected.length === Math.min(1, ids.length) &&
      c.selected.every(i => ids.includes(i)));
    if (!c.candidates.length) check(c.footprint === null);
    else {
      const fp = data.footprints[c.footprint];
      check(fp.market_rows === c.candidates.length && fp.members > 0 && fp.observed_capacity.channel === c.channel &&
        digest(fp.observed_capacity.evidence_sha256) && fp.observed_capacity.current.expected_cells === fp.members * q.weeks);
      footprints.push(c.footprint);
    }
  }
  check(same(footprints, data.footprints.map((_, i) => i)));
}

function findings(data) {
  const { review, provenance, report, follow_ups } = data;
  const primary = [], optional = [];
  let n = 0, j = 0;
  function cite(path, source, text) {
    const e = provenance.evidence[n++];
    check(e.evidence_id === "E" + n && e.field_path === path && e.source === source && e.excerpt === text);
    return e.evidence_id;
  }
  const table = cite("/review", "全量机会位置 " + review.rows_sha256, data.summary.split("。")[0] + "。");
  const rule = cite("/rules", "本次条件", follow_ups[0].answer);
  check(report.context.startsWith(follow_ups[0].answer));
  for (const [i, c] of review.channels.entries()) {
    const row = report.findings[j++];
    const refs = [cite("/review/channels/" + i, "同渠道筛选与基准", row.detail),
      cite("/brand_position/rows/" + i, "同渠道主品牌基线", row.detail)];
    for (const k of c.selected) {
      const p = review.entries[k].row.position;
      check(p.channel === c.channel);
      refs.push(cite("/review/entries/" + k, "同版周成交 " + p.weekly_evidence_sha256, row.detail));
    }
    check(row.label === c.channel + " · 机会与反例" && equal(row.evidence_refs, [...refs, table, rule]));
    primary.push(row);
    if (c.footprint !== null) {
      const capacity = report.findings[j++];
      const size = data.footprints[c.footprint].observed_capacity;
      const ref = cite("/footprints/" + c.footprint, "渠道并集周成交 " + size.evidence_sha256, capacity.detail);
      check(capacity.label === c.channel + " · 去重容量" && equal(capacity.evidence_refs, [ref]));
      optional.push(capacity);
    }
  }
  check(n === provenance.evidence.length && j === report.findings.length &&
    equal(follow_ups.map(a => a.question), ["如何筛出增长机会？", "能否把候选市场容量直接相加？", "市场在增长，为什么品牌反而落后？"]) &&
    equal(follow_ups.map(a => a.evidence_refs), [[rule, table], [table], [table]]));
  return { subjects: [], primary, optional };
}

export function verify(data, { args }) {
  const q = identity(data, args);
  checkWindows(data.brand_position, q);
  checkTable(data, q);
  findings(data);
  return true;
}

export function present(data) {
  const output = findings(data);
  requireInput(output.primary.length <= 9 && output.optional.length <= 9 &&
    Buffer.byteLength(JSON.stringify(output.primary.map(x => x.detail))) < 14000,
    "请指定一个渠道或基础市场，查看完整的机会、限制与反例。");
  return output;
}
