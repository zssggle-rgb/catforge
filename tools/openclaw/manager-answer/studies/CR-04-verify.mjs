import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { weekStart } from "./PR-03-verify.mjs";

const high = "own_overrepresented", low = "competitor_overrepresented";
const limits = ["同场同渠道对照。多场、跨档或多项价值可涉及同款，不能把这些成交和款数相加。",
  "资料只支持产品响应，缺同条件实测不能判性能优劣。观察份额不代表购买原因，未见成交也不能证明缺产品。"];
const text = v => typeof v === "string" && !!v.trim();
const unique = a => new Set(a).size === a.length;
const ids = a => [...new Set(a.map(s => s.sku))].sort();
const weekMs = 604800000;
function check(ok) {
  if (!ok) throw Error("战场、价带、角色、门槛或引用与本次研究不一致，请重新核查。");
}

function canonical(x) {
  if (!x || typeof x !== "object") return JSON.stringify(x);
  if (Array.isArray(x)) return "[" + x.map(canonical).join(",") + "]";
  return "{" + Object.keys(x).sort().map(k => JSON.stringify(k) + ":" + canonical(x[k])).join(",") + "}";
}

const hash = x => createHash("sha256").update(canonical(x)).digest("hex");

function identity(data, a) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...page } = data;
  const q = { category_code: a.category_code, view: a.view, value_code: null, displayed_summary: a.displayed_summary ?? null,
    market: a.market ?? null, channel: a.channel ?? null, field: a.field ?? null, week: a.week ?? null,
    weeks: a.weeks ?? 1, compare_week: a.compare_week ?? null, offset: a.offset ?? 0, limit: a.limit ?? 5 };
  check(page.question_id === "CR-04" && page.method_version === "1.0" && q.view === "battlefield_strength" &&
    !a.brand && !a.value_code && !a.value_title && !a.band && !a.need && !a.rank_by && !a.metric &&
    !a.compare_codes?.length && !a.conditions?.length && !a.fields?.length && (!q.field || q.market) &&
    (!a.version || a.version === data.version) && text(data.version) && page.scope.category_code === q.category_code &&
    page.scope.snapshot === provenance.snapshot_id && page.weekly_edition.version === provenance.weekly_version &&
    schema_version === "1.2" && ["rules", "fallback"].includes(generation) && !reply &&
    hash(["suggestions-v1", "StrengthPage", page, q, report, follow_ups, provenance.evidence]) === analysis_id);
  const labels = page.weekly_edition.weeks.map(weekStart);
  const end = q.week ? weekStart(q.week) : Math.max(...labels);
  const period = Array.from({ length: q.weeks }, (_, i) => end - weekMs * (q.weeks - 1 - i));
  check(Number.isInteger(q.weeks) && q.weeks >= 1 && q.weeks <= 13 && labels.every(Number.isFinite) &&
    unique(labels) && period.every(t => labels.includes(t)) && same(period, page.windows.current.map(weekStart)));
  const n = page.total_battlefields;
  check(Number.isInteger(n) && n >= 0 && Number.isInteger(q.limit) && q.limit >= 1 && q.limit <= 15 &&
    Number.isInteger(q.offset) && q.offset >= 0 && (!q.offset || a.version && q.offset < n) &&
    (!q.field || n === 1) && page.battlefields.length === Math.min(n - q.offset, q.limit) &&
    page.next_offset === (q.offset + q.limit < n ? q.offset + q.limit : null));
  for (const f of page.battlefields) {
    check((!q.field || f.code === q.field) && (!q.market || f.market === q.market) &&
      unique(f.member_skus) && f.channels.length && unique(f.channels.map(c => c.channel)) &&
      (!q.channel || same(f.channels.map(c => c.channel), [q.channel])));
  }
  return q;
}

