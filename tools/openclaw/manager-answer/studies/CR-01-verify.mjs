import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { weekStart } from "./PR-03-verify.mjs";

const hash = s => createHash("sha256").update(s).digest("hex");
const escape = s => s.replaceAll("~", "~0").replaceAll("/", "~1");
const text = s => typeof s === "string" && !!s.trim();
const unique = a => new Set(a).size === a.length;
const weekMs = 604800000;
const limits = ["战场可重叠，关联销额不能相加或解释成购买原因。渠道分列，未分档的观察销额仍在品牌分母内。",
  "客群和价值来自厂家与选购资料，不能推定实际购买者、实测效果或长期策略。"];
function check(ok) {
  if (!ok) throw Error("竞争品牌画像的范围、周成交、方案或证据不一致。");
}

function identity(d, a) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...page } = d;
  const current = d.layout_version === "1.1";
  const literals = d.number_literals ?? {}, used = new Set();
  if (!current) {
    check(!page.layout_version && !page.layout_comparison && !Object.keys(literals).length);
    delete page.layout_version;
    delete page.layout_comparison;
    delete page.number_literals;
  }
  function canonical(x, path = "") {
    if (typeof x === "number" && path.startsWith("/2/") && Object.hasOwn(literals, path.slice(2))) {
      const literal = literals[path.slice(2)];
      check(text(literal) && JSON.parse(literal) === x);
      used.add(path);
      return literal;
    }
    if (!x || typeof x !== "object") return JSON.stringify(x);
    if (Array.isArray(x)) return "[" + x.map((v, i) => canonical(v, path + "/" + i)).join(",") + "]";
    return "{" + Object.keys(x).sort().map(k => JSON.stringify(k) + ":" +
      canonical(x[k], path + "/" + escape(k))).join(",") + "}";
  }
  const q = { category_code: a.category_code, market: a.market ?? null, fields: [], operation: "intersection",
    coverage: "all", week: a.week ?? null, weeks: a.weeks ?? 1, compare_week: a.compare_week ?? null,
    channel: a.channel ?? null, dimension: "market", offset: 0, limit: a.limit ?? 5, view: a.view,
    brand: a.brand, displayed_summary: a.displayed_summary ?? null };
  const body = ["suggestions-v1", current ? "ProfileAnalysis" : "CompetitorProfile", page, q, report,
    follow_ups, provenance.evidence];
  check(schema_version === "1.2" && !reply && ["rules", "fallback"].includes(generation) &&
    hash(canonical(body)) === analysis_id && used.size === Object.keys(literals).length);
  const weeks = d.weekly_edition.weeks.map(weekStart);
  const end = q.week ? weekStart(q.week) : Math.max(...weeks);
  const period = Array.from({length: q.weeks}, (_, i) => end - (q.weeks - 1 - i) * weekMs);
  check(weeks.every(Number.isFinite) && unique(weeks) && q.weeks >= 1 && q.weeks <= 13 &&
    period.every(t => weeks.includes(t)) && same(period, d.windows.current.map(weekStart)));
}

const exact = v => {
  if (v === null) return null;
  const m = /^(\d+)(?:\.(\d{1,4}))?$/u.exec(v);
  check(m);
  return BigInt(m[1] + (m[2] ?? "").padEnd(4, "0"));
};
const sum = (rows, key = "amount") => {
  const values = rows.filter(r => r[key] !== null);
  return values.length ? values.reduce((s, r) => s + exact(r[key]), 0n) : null;
};
function leaders(rows) {
  const sales = new Map();
  for (const r of rows) if (r.amount !== null) sales.set(r.sku, (sales.get(r.sku) ?? 0n) + exact(r.amount));
  const high = [...sales.values()].reduce((a, b) => a > b ? a : b, 0n);
  return [...sales.keys()].filter(s => high && sales.get(s) === high).sort();
}
const ratio = (v, n, total) => n == null || !total ? v === null :
  text(v) && Math.abs(Number(v) - Number(n) * 100 / Number(total)) < 1e-9;
