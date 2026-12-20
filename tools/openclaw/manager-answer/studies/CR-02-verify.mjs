import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { weekStart } from "./PR-03-verify.mjs";

const dayMs = 86400000, weekMs = 7 * dayMs;
const unique = a => new Set(a).size === a.length;
const text = x => typeof x === "string" && !!x.trim();
const hash = s => createHash("sha256").update(s).digest("hex");
const digest = rows => hash(JSON.stringify(rows.map(r => r.evidence_id).sort()));
const escape = k => k.replaceAll("~", "~0").replaceAll("/", "~1");
const limits = ["仅凭成交、登记或行情不能确认策略转向。首见和登记均不等于首销，同源文案变化不能证明改款。",
  "采价与文案按品牌授权竞品核对，未映射到成交渠道。报价不等于成交价，促销权益、库存、可售及配置历史待核。"];

function check(ok) {
  if (!ok) throw Error("品牌、期间、同款量价、动作范围或证据不一致，请重查。");
}

function identity(d, a) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...page } = d;
  const literals = d.number_literals ?? {}, used = new Set();
  function canonical(x, path = "") {
    if (typeof x === "number" && path.startsWith("/2/") && Object.hasOwn(literals, path.slice(2))) {
      const value = literals[path.slice(2)];
      check(text(value) && JSON.parse(value) === x);
      used.add(path);
      return value;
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
  const p = d.profile;
  check(d.question_id === "CR-02" && p.question_id === "CR-01" && p.method_version === "1.0" &&
    d.method_version === "1.0" && q.view === "competitor_strategy" && text(q.brand) && q.brand === d.brand &&
    p.brand === q.brand && p.market === q.market && d.scope.category_code === q.category_code &&
    same(d.scope, p.scope) && p.version === d.version && (!a.version || a.version === d.version) &&
    !a.offset && !a.rules && !a.fields?.length && (!a.coverage || a.coverage === "all") &&
    (!a.dimension || a.dimension === "market") && !a.compare_channel && !a.period_comparison &&
    d.configuration_history === "unavailable" && d.strategy_shift === "unverified" &&
    same(p.weekly_edition, d.weekly_edition) && provenance.snapshot_id === d.scope.snapshot &&
    provenance.weekly_version === d.weekly_edition.version && schema_version === "1.2" &&
    !reply && ["rules", "fallback"].includes(generation) &&
    hash(canonical(["suggestions-v1", "StrategyData", page, q, report, follow_ups, provenance.evidence])) === analysis_id &&
    used.size === Object.keys(literals).length);
  const labels = d.weekly_edition.weeks.map(weekStart);
  const end = q.week ? weekStart(q.week) : Math.max(...labels);
  const span = q.weeks * weekMs;
  const previous = q.compare_week ? weekStart(q.compare_week) : end - span;
  check(labels.length && labels.every(Number.isFinite) && unique(labels) && Number.isInteger(q.weeks) &&
    q.weeks >= 1 && q.weeks <= 13 && previous <= end - span);
  const range = t => Array.from({ length: q.weeks }, (_, i) => t - span + (i + 1) * weekMs);
  const windows = [range(end)];
  if (range(previous).every(t => labels.includes(t))) {
    windows.unshift(range(previous));
    if (previous === end - span && range(previous - span).every(t => labels.includes(t))) windows.unshift(range(previous - span));
  }
  check((!q.compare_week || windows.length > 1) && windows.flat().every(t => labels.includes(t)) &&
    same(d.periods.map(period => period.map(weekStart)), windows) && same(d.periods.at(-1), p.windows.current) &&
    same(d.periods.at(-2) ?? [], p.windows.previous));
  const channels = d.channels.map(c => c.channel);
  check(channels.length && unique(channels) && same(channels, p.layouts.map(c => c.totals.channel)) &&
    (!q.channel || same(channels, [q.channel])));
  const members = new Map();
  for (const m of p.members) {
    const sku = m.market.sku;
    check(text(sku) && !members.has(sku) && m.market.brand === q.brand && (!q.market || q.market === m.market.market) &&
      ["competitor", "own"].includes(m.role));
    members.set(sku, m);
  }
  check(members.size && (q.market || p.members.some(m => m.role === "competitor")));
  return members;
}

const exact = x => {
  if (x === null) return null;
  const m = /^(\d+)(?:\.(\d{1,4}))?$/u.exec(x);
  check(m);
  return BigInt(m[1] + (m[2] ?? "").padEnd(4, "0"));
};
function sum(rows, key = "amount") {
  const reported = rows.filter(r => r[key] !== null);
  return reported.length ? reported.reduce((a, r) => a + exact(r[key]), 0n) : null;
}
const close = (value, expected) => expected === null ? value === null : text(value) &&
  Math.abs(Number(value) - expected) <= 1e-8 * Math.max(1, Math.abs(expected));
const mean = rows => sum(rows, "quantity") ? Number(sum(rows)) / Number(sum(rows, "quantity")) : null;
const complete = row => row.quantity !== null && row.amount !== null;

function totals(t, rows, expected) {
  check(t.expected_cells === expected && t.observed_cells === rows.length &&
    t.units_cells === rows.filter(r => r.quantity !== null).length && t.revenue_cells === rows.filter(r => r.amount !== null).length &&
    t.observed_skus === new Set(rows.map(r => r.sku)).size && exact(t.revenue) === sum(rows) &&
    exact(t.units) === sum(rows, "quantity"));
}

function validateStep(p, start, eligible, batches) {
  const parts = batches.slice(start, start + 2);
  const active = eligible.filter(s => parts.every(rows => sum(rows.filter(r => r.sku === s), "quantity") > 0n));
  const [a, b] = parts.map(rows => rows.filter(r => active.includes(r.sku)));
  check(same(active, p.skus) && p.start === start && p.evidence_sha256 === digest([...a, ...b]) &&
    close(p.before, mean(a)) && close(p.after, mean(b)));
  const up = [], down = [];
  for (const s of active) {
    const [left, right] = [a, b].map(rows => rows.filter(r => r.sku === s));
    const change = sum(right) * sum(left, "quantity") - sum(left) * sum(right, "quantity");
    if (change > 0n) up.push(s);
    if (change < 0n) down.push(s);
  }
  check(same(p.rising, up) && same(p.falling, down));
  if (!active.length) return check([p.delta, p.price, p.mix].every(x => x === null) && p.opposite === false);
  const diff = Number(p.delta);
  check([p.delta, p.price, p.mix].every(text) && close(p.after, Number(p.before) + diff) &&
    close(p.delta, Number(p.price) + Number(p.mix)) && p.opposite === (diff * Number(p.price) < 0));
}

function trajectory(t, name, parts) {
  check(t.market === name && t.shares.length === parts.length);
  for (const [i, [n, d]] of parts.entries()) check(close(t.shares[i], n === null || !d ? null : 100 * Number(n) / Number(d)));
  if (!name || parts.length !== 3 || t.shares.includes(null)) return check(t.shift === "unavailable" && t.delta_pp === null);
  const compare = (a, b) => b[0] * a[1] - a[0] * b[1];
  const [a, b, c] = parts;
  const delta = 100n * compare(a, c), edge = 5n * a[1] * c[1];
  const shift = delta >= edge && compare(a, b) > 0n && compare(b, c) > 0n ? "toward" :
    delta <= -edge && compare(a, b) < 0n && compare(b, c) < 0n ? "away" : "no_sustained_shift";
  check(t.shift === shift && close(t.delta_pp, Number(t.shares[2]) - Number(t.shares[0])));
}

function channel(c, movement, members, periods) {
  const keys = new Set(), weeks = periods.flat(), skus = [...members.keys()].sort();
  for (const row of c.rows) {
    const key = JSON.stringify([row.sku, row.week]);
    check(members.has(row.sku) && row.channel === c.channel && weeks.includes(row.week) && !keys.has(key) &&
      text(row.source) && text(row.evidence_id));
    keys.add(key);
  }
  const batches = periods.map(period => c.rows.filter(r => period.includes(r.week)));
  const eligible = (rows, n) => skus.filter(s => rows.filter(r => r.sku === s && complete(r)).length === n);
  const fixed = eligible(c.rows, weeks.length);
  check(c.channel === movement.channel && same(movement.cohort_skus, fixed) &&
    movement.cohort_exclusions === members.size - fixed.length && c.windows.length === periods.length &&
    c.common.length === periods.length - 1 && c.adjacent.length === c.common.length &&
    c.category_fixed_count >= fixed.length && c.category_totals.length === periods.length);
  const seen = new Set();
  for (const [i, rows] of batches.entries()) {
    const w = c.windows[i], matched = rows.filter(r => fixed.includes(r.sku));
    const fresh = [...new Set(rows.filter(r => r.quantity !== null || r.amount !== null).map(r => r.sku))].sort();
    const paired = rows.filter(complete);
    const reported = new Set(eligible(rows, w.weeks.length));
    check(same(w.weeks, periods[i]) && w.evidence_sha256 === digest(rows) && w.paired_cells === paired.length &&
      close(w.observed_price, mean(paired)) && close(w.fixed_price, mean(matched)) &&
      same(w.first_seen, fresh.filter(s => !seen.has(s))) &&
      same(w.incomplete, skus.filter(s => !reported.has(s))));
    fresh.forEach(s => seen.add(s));
    totals(w.observed, rows, members.size * w.weeks.length);
    totals(w.fixed, matched, fixed.length * w.weeks.length);
  }
  const active = fixed.filter(s => batches.every(rows => sum(rows.filter(r => r.sku === s), "quantity") > 0n));
  for (const [i, p] of c.adjacent.entries()) {
    const pair = eligible([...batches[i], ...batches[i + 1]], 2 * periods[0].length);
    validateStep(p, i, pair, batches);
    validateStep(c.common[i], i, active, batches);
  }
  const amounts = fixed.map(s => sum(c.rows.filter(r => r.sku === s)));
  const peak = amounts.reduce((a, b) => a > b ? a : b, 0n);
  check(same(c.without_leader.map(x => x.sku), fixed.filter((_, i) => peak > 0n && amounts[i] === peak)));
  const nameOf = s => members.get(s).market.market;
  const names = [...new Set(skus.map(nameOf))].sort((a, b) => (a ?? "") < (b ?? "") ? -1 : 1);
  check(same(c.markets.map(m => m.fixed.market), names) &&
    same(movement.groups.map(g => g.market), names.filter(n => fixed.some(s => nameOf(s) === n))));
  const portions = (scope, name) => batches.map(rows => {
    const all = rows.filter(r => scope.includes(r.sku));
    return [sum(all.filter(r => nameOf(r.sku) === name)), sum(all)];
  });
  for (const [i, name] of names.entries()) {
    const m = c.markets[i], group = movement.groups.find(g => g.market === name);
    const matched = portions(fixed, name);
    trajectory(m.fixed, name, matched);
    check(exact(m.fixed_current_amount) === matched.at(-1)[0]);
    trajectory(m.observed, name, portions(skus, name));
    trajectory(m.category, name, c.category_totals.map((v, j) => [exact(m.category_amounts[j]), exact(v)]));
    if (group) {
      check(same(group.skus, fixed.filter(s => nameOf(s) === name)) && group.periods.length === periods.length &&
        group.revenue_mix_shift === m.fixed.shift && same(group.periods.map(p => p.within_brand_revenue_pct), m.fixed.shares));
      for (const [j, p] of group.periods.entries()) {
        const selected = batches[j].filter(r => group.skus.includes(r.sku));
        check(same(p.weeks, periods[j]) && p.evidence_sha256 === digest(selected) &&
          exact(p.revenue) === sum(selected) && exact(p.units) === sum(selected, "quantity"));
      }
    }
    for (const drop of c.without_leader) {
      trajectory(drop.markets[i], name, portions(fixed.filter(s => s !== drop.sku), name));
    }
  }
  for (const drop of c.without_leader) {
    check(drop.steps.length === c.common.length && drop.markets.length === names.length);
    for (const [i, p] of drop.steps.entries()) validateStep(p, i, active.filter(s => s !== drop.sku), batches);
  }
}

function actions(d, members) {
  const a = d.strategy_checks.actions;
  check(a.scope === "brand_across_channels" && unique(d.observed_actions.map(r => r.sku)));
  const types = { registration: new Set(), quote: new Set(), wording: new Set() };
  const events = [];
  function add(sku, kind, index, ids, date, before) {
    const at = Date.parse(date);
    const window = d.periods.findIndex(p => weekStart(p[0]) <= at && at < weekStart(p.at(-1)) + weekMs);
    check(window >= 0 && ids.length && ids.every(text));
    types[kind].add(sku);
    events.push({ sku, kind, index, window, evidence_ids: ids,
      crosses_start: !!before && Date.parse(before) < weekStart(d.periods[window][0]) });
  }
  for (const r of d.observed_actions) {
    const m = members.get(r.sku);
    check(m.role === "competitor" && r.model === m.market.model && r.market === m.market.market);
    const reg = r.registration_in_window;
    if (reg) {
      const label = /^(20\d{2})年(\d{1,2})周$/u.exec(reg.label);
      check(label && weekStart(label[1] + "W" + label[2].padStart(2, "0")) === Date.parse(reg.week_start) &&
        reg.evidence.every(e => e.kind === "parameter" && e.label === "online_week" && String(e.value).trim() === reg.label));
      add(r.sku, "registration", 0, reg.evidence.map(e => e.evidence_id), reg.week_start);
    }
    for (const [i, { previous: x, current: y }] of r.quote_changes.entries()) {
      const keys = ["platform", "platform_sku", "shop", "goods_promotion", "shop_discounts", "plat_discounts",
        "is_in_stock", "link_on_off"];
      const slot = o => o.hour || o.collected_at.split("T")[1];
      check(x.shop && slot(x) === slot(y) && keys.every(k => x[k] === y[k]) && (x.goods_id || "") === (y.goods_id || "") &&
        Date.parse(y.day) - Date.parse(x.day) === dayMs && Number(x.low_hand_price_cny) !== Number(y.low_hand_price_cny));
      add(r.sku, "quote", i, [x.evidence_id, y.evidence_id], y.day, x.day);
    }
    for (const [i, { previous: x, current: y }] of r.wording_changes.entries()) {
      check(x.sku === r.sku && y.sku === r.sku && x.source === y.source &&
        !same(x.titles, y.titles) && x.period < y.period);
      add(r.sku, "wording", i, [x.evidence_id, y.evidence_id], y.period, x.period);
    }
  }
  const roster = d.observed_actions.map(r => r.sku).sort();
  check(same(events, a.events) && same(roster, a.any_skus) &&
    same(roster.filter(s => Object.values(types).filter(group => group.has(s)).length > 1), a.multiple));
  for (const [k, group] of Object.entries(types)) {
    check(same([...group].sort(), a.by_kind[k]) && a.counts[k] === events.filter(e => e.kind === k).length);
  }
}

export function verify(d, { args }) {
  const members = identity(d, args);
  const c = d.strategy_checks;
  if (!c) {
    check(same(d.gaps, ["登记上线周待核实际首销。配置历史和品牌策略意图缺少直接证据。"]));
    return true;
  }
  check(c.version === "1.1" && same(d.gaps, limits) && c.channels.length === d.channels.length);
  const refs = new Map(d.provenance.evidence.map(e => [e.evidence_id, e]));
  const paths = row => row.evidence_refs.map(id => refs.get(id).field_path);
  const items = d.report.findings, n = c.channels.length;
  const expected = c.channels.map((_, i) => "/strategy_checks/channels/" + i);
  const action = ["/strategy_checks/actions", "/observed_actions"];
  check(items.length === n * 2 + 1 && same(paths(items[n]), action) &&
    items[n].detail.endsWith(refs.get(items[n].evidence_refs[1]).excerpt) &&
    items.every(item => refs.get(item.evidence_refs[0]).excerpt === item.detail));
  for (const [i, ch] of c.channels.entries()) {
    channel(ch, d.channels[i], members, d.periods);
    check(same(paths(items[i]), [expected[i]]) && same(paths(items[n + i + 1]), [expected[i]]) &&
      items[i].label.startsWith(ch.channel + " · "));
  }
  const valid = c.channels.filter(ch => !d.profile.market && ch.markets.filter(m => m.fixed.shift !== "unavailable").length > 1)
    .flatMap(ch => ch.markets.filter(m => m.fixed.shift !== "unavailable"));
  check(c.comparable === valid.length && c.sustained === valid.filter(m => ["toward", "away"].includes(m.fixed.shift)).length);
  actions(d, members);
  check(same(d.follow_ups.map(x => x.question), ["涨的是哪几款？", "是不是新品？", "剔除主销款呢？"]) &&
    same(d.follow_ups.map(paths), [expected, action, expected]));
  return true;
}