function exact(x) {
  if (x === null) return null;
  const m = /^(\d+)(?:\.(\d{1,4}))?$/u.exec(x);
  check(m);
  return BigInt(m[1] + (m[2] ?? "").padEnd(4, "0"));
}
function sum(rows, key = "amount") {
  const present = rows.filter(r => r[key] !== null);
  return present.length ? present.reduce((s, row) => s + exact(row[key]), 0n) : null;
}
function totals(t, rows, expected) {
  check(t.expected_cells === expected && t.observed_cells === rows.length && t.observed_skus === ids(rows).length &&
    t.units_cells === rows.filter(r => r.quantity !== null).length && t.revenue_cells === rows.filter(r => r.amount !== null).length &&
    exact(t.revenue) === sum(rows) && exact(t.units) === sum(rows, "quantity"));
}
const percentage = (n, d) => n !== null && d ? 100 * Number(n) / Number(d) : null;
const equal = (v, n) => n === null ? v === null : text(v) && Math.abs(Number(v) - n) < 1e-9;
function classify(one, two, gap, denominator, edge, sample = 3) {
  if (!one && !two) return "none_observed";
  if (!one) return "own_not_observed";
  if (!two) return "competitor_not_observed";
  if (Math.min(one, two) < sample || !denominator) return "insufficient";
  const threshold = BigInt(edge) * denominator;
  return gap >= threshold ? high : gap <= -threshold ? low : "balanced";
}

function position(p, rows, own, base, total) {
  const left = rows.filter(r => own.has(r.sku)), right = rows.filter(r => !own.has(r.sku));
  const a = sum(left), amount = sum(rows);
  const pct = percentage(a, amount);
  const before = percentage(base, total);
  const diff = before === null || pct === null ? null : pct - before;
  check(same(p.own_skus, ids(left)) && same(p.competitor_skus, ids(right)) &&
    a === exact(p.own_amount) && sum(right) === exact(p.competitor_amount) &&
    sum(left, "quantity") === exact(p.own_units) && sum(right, "quantity") === exact(p.competitor_units) &&
    equal(p.own_share_pct, pct) && equal(p.gap_pp, diff) &&
    hash(rows.map(r => r.evidence_id).sort()) === p.evidence_sha256);
  const gap = diff === null ? 0n : 100n * (a * total - base * amount);
  const denominator = diff === null ? null : amount * total;
  for (const [k, edge, sample] of [["at_three", 3], ["at_five", 5], ["at_ten", 10], ["four_each", 5, 4]]) {
    check(p[k] === classify(p.own_skus.length, p.competitor_skus.length, gap, denominator, edge, sample));
  }
}

function fieldEvidence(f, roles) {
  const members = [...f.own_skus, ...f.competitor_skus].sort();
  check(text(f.market) && text(f.name) && text(f.code) && unique(members) &&
    same(Object.keys(f.questions).sort(), members));
  for (const s of members) {
    const role = { market: f.market, own: f.own_skus.includes(s) };
    check(text(s) && (!roles.has(s) || same(roles.get(s), role)) &&
      unique(f.questions[s]) && f.questions[s].every(text));
    roles.set(s, role);
  }
  check(same(f.without_value, members.filter(s => !f.citations.some(c => c.sku === s))) &&
    f.pending_review.every(s => f.without_value.includes(s)) && unique(f.values.map(v => v.code)));
  for (const c of f.citations) {
    const v = f.values.find(v => v.code === c.value);
    check(v && members.includes(c.sku) && text(c.quote) && text(c.source_id) && (c.solution ?
      text(c.point) && f.questions[c.sku].includes(c.question) && v.linked_schemes.some(s => s.solution_id === c.solution) :
      !c.question && !c.point));
  }
  const verifyRoles = (v, citations) => {
    const group = ids(citations);
    check(group.length && same(v.own_skus, group.filter(s => roles.get(s).own)) &&
      same(v.competitor_skus, group.filter(s => !roles.get(s).own)));
  };
  for (const v of f.values) {
    const refs = f.citations.filter(c => c.value === v.code);
    verifyRoles(v, refs);
    check(unique(v.linked_schemes.map(s => s.solution_id)) &&
      same(v.no_linked_scheme, ids(refs.filter(c => !c.solution))));
    for (const scheme of v.linked_schemes) {
      const linked = refs.filter(c => c.solution === scheme.solution_id);
      verifyRoles(scheme, linked);
      const rows = linked.map(c => [c.sku, c.source_id, c.point]);
      rows.sort((a, b) => {
        for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1;
        return 0;
      });
      check(hash(rows) === scheme.evidence_sha256);
    }
  }
}