const skus = rows => [...new Set(rows.map(r => r.sku))].sort();
const positives = rows => skus(rows.filter(r => exact(r.amount) > 0n));
function standing(groups, rows, total, result, removed) {
  const amounts = groups.map(g => sum(g.cells.map(i => rows[i]).filter(r => r.sku !== removed)));
  const levels = [...new Set(amounts.filter(v => v > 0n))].sort((a, b) => a > b ? -1 : 1);
  const indices = v => amounts.flatMap((n, i) => n === v ? [i] : []);
  const [first, second] = levels;
  const gap = indices(first).length > 1 ? 0n : second ? first - second : null;
  check(same(result.first, indices(first)) && same(result.second, indices(second)) &&
    ratio(result.first_pct, first, total) && ratio(result.second_pct, second, total) && ratio(result.lead_pp, gap, total));
}

function checkGroup(group, rows, total, members, cells) {
  const values = cells.map(i => rows[i]);
  check(same(cells, group.cells) && same(members, group.skus) && same(group.positive_skus, positives(values)) &&
    same(group.leaders, leaders(values)) && sum(values) === exact(group.revenue) &&
    sum(values, "quantity") === exact(group.units) && ratio(group.share_pct, sum(values), total));
}

function checkChannel(c, d, layout, products) {
  const { rows, bands, fields } = c, a = d.layout_comparison;
  const current = layout.totals.current, amount = sum(rows);
  const ids = [...products.keys()].sort(), weeks = d.windows.current;
  const pending = [], byBand = new Map(), byField = new Map();
  const key = (market, code) => JSON.stringify([market, code]);
  const overlap = [], complete = [];
  for (const sku of ids) {
    const m = products.get(sku).market;
    if (m.fields.length > 1) overlap.push(sku);
    if (rows.filter(r => r.sku === sku && r.quantity !== null && r.amount !== null).length === weeks.length)
      complete.push(sku);
    for (const f of m.fields) {
      const k = key(m.market, f.code);
      if (!byField.has(k)) byField.set(k, { name: f.name, skus: [], cells: [] });
      check(byField.get(k).name === f.name);
      byField.get(k).skus.push(sku);
    }
  }
  check(c.channel === layout.totals.channel && unique(rows.map(r => key(r.sku, r.week))) &&
    current.expected_cells === products.size * weeks.length && current.observed_cells === rows.length &&
    current.observed_skus === skus(rows).length && sum(rows, "quantity") === exact(current.units) &&
    current.units_cells === rows.filter(r => r.quantity !== null).length && amount === exact(current.revenue) &&
    current.revenue_cells === rows.filter(r => r.amount !== null).length &&
    same(c.reported_skus, skus(rows.filter(r => r.amount !== null))) && same(c.complete_skus, complete) &&
    same(c.positive_skus, positives(rows)) && same(c.leaders, leaders(rows)) && same(c.overlapping_skus, overlap));
  for (const [i, r] of rows.entries()) {
    check(products.has(r.sku) && weeks.includes(r.week) && r.channel === c.channel && text(r.evidence_id) && text(r.source));
    const m = products.get(r.sku).market;
    for (const f of m.fields) byField.get(key(m.market, f.code)).cells.push(i);
    const rule = m.market && Object.hasOwn(a.rules, m.market) && a.rules[m.market];
    if (!rule || !a.price_channels.includes(c.channel) || !exact(r.amount) || !exact(r.quantity)) {
      pending.push(i);
      continue;
    }
    const band = rule.labels[rule.cuts.filter(n => exact(r.amount) >= BigInt(n) * exact(r.quantity)).length];
    const k = key(m.market, band);
    if (!byBand.has(k)) byBand.set(k, []);
    byBand.get(k).push(i);
  }
  const unpriced = new Set(skus(pending.map(i => rows[i])));
  for (const sku of ids) if (!rows.some(r => r.sku === sku)) unpriced.add(sku);
  check(same(c.unpriced_cells, pending) && same(c.unpriced_skus, [...unpriced].sort()) &&
    exact(c.unpriced_revenue) === sum(pending.map(i => rows[i])) && byBand.size === bands.length &&
    byField.size === fields.length);
  for (const b of bands) {
    const k = key(b.market, b.code), cells = byBand.get(k);
    check(cells && b.name === b.code && byBand.delete(k));
    checkGroup(b, rows, amount, skus(cells.map(i => rows[i])), cells);
  }
  for (const f of fields) {
    const k = key(f.market, f.code), g = byField.get(k);
    check(g && f.name === g.name && byField.delete(k));
    checkGroup(f, rows, amount, g.skus, g.cells);
  }
  standing(bands, rows, amount, c.band_ranking);
  standing(fields, rows, amount, c.field_ranking);
  const needed = new Set([...c.leaders, ...c.band_ranking.first.flatMap(i => bands[i].leaders)]);
  check(same(c.removals.map(t => t.sku), [...needed].sort()));
  for (const t of c.removals) {
    const total = sum(rows.filter(r => r.sku !== t.sku));
    check(exact(t.remaining_revenue) === total && t.brand_leader === c.leaders.includes(t.sku) &&
      same(t.leading_bands, c.band_ranking.first.filter(i => bands[i].leaders.includes(t.sku))));
    standing(bands, rows, total, t.bands, t.sku);
    standing(fields, rows, total, t.fields, t.sku);
  }
}

