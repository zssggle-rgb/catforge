import { createHash } from "node:crypto";
import { requireInput } from "../study-kit.mjs";

function check(ok) {
  if (!ok) throw Error("单款市场位置的主体、周窗、分母或引用不符。");
}

export const weekMs = 7 * 86400000;
export function monday(label) {
  const parts = /^(?:20)?(\d\d)W(\d\d)$/u.exec(label);
  if (!parts) return NaN;
  const year = 2000 + Number(parts[1]);
  const jan4 = new Date(Date.UTC(year, 0, 4));
  const start = jan4.getTime() - ((jan4.getUTCDay() + 6) % 7) * 86400000 + (Number(parts[2]) - 1) * weekMs;
  return new Date(start + 3 * 86400000).getUTCFullYear() === year ? start : NaN;
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const hash = value => createHash("sha256").update(canonical(value)).digest("hex");
const equal = (a, b) => canonical(a) === canonical(b);
const count = n => Number.isSafeInteger(n) && n >= 0;
const digest = s => /^[a-f0-9]{64}$/u.test(s);
const metrics = ["units", "revenue"];
const contrary = (x, y) => Number(x) * Number(y) < 0;

function identity(data, q) {
  const fields = ["question_id", "scope", "version", "method_version", "summary", "edition", "weekly_edition",
    "windows", "product", "role", "in_pool", "retail", "places"];
  const payload = Object.fromEntries(fields.map(key => [key, data[key]]));
  const query = { category_code: q.category_code, view: q.view, sku: data.product.sku,
    position_comparison: q.position_comparison, position_metric: q.position_metric,
    position_field: q.position_field ?? null, market: null, fields: [], operation: "intersection", coverage: "all",
    band: null, channel: q.channel ?? null, offset: 0, limit: 5, displayed_summary: null,
    week: q.week ?? null, weeks: q.weeks, compare_week: q.compare_week ?? null };
  check(hash(["suggestions-v1", "PositionData", payload, query, data.report, data.follow_ups,
    data.provenance.evidence]) === data.analysis_id);
}

function windows(data, q) {
  const labels = new Map(data.weekly_edition.weeks.map(w => [monday(w), w]));
  check(!labels.has(NaN) && labels.size && labels.size === data.weekly_edition.weeks.length);
  const end = q.week ? monday(q.week) : Math.max(...labels.keys());
  const prior = q.compare_week ? monday(q.compare_week) : end - q.weeks * weekMs;
  const range = last => Array.from({ length: q.weeks }, (_, i) => labels.get(last - (q.weeks - 1 - i) * weekMs));
  const before = range(prior);
  check(prior <= end - q.weeks * weekMs && range(end).every(Boolean) && equal(range(end), data.windows.current) &&
    (before.every(Boolean) ? equal(before, data.windows.previous) : !q.compare_week && !data.windows.previous.length));
}

function period(row, labels) {
  if (!labels.length) return check(row === null);
  check(row.expected_weeks === labels.length && monday(row.first_week) === monday(labels[0]) &&
    monday(row.last_week) === monday(labels.at(-1)) && labels.length >= row.evidence_ids.length &&
    row.evidence_ids.every(Boolean) && new Set(row.evidence_ids).size === row.evidence_ids.length);
  for (const metric of metrics) {
    const n = metric === "units" ? row.reported_volume_weeks : row.reported_revenue_weeks;
    check(count(n) && n <= row.evidence_ids.length && (n === labels.length) === (row[metric] !== null));
  }
  check((row.average_cny !== null) === (Number(row.units) > 0 && row.revenue !== null));
}

function placeRow(place, channel, field, product) {
  const { comparison: c, size, coverage } = place;
  const n = size.growth.matched_skus;
  const complete = channel.previous && metrics.every(m => channel.retail[m] !== null && channel.previous[m] !== null);
  const status = !channel.previous ? "no_previous" : !complete ? "incomplete" : n === 1 ? "no_peers" : "comparable";
  check(place.field === (field?.code ?? null) && place.label === (field?.name ?? product.market) &&
    place.market === product.market && size.channel === channel.channel && digest(size.evidence_sha256) &&
    c.method_version === "1.0" && c.status === status && count(n) && n <= coverage.members &&
    coverage.members > 0 && (!complete || n > 0) && (channel.previous || n === 0) &&
    c.opposite_metrics === contrary(c.units.fixed_pp, c.revenue.fixed_pp));
  for (const metric of metrics) {
    const m = c[metric];
    check(m.current.observed_rank === place[metric + "_rank"] && m.current.ranked_skus === place["ranked_" + metric + "_skus"] &&
      m.current.observed_share_pct === place[metric + "_share_pct"] && Boolean(m.previous) === Boolean(channel.previous));
    for (const key of ["current", "previous"]) {
      const point = m[key], total = size[key], retail = key === "current" ? channel.retail : channel.previous;
      check(total.expected_cells === coverage.members * (retail?.expected_weeks ?? 0));
      if (!retail) continue;
      const present = retail[metric] !== null;
      const fixed = size.growth[key + "_" + metric];
      check(point.fixed_sha256 === c.units.current.fixed_sha256 && digest(point.fixed_sha256) &&
        digest(point.ranked_sha256) && digest(point.evidence_sha256) && count(point.ranked_skus) &&
        point.ranked_skus >= n && point.ranked_skus <= coverage.members &&
        point.ranked_skus * retail.expected_weeks <= total[metric + "_cells"] &&
        (present ? count(point.observed_rank) && point.observed_rank > 0 && point.observed_rank <= point.ranked_skus :
          point.observed_rank === null) &&
        (point.observed_share_pct !== null) === (present && Number(total[metric]) > 0) &&
        (point.fixed_share_pct !== null) === Boolean(complete && Number(fixed) > 0) &&
        (status === "comparable" ? count(point.fixed_rank) && point.fixed_rank > 0 && point.fixed_rank <= n :
          point.fixed_rank === null));
    }
    if (m.previous) {
      check(count(m.entered) && count(m.exited) && m.previous.ranked_skus - m.exited === m.current.ranked_skus - m.entered &&
        m.previous.ranked_skus - m.exited >= n &&
        (m.current.ranked_sha256 === m.previous.ranked_sha256) === !(m.entered || m.exited));
    } else check(m.entered === null && m.exited === null);
    const comparable = status === "comparable" && m.previous.fixed_share_pct !== null && m.current.fixed_share_pct !== null;
    check((m.fixed_pp !== null) === comparable &&
      m.rank_gain === (comparable ? m.previous.fixed_rank - m.current.fixed_rank : null));
    const conflicts = [["sales_share", m.product_change], ["rank_share", m.rank_gain], ["coverage_share", m.observed_pp]];
    check(equal(m.conflicts, conflicts.filter(([, x]) => contrary(x, m.fixed_pp)).map(([name]) => name)));
  }
}

const questions = [
  ["为什么部分排名留空？", "观察排名须本款该指标每周报齐。同款排名另需两期量额完整且有其他可比款。", ["E2"]],
  ["为什么同一机型有多个份额？", "基础市场与直接战场分别取同渠道成员和成交，重叠战场的份额不能相加。", ["E1"]],
  ["为什么名次改善而份额可能下降？", "名次按成交严格高于本款的机型数加一。份额还取决于同组总成交，二者可能反向。", ["E1", "E2"]],
];

function findings(data, q) {
  const refs = data.provenance.evidence;
  const primary = [], optional = [];
  let index = 0;
  function take(path, source, detail) {
    const row = refs[index++];
    check(row.evidence_id === "E" + index && row.field_path === path && row.source === source &&
      (detail === undefined || detail === row.excerpt));
    return row.evidence_id;
  }
  const { product: p, retail, places } = data;
  take("/product", "MR-03 同版机型关系");
  take("/windows", "同版周表窗口");
  check(data.follow_ups.length === 3 && data.follow_ups.every((row, i) =>
    equal([row.question, row.answer, row.evidence_refs], questions[i])));
  const seen = new Set(), leads = new Set(), channels = new Map();
  for (const row of data.report.findings) {
    const path = refs[index].field_path;
    const at = Number(path.split("/")[2]);
    const ids = [];
    if (!retail.length) {
      ids.push(take("/product", "MR-03 同版机型关系", row.detail));
    } else if (path.startsWith("/retail/")) {
      const r = retail[at];
      check(row.label === r.channel + " · 本款成交" && !channels.has(r.channel));
      ids.push(take("/retail/" + at, "BA-05 同款周成交 " + hash(r), row.detail));
      channels.set(r.channel, ids[0]);
    } else {
      const place = places[at];
      const channel = place.size.channel;
      const base = places.findIndex(x => x.field === null && x.size.channel === channel);
      const baseSource = "基础市场 " + places[base].size.evidence_sha256;
      const name = place.field ? place.label + "（" + place.field + "）" : place.label;
      check(channels.has(channel));
      if (row.label === channel + " · 其他战场反例") {
        ids.push(take("/places/" + base, baseSource, row.detail), channels.get(channel));
        for (const id of row.evidence_refs.slice(2)) {
          check(id === refs[index].evidence_id);
          const i = Number(refs[index].field_path.split("/")[2]);
          const peer = places[i];
          check(peer.field && peer.size.channel === channel && row.detail.includes(peer.field + " " + refs[index].excerpt));
          ids.push(take("/places/" + i, "战场反例 " + peer.size.evidence_sha256));
        }
      } else {
        const lead = place.field === (q.position_field ?? null);
        const extra = row.label === channel + " · 战场 · " + name;
        check(!seen.has(at) && (lead ? row.label === channel + " · 主问 · " + name :
          row.label === channel + " · 核对 · " + name || (place.field && extra)));
        seen.add(at);
        if (lead) leads.add(channel);
        ids.push(take("/places/" + at, "MR-04 同渠道位置 " + place.size.evidence_sha256, row.detail), channels.get(channel));
        const opposite = metrics.some(m => contrary(place.comparison[m].fixed_pp, places[base].comparison[m].fixed_pp));
        if (opposite) ids.push(take("/places/" + base, baseSource, places[base].label));
        if (extra) optional.push(row);
      }
    }
    check(equal(row.evidence_refs, ids));
    if (optional.at(-1) !== row) primary.push(row);
  }
  check(index === refs.length && channels.size === retail.length && seen.size === places.length &&
    leads.size === (p.market ? retail.length : 0));
  requireInput(primary.length <= 10, "请指定一个渠道分别核对各战场的完整排名和反例。");
  return { subjects: [p.model], primary, optional: optional.slice(0, 9) };
}

export function bind(data, { args: q }) {
  const { product, retail, places } = data;
  const clean = value => value.normalize("NFKC").toUpperCase().replace(/\s/gu, "");
  const alias = clean((product.brand ?? "") + (clean(product.model).match(/^[A-Z]+-(\d+)/u)?.[1] ?? ""));
  const supported = new Set(["category_code", "sku", "lookup", "channel", "weeks", "week", "compare_week",
    "view", "position_comparison", "position_metric", "position_field", "version"]);
  check(Object.keys(q).every(key => supported.has(key)) && q.view === "position" && q.lookup === "model" &&
    q.position_comparison === true && count(q.weeks) && q.weeks >= 1 && q.weeks <= 13 &&
    metrics.includes(q.position_metric) && q.category_code === data.scope.category_code &&
    (!q.version || q.version === data.version) && data.question_id === "MR-05" && data.method_version === "1.0" &&
    data.provenance.weekly_version === data.weekly_edition.version && data.provenance.snapshot_id === data.scope.snapshot &&
    product.sku && product.model && (clean(q.sku) === clean(product.model) ||
      (q.category_code === "REFRIGERATOR" && product.brand && clean(q.sku).replace(/(?:L|升)$/u, "") === alias)) &&
    ["own", "competitor"].includes(data.role) && data.summary.includes(product.model));
  identity(data, q);
  windows(data, q);
  const fields = product.market ? [null, ...product.fields] : [];
  check((product.market || !product.fields.length) && new Set(product.fields.map(x => x.code)).size === product.fields.length &&
    product.fields.every(x => x.node && x.name && x.code) && places.length === fields.length * retail.length &&
    (!q.channel || (retail.length === 1 && retail[0].channel === q.channel)));
  for (const [i, channel] of retail.entries()) {
    period(channel.retail, data.windows.current);
    period(channel.previous, data.windows.previous);
    for (const [j, field] of fields.entries()) placeRow(places[j * retail.length + i], channel, field, product);
  }
  const gaps = [];
  if (!retail.length) gaps.push("周表无授权渠道记录，无法核对成交或市场位置。");
  if (!product.market) gaps.push("基础市场归属待核，只列本款成交。");
  check(equal(gaps, data.gaps));
  return findings(data, q);
}