function checkPageChannel(c, b, positions) {
  check(c.channel === b.channel && c.own_battlefield_revenue_share_pct === b.own_share_pct &&
    same(c.no_observed_price_skus, b.no_observed_price_skus) && c.price_cells.length === b.positions.length);
  for (const [i, cell] of c.price_cells.entries()) {
    const p = positions[b.positions[i]];
    check(cell.band === p.band && same(cell.own_skus, p.own_skus) && same(cell.competitor_skus, p.competitor_skus) &&
      cell.own_revenue === p.own_amount && cell.competitor_revenue === p.competitor_amount &&
      cell.own_revenue_share_pct === p.own_share_pct && cell.share_gap_pp === p.gap_pp &&
      cell.position === (p.at_five === "none_observed" ? "insufficient" : p.at_five) &&
      cell.evidence_sha256 === p.evidence_sha256);
  }
}

function baselines(data, r, roles) {
  const used = new Set(), counts = { at_three: {}, at_five: {}, at_ten: {}, four_each: {} };
  const repeated = new Map();
  for (const row of r.observations) {
    const key = JSON.stringify([row.sku, row.channel, row.week]);
    check(roles.has(row.sku) && r.channels.includes(row.channel) && data.windows.current.includes(row.week) &&
      text(row.evidence_id) && text(row.source) && !used.has(key));
    used.add(key);
  }
  let index = 0;
  check(r.baselines.length === r.fields.length * r.channels.length);
  for (const [j, b] of r.baselines.entries()) {
    check(b.field_index === Math.floor(j / r.channels.length) && b.channel === r.channels[j % r.channels.length]);
    const f = r.fields[b.field_index];
    const rows = r.observations.filter(row => row.channel === b.channel && Object.hasOwn(f.questions, row.sku));
    const own = new Set(f.own_skus), left = rows.filter(x => own.has(x.sku));
    totals(b.own, left, f.own_skus.length * data.windows.current.length);
    totals(b.competitors, rows.filter(x => !own.has(x.sku)), f.competitor_skus.length * data.windows.current.length);
    const base = sum(left), total = sum(rows);
    check(equal(b.own_share_pct, percentage(base, total)));
    const rule = Object.hasOwn(r.rules, f.market) && r.price_channels.includes(b.channel) && r.rules[f.market];
    const bands = rule ? rule.labels.map(() => []) : [];
    const pending = [], priced = new Set();
    for (const row of rows) {
      const amount = exact(row.amount), units = exact(row.quantity);
      if (!rule || !amount || !units) pending.push(row);
      else {
        bands[rule.cuts.filter(n => amount >= BigInt(n) * units).length].push(row);
        priced.add(row.sku);
      }
    }
    totals(b.unpriced, pending, pending.length);
    check(b.positions.length === bands.length &&
      same(b.no_observed_price_skus, Object.keys(f.questions).filter(s => !priced.has(s)).sort()));
    for (const [k, cells] of bands.entries()) {
      const i = b.positions[k], p = r.positions[i];
      check(i === index++ && p.band === rule.labels[k] && p.baseline_index === j);
      position(p, cells, own, base, total);
      const neighbours = [i - 1, i + 1].filter(n => b.positions.includes(n) &&
        (p.at_five === high && r.positions[n].at_five === low || p.at_five === low && r.positions[n].at_five === high));
      check(same(p.opposite, neighbours));
      for (const [col, summary] of Object.entries(counts)) summary[p[col]] = (summary[p[col]] ?? 0) + 1;
      if ([high, low].includes(p.at_five)) {
        const key = JSON.stringify([b.channel, p.at_five, p.own_skus]);
        if (!repeated.has(key)) repeated.set(key, { channel: b.channel, position: p.at_five, own_skus: p.own_skus, positions: [] });
        repeated.get(key).positions.push(i);
      }
    }
  }
  check(index === r.positions.length && same(r.counts, counts) && same(r.repeated,
    [...repeated.values()].filter(g => g.positions.length > 1)) &&
    same([...r.priority].sort((a, b) => a - b), r.positions.map((_, i) => i)));
}