function checkSources(d, products) {
  const ids = [...products.keys()].sort(), values = new Set(), targets = new Set(), series = new Set();
  const codes = new Set(d.value_groups.map(g => g.code));
  check(d.value_groups.length === codes.size);
  for (const g of d.value_groups) {
    const members = ids.filter(s => Object.hasOwn(products.get(s).values, g.code));
    check(members.length && same(members, g.skus));
  }
  for (const m of products.values()) {
    check(m.market.brand === d.brand && (!d.market || m.market.market === d.market) &&
      text(m.market.model) && ["own", "competitor"].includes(m.role) && unique(m.market.fields.map(f => f.code)));
    for (const [code, proofs] of Object.entries(m.values)) {
      check(codes.has(code) && proofs.length);
      values.add(m.market.sku);
      for (const p of proofs) {
        check(p.confidence === "manufacturer_statement" && text(p.source.evidence_id) &&
          [p.source.label, p.source.tag, p.source.value].some(v => text(v) && text(p.quote) && v.includes(p.quote)));
      }
    }
  }
  for (const a of d.audience_groups) {
    check(same(a.skus, skus(a.evidence)) && a.skus.every(s => products.has(s)));
    for (const s of a.skus) targets.add(s);
  }
  check(same([...d.no_common_audience_skus].sort(), ids.filter(s => !targets.has(s))));
  for (const group of d.series_groups) {
    for (const [s, evidence] of Object.entries(group.member_evidence)) {
      check(products.has(s) && !series.has(s) && evidence.length && evidence.every(e =>
        e.kind === "parameter" && ["product_series", "three_series_brand"].includes(e.label) &&
        text(e.evidence_id) && String(e.value).trim() === group.series));
      series.add(s);
    }
  }
  check(same(d.series_unknown_skus, ids.filter(s => !series.has(s))) &&
    d.series_status === (!series.size ? "unavailable" : series.size === ids.length ? "available" : "partial"));
  const a = d.layout_comparison;
  if (!a) return;
  check(same(a.both_skus, ids.filter(s => values.has(s) && targets.has(s))) &&
    same(a.value_only, ids.filter(s => values.has(s) && !targets.has(s))) &&
    same(a.audience_only, ids.filter(s => !values.has(s) && targets.has(s))));
  for (const item of a.shared) {
    const group = d.audience_groups.find(g => g.code === item.audience);
    check(group && item.skus.length && item.skus[0] === item.example && unique(item.skus));
    for (const s of item.skus) {
      const m = products.get(s);
      const f = m.market.fields.find(x => x.code === item.field);
      const nodes = new Set(group.evidence.filter(e => e.sku === s && e.evidence_ids.length).map(e => e.question_node));
      const related = node => nodes.has(node) && f.questions.some(q => q.node === node);
      check(f && item.market === m.market.market &&
        m.values[item.value].some(p => p.solutions.some(sol => sol.question_nodes.some(related))));
      if (s === item.example) {
        const point = m.values[item.value][item.proof_index].solutions[item.solution_index];
        check(related(item.question_node) && point.question_nodes.includes(item.question_node));
      }
    }
  }
}

