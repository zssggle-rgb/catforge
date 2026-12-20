import { createHash } from "node:crypto";
import { requireInput } from "../study-kit.mjs";
import { monday, weekMs } from "./MR-05-verify.mjs";

function check(ok) {
  if (!ok) throw Error("品牌、周窗、市场分母、完整位置或引证不一致。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}

const hash = value => createHash("sha256").update(canonical(value)).digest("hex");
const equal = (a, b) => canonical(a) === canonical(b);
const digest = s => /^[a-f0-9]{64}$/u.test(s);
const count = n => Number.isSafeInteger(n) && n >= 0;
const sameSet = (a, b) => equal([...a].sort(), [...b].sort());
const distinct = a => new Set(a).size === a.length;

function windows(data, q) {
  const labels = new Map(data.weekly_edition.weeks.map(w => [monday(w), w]));
  check(!labels.has(NaN) && labels.size && labels.size === data.weekly_edition.weeks.length &&
    count(q.weeks) && q.weeks >= 1 && q.weeks <= 13);
  const end = q.week ? monday(q.week) : Math.max(...labels.keys());
  const prior = q.compare_week ? monday(q.compare_week) : end - q.weeks * weekMs;
  const range = last => Array.from({ length: q.weeks }, (_, i) => labels.get(last - (q.weeks - 1 - i) * weekMs));
  const before = range(prior);
  check(prior <= end - q.weeks * weekMs && range(end).every(Boolean) && equal(range(end), data.windows.current) &&
    (before.every(Boolean) ? equal(before, data.windows.previous) : !q.compare_week && !data.windows.previous.length));
}

function identity(data, q) {
  const { analysis_id, schema_version, report, follow_ups, gaps, provenance, reply, generation, ...payload } = data;
  const opts = ["brand_landscape", "brand_comparison", "brand_breakdown", "brand_band", "brand_field", "brand", "market", "view",
    "category_code", "channel", "week", "weeks", "compare_week", "version", "offset", "limit"];
  check(Object.keys(q).every(k => opts.includes(k)) && schema_version === "1.2" && !reply && generation === "rules" &&
    data.question_id === "MR-01" && data.method_version === "1.0" && data.landscape.method_version === "1.0" &&
    q.brand_landscape === true && q.view === "size" && q.brand && data.brand_name === q.brand &&
    data.summary.includes(q.brand) && q.category_code === data.scope.category_code &&
    (!q.version || q.version === data.version) && data.scope.snapshot === provenance.snapshot_id &&
    data.weekly_edition.version === provenance.weekly_version);
  const { version, ...rest } = q;
  const query = { week: null, compare_week: null, market: null, fields: [], operation: "intersection", coverage: "all",
    offset: 0, limit: 5, channel: null, dimension: "market", displayed_summary: null,
    brand_comparison: false, brand_breakdown: "market", brand_field: null, brand_band: null, ...rest };
  check(hash(["suggestions-v1", "BrandPage", payload, query, report, follow_ups, provenance.evidence]) === analysis_id);
  return query;
}

function checkRank(row, metric, total, name) {
  const value = row.brand?.[metric] ?? null;
  const share = row.brand?.[metric + "_share_pct"] ?? null;
  const pool = row["brands_with_" + metric], rank = row[metric + "_rank"];
  check(count(pool) && (!row.brand || row.brand.key === name));
  check(value === null ? rank === null : count(rank) && rank > 0 && rank <= pool &&
    total !== null && Number(total) >= Number(value) && Number(value) >= 0);
  if (value === null || Number(total) === 0) check(share === null);
  else check(share !== null && Math.abs(Number(share) - 100 * Number(value) / Number(total)) < 1e-9);
}

function checkLine(line, base, data, q) {
  const { row, change } = line;
  const d = row.denominator;
  check(digest(row.weekly_evidence_sha256) && digest(line.members_sha256) &&
    (!row.brand || digest(line.brand_evidence_sha256)) && (!line.unidentified || line.unidentified.key === null) &&
    count(d.observed_cells) && (row.band ? row.market && !row.field && d.expected_cells === null &&
      row.market_growth === null && data.band_basis && data.weekly_edition.weeks.includes(data.price_period) :
      count(d.expected_cells) && d.expected_cells >= d.observed_cells && row.market_growth) &&
    (!row.field || row.market && row.field_name) && Boolean(change) === Boolean(q.brand_comparison && data.windows.previous.length));
  for (const metric of ["units", "revenue"]) {
    const cells = d[metric + "_cells"], own = line["brand_" + metric + "_cells"];
    check(count(cells) && count(own) && own <= cells && cells <= d.observed_cells &&
      (d[metric] !== null) === (cells > 0) && (row.brand?.[metric] != null) === (own > 0));
    checkRank(row, metric, d[metric], q.brand);
    if (change) {
      check(count(change.matched_skus) && digest(change.evidence_sha256));
      for (const period of [change.previous, change.current]) checkRank(period, metric, period["market_" + metric], q.brand);
      const before = change.previous.brand?.[metric + "_share_pct"];
      const now = change.current.brand?.[metric + "_share_pct"];
      const delta = change[metric + "_pp"];
      if (before == null || now == null || change.current["brands_with_" + metric] < 2) check(delta === null);
      else check(delta !== null && Math.abs(Number(now) - Number(before) - Number(delta)) < 1e-9);
    }
  }
  const baseline = row.market ? base.brand?.revenue_share_pct ?? null : null;
  const current = row.brand?.revenue_share_pct ?? null;
  const gap = row.revenue_share_gap_pp;
  check(row.baseline_revenue_share_pct === baseline);
  if (baseline === null || current === null) check(gap === null && row.relative_position === "unknown");
  else check(gap !== null && Math.abs(Number(current) - Number(baseline) - Number(gap)) < 1e-9 &&
    row.relative_position === (Number(gap) > 0 ? "above_channel_baseline" :
      Number(gap) < 0 ? "below_channel_baseline" : "at_channel_baseline"));
  if (!row.market || row.field || row.band || !Number(base.brand?.revenue) || row.brand?.revenue == null)
    check(line.contribution_pct === null);
  else check(line.contribution_pct !== null &&
    Math.abs(Number(line.contribution_pct) - Number(row.brand.revenue) * 100 / Number(base.brand.revenue)) < 1e-9);
}

// Identity of ties is determined from the exact money values, not formatted decimals or binary floats.
function cents4(value) {
  if (value === null) return 0n;
  const parts = /^(\d+)(?:\.(\d{1,4}))?$/u.exec(value);
  check(parts);
  return BigInt(parts[1] + (parts[2] ?? "").padEnd(4, "0"));
}

function checkTable(data, q) {
  const { market, field, band, compare, channels, lines, rows_sha256 } = data.landscape;
  check(data.landscape.breakdown === q.brand_breakdown && market === q.market && field === q.brand_field && band === q.brand_band && compare === q.brand_comparison &&
    distinct(channels.map(c => c.channel)) && (!q.channel || channels.length === 1 && channels[0].channel === q.channel));
  const all = lines.map(line => line.row);
  check(distinct(all.map(r => canonical([r.channel, r.market, r.field, r.band]))) &&
    all.every(r => channels.some(c => c.channel === r.channel) && (!market || !r.market || r.market === market)));
  const rows = market ? all.filter(r => r.market === market) : all;
  const stop = q.offset + q.limit;
  check(count(q.offset) && count(q.limit) && q.limit > 0 && q.limit <= 30 && (!q.offset || q.version && q.offset < rows.length) &&
    hash(rows) === rows_sha256 && rows.length === data.row_count && equal(rows.slice(q.offset, stop), data.rows) &&
    data.next_offset === (stop < rows.length ? stop : null));
  const gaps = [];
  for (const c of channels) {
    const ids = all.flatMap((r, i) => r.channel === c.channel ? [i] : []);
    check(equal(ids.filter(i => !all[i].market), [c.baseline]));
    const base = all[c.baseline];
    for (const i of ids) checkLine(lines[i], base, data, q);
    const markets = ids.filter(i => all[i].market && !all[i].field && !all[i].band);
    const high = i => Number(all[i].revenue_share_gap_pp);
    const amount = i => cents4(all[i].brand?.revenue ?? null);
    const best = markets.reduce((max, i) => amount(i) > max ? amount(i) : max, 0n);
    check(sameSet(c.primary_markets, markets.filter(i => best && amount(i) === best)) &&
      sameSet(c.stronger, markets.filter(i => high(i) > 0)) && sameSet(c.weaker, markets.filter(i => high(i) < 0)) &&
      sameSet(c.reversals, markets.filter(i => all.some(r => r.market === all[i].market && !r.field && !r.band &&
        Number(r.revenue_share_gap_pp) * high(i) < 0))) && c.gaps.every(g => digest(g.evidence_sha256) && g.members > 0));
    const detail = q.brand_breakdown === "field" ? "field" : q.brand_breakdown === "price_band" ? "band" : null;
    const requested = ids.filter(i => detail ? all[i][detail] : field && [all[i].field, all[i].field_name].includes(field) ||
      band && all[i].band === band);
    check(sameSet(c.selected, requested) && (detail || c.selected.length <= 1) &&
      sameSet(c.uncovered_bands, markets.map(i => all[i].market).filter(m => !ids.some(i => all[i].market === m && all[i].band))));
    if (field || band && !c.uncovered_bands.includes(market)) check(c.selected.length === 1);
    if (detail === "field" && !requested.length) gaps.push(c.channel + "未见可核实的直接战场。");
    if (!markets.length) gaps.push(c.channel + "没有已归属的基础市场，不能判断主力市场。");
  }
  check(equal(data.gaps, channels.length ? gaps : ["周表没有可核实的渠道。"]));
}

const questions = [
  ["如何判断优势市场或薄弱市场？", "比较同渠道同期市场与品类的品牌销额份额，再看品牌成交、排名和覆盖。份额较高不一定贡献最大。"],
  ["份额的分母是什么？", "同周同渠道所选范围内全部授权机型的对应指标观察合计。品牌未知的成交也计入。"],
  ["为什么不把战场贡献相加？", "同款可能进入多个战场。品牌内部贡献只核对互斥基础市场、未归属与归属冲突。"],
];

function findings(data) {
  const { landscape: t, report, provenance, follow_ups } = data;
  let n = 0, j = 0;
  const primary = [], optional = [];
  function cite(path, source, text) {
    const e = provenance.evidence[n++];
    check(e.evidence_id === "E" + n && e.field_path === path && e.source === source && e.excerpt === text);
    return e.evidence_id;
  }
  const table = cite("/landscape", "全量品牌位置 " + t.rows_sha256, data.summary.split("。")[0] + "。");
  for (const [i, c] of t.channels.entries()) {
    const { channel } = c;
    const anchor = cite("/landscape/channels/" + i, "同渠道品牌归属和分档范围", report.findings[j].detail);
    function take(label, indices, target = primary) {
      const item = report.findings[j++];
      check(indices.length && item.label === channel + " · " + label);
      const refs = indices.map(k => {
        const row = t.lines[k].row;
        check(row.channel === channel);
        return cite("/landscape/lines/" + k, "同范围周成交 " + row.weekly_evidence_sha256, item.detail);
      });
      check(equal(item.evidence_refs, [...refs, anchor, table]));
      target.push(item);
    }
    take("品类基线", [c.baseline]);
    const local = t.lines.flatMap(({ row }, k) => row.channel === channel && row.market ? [k] : []);
    const bases = local.filter(k => !t.lines[k].row.field && !t.lines[k].row.band);
    const selected = new Set([...c.selected, ...c.primary_markets, ...c.stronger.slice(0, 1), ...c.weaker.slice(0, 1), ...c.reversals]);
    if ((!selected.size || t.market) && bases.length) selected.add(bases[0]);
    if (selected.size) take(t.market || c.selected.length ? "点名与相对位置" : "主力与强弱", [...selected]);
    for (const [attr, label] of [["field", "战场核查"], ["band", "价带核查"]]) {
      const extra = local.filter(k => t.lines[k].row[attr] && !selected.has(k) && t.lines[k].row.brand?.revenue != null);
      if (!extra.length) continue;
      const index = Number(provenance.evidence[n].field_path.split("/").at(-1));
      check(extra.includes(index));
      take(label, [index], optional);
    }
  }
  check(j === report.findings.length && n === provenance.evidence.length &&
    (j ? equal(follow_ups.map(a => [a.question, a.answer]), questions) &&
      follow_ups.every(a => equal(a.evidence_refs, [table])) : !follow_ups.length));
  return { subjects: [], primary, optional };
}

export function verify(data, { args }) {
  const q = identity(data, args);
  windows(data, q);
  checkTable(data, q);
  findings(data);
  return true;
}

export function present(data) {
  const result = findings(data);
  requireInput(result.primary.length <= 10 && result.optional.length <= 9 &&
    Buffer.byteLength(JSON.stringify(result.primary.map(x => x.detail))) < 14000,
    "请指定一个成交渠道或基础市场查看完整的品牌位置与反例。");
  return result;
}