function references(d, r) {
  const map = new Map(d.provenance.evidence.map(e => [e.evidence_id, e]));
  const path = row => map.get(row.evidence_refs[0]).field_path;
  const root = "/position_review";
  const findings = d.report.findings;
  check(path(findings[0]) === root && path(findings.at(-2)) === root + "/fields" &&
    path(findings.at(-1)) === root + "/counts");
  const overlap = map.get(findings[0].evidence_refs[1]);
  check(r.positions.length ? overlap?.field_path === root + "/repeated" &&
    findings[0].detail.endsWith(overlap.excerpt) : !overlap);
  for (const row of findings) check(map.get(row.evidence_refs[0]).excerpt === row.detail);
  for (const row of findings.slice(1, -2)) {
    const match = /^\/position_review\/(positions|baselines)\/(\d+)$/u.exec(path(row));
    check(match);
    const entry = r[match[1]][Number(match[2])];
    const b = match[1] === "positions" ? r.baselines[entry.baseline_index] : entry;
    const fieldPath = root + "/fields/" + b.field_index;
    const refs = row.evidence_refs.slice(1).map(id => map.get(id));
    if (match[1] === "positions") check(refs.shift().field_path === root + "/baselines/" + entry.baseline_index);
    check(refs.shift().field_path === fieldPath && row.label.startsWith(b.channel + " · "));
    for (const ref of refs) {
      const i = ref.field_path.split("/").at(-1);
      const c = r.fields[b.field_index].citations[i];
      check(ref.field_path === fieldPath + "/citations/" + i && c.question && c.quote === ref.excerpt &&
        ref.source === "厂家原栏 " + c.source_id && (match[1] === "baselines" ||
          entry.own_skus.includes(c.sku) || entry.competitor_skus.includes(c.sku)));
    }
  }
  check(same(d.follow_ups.map(a => a.question),
    ["哪些位置相对弱？", "能据此判断缺产品吗？", "调整份额和样本门槛会怎样？"]) &&
    path(d.follow_ups[0]) === root && path(d.follow_ups[1]) === root + "/fields" && path(d.follow_ups[2]) === root + "/counts");
}

export function verify(d, { args }) {
  const q = identity(d, args);
  const r = d.position_review;
  if (!r) {
    check(same(d.gaps, ["未定价、未见价值和引用待核各自保留。重叠战场和价值的成交量额不能相加。"]));
    return true;
  }
  check(r.version === "1.1" && same(d.gaps, limits) && q.market === r.market && q.field === r.field &&
    r.channels.length && unique(r.channels) && r.channels.every(text) && unique(r.price_channels) &&
    (!q.channel || same(r.channels, [q.channel])) &&
    r.fields.length === d.total_battlefields && unique(r.fields.map(f => JSON.stringify([f.market, f.code]))) &&
    (!Object.keys(r.rules).length || text(d.price_period)));
  const roles = new Map();
  for (const f of r.fields) {
    check((!q.market || f.market === q.market) && (!q.field || q.field === f.code));
    fieldEvidence(f, roles);
  }
  check(same([...roles.keys()].sort(), Object.keys(r.models).sort()) && Object.values(r.models).every(text) &&
    (q.field ? roles.size <= d.coverage.with_fields : roles.size === d.coverage.with_fields));
  for (const [market, rule] of Object.entries(r.rules)) {
    check(r.fields.some(f => f.market === market) && rule.cuts.length && unique(rule.labels) &&
      rule.labels.length === rule.cuts.length + 1 && rule.cuts.every((n, i) => Number.isSafeInteger(n) &&
        n > (rule.cuts[i - 1] ?? 0)));
  }
  for (const [j, page] of d.battlefields.entries()) {
    const f = r.fields[q.offset + j];
    check(hash(page) === f.page_sha256 && f.market === page.market && f.code === page.code && f.name === page.name &&
      same([...page.member_skus].sort(), Object.keys(f.questions).sort()) &&
      same(page.channels.map(c => c.channel), r.channels) && same(page.no_value_evidence_skus, f.without_value));
    for (const [k, c] of page.channels.entries()) {
      checkPageChannel(c, r.baselines[(q.offset + j) * r.channels.length + k], r.positions);
    }
  }
  baselines(d, r, roles);
  references(d, r);
  return true;
}