function checkReferences(d) {
  const refs = new Map(d.provenance.evidence.map(e => [e.evidence_id, e]));
  const paths = item => item.evidence_refs.map(id => refs.get(id).field_path);
  let i = 0;
  function take(label, path) {
    const row = d.report.findings[i++];
    check(row.label === label && same(paths(row), Array.isArray(path) ? path : [path]) &&
      refs.get(row.evidence_refs[0]).excerpt === row.detail);
    return refs.get(row.evidence_refs[0]);
  }
  const root = "/layout_comparison", locations = [];
  for (const [index, c] of d.layout_comparison.channels.entries()) {
    const path = root + "/channels/" + index;
    take(c.channel + "布局与删款", path);
    locations.push(path);
  }
  const best = d.layout_comparison.shared[0];
  if (best) {
    const j = d.members.findIndex(m => m.market.sku === best.example);
    const k = d.audience_groups.findIndex(g => g.code === best.audience);
    const proof = d.members[j].values[best.value][best.proof_index];
    const ids = d.report.findings[i].evidence_refs;
    take("客群、价值与系列", [root, "/series_groups",
      "/members/" + j + "/values/" + escape(best.value) + "/" + best.proof_index, "/audience_groups/" + k + "/evidence"]);
    check(refs.get(ids[2]).excerpt === proof.quote && refs.get(ids[2]).source === "同款方案原栏 " + proof.source.evidence_id &&
      refs.get(ids[3]).excerpt === best.question_node);
  } else take("客群、价值与系列", root);
  for (const v of d.value_groups.slice(0, 2)) {
    const j = d.members.findIndex(m => m.market.sku === v.skus[0]);
    const e = take("价值举例 · " + v.name, "/members/" + j + "/values/" + escape(v.code) + "/0");
    check(e.source === "本款厂家原栏 " + d.members[j].values[v.code][0].source.evidence_id);
  }
  check(i === d.report.findings.length && d.follow_ups.length === 3);
  for (const [j, title] of ["哪款支撑主要成交？", "删掉主力款后还领先吗？", "哪些系列已确认？"].entries()) {
    check(d.follow_ups[j].question === title &&
      same(paths(d.follow_ups[j]), j < 2 ? locations : [root, "/series_groups"]));
  }
}

export function verify(d, { args: a }) {
  check(d.question_id === "CR-01" && d.method_version === "1.0" && a.view === "competitor_profile" &&
    text(a.brand) && d.brand === a.brand && (a.market ?? null) === d.market &&
    a.category_code === d.scope.category_code && (!a.version || d.version === a.version) &&
    d.scope.snapshot === d.provenance.snapshot_id && d.weekly_edition.version === d.provenance.weekly_version &&
    !a.offset && !a.fields?.length && !a.compare_week && (!a.dimension || a.dimension === "market") &&
    (!a.coverage || a.coverage === "all") && !a.compare_channel && !a.period_comparison);
  identity(d, a);
  const products = new Map(d.members.map(m => [m.market.sku, m]));
  const channels = d.layouts.map(l => l.totals.channel);
  check(products.size && products.size === d.members.length && channels.length && unique(channels) &&
    (!a.channel || same(channels, [a.channel])) && (d.market || d.members.some(m => m.role === "competitor")));
  checkSources(d, products);
  if (!d.layout_version) {
    const gaps = d.series_unknown_skus.length ?
      [d.series_unknown_skus.length + " 款缺可唯一确认的登记系列。保留原机型和市场价格依据。"] : [];
    check(same(d.gaps, gaps));
    return true;
  }
  const c = d.layout_comparison;
  check(same(d.gaps, limits) && same(channels, c.channels.map(ch => ch.channel)));
  for (const { cuts, labels } of Object.values(c.rules)) {
    check(cuts.length && labels.length === cuts.length + 1 && unique(labels) &&
      cuts.every((n, i) => Number.isSafeInteger(n) && n > (cuts[i - 1] ?? 0)));
  }
  for (const [i, ch] of c.channels.entries()) checkChannel(ch, d, d.layouts[i], products);
  checkReferences(d);
  return true;
}
