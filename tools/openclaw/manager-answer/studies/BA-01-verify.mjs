import { createHash } from "node:crypto";
import { isDeepStrictEqual as equal } from "node:util";
import { monday } from "./BA-04-verify.mjs";

function check(value) {
  if (!value) throw Error("品牌表现的范围、窗口、分母、贡献或引用不一致。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const hash = value => createHash("sha256").update(canonical(value)).digest("hex");
const digest = v => /^[a-f0-9]{64}$/u.test(v);
const count = n => Number.isSafeInteger(n) && n >= 0;
const unique = xs => new Set(xs).size === xs.length;
const same = (a, b, scale = 1) => a == null || b == null ? a === b :
  Math.abs(a - b) <= 1e-10 * Math.max(scale, Math.abs(a), Math.abs(b));
const total = (xs, key) => xs.length ? xs.reduce((a, x) => a + Number(x[key]), 0) : null;
const share = (a, b) => a === null || !Number(b) ? null : Number(a) * 100 / Number(b);
const diff = (a, b) => a === null || b === null ? null : b - a;
const weekMs = 604800000;

function identity(data, args) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...payload } = data;
  const query = { view: "brand_performance", brand: args.brand, market: args.market ?? null, fields: [],
    operation: "intersection", coverage: "all", week: args.week ?? null, weeks: args.weeks ?? 1,
    compare_week: args.compare_week ?? null, channel: args.channel ?? null, category_code: args.category_code,
    dimension: "market", offset: args.offset ?? 0, limit: args.limit ?? 5, displayed_summary: args.displayed_summary ?? null };
  check(Object.keys(args).every(k => Object.hasOwn(query, k) ? equal(args[k], query[k]) :
    k === "version" ? args.version === data.version : k === "ai" && args.ai === false));
  check(schema_version === "1.2" && generation === "rules" && !reply && equal(gaps, data.limitations) &&
    data.question_id === "BA-01" && data.method_version === "1.0" && data.driver_version === "1.0" &&
    args.view === query.view && args.brand && data.brand_name === args.brand && data.market_name === query.market &&
    data.version && args.category_code === data.scope.category_code && provenance.snapshot_id === data.scope.snapshot &&
    digest(data.market_edition) && digest(provenance.weekly_version) && provenance.weekly_version === data.weekly_edition.version &&
    count(query.offset) && (!query.offset || args.version && query.offset < data.brand_members) && data.offset === query.offset &&
    count(query.limit) && query.limit > 0 && query.limit <= 30 && data.limit === query.limit &&
    hash(["suggestions-v1", "BrandPerformancePage", payload, query, report, follow_ups, provenance.evidence]) === analysis_id);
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
}

function checkDriver(c, metric, d, items) {
  const { matched, market, observed } = c;
  const key = metric === "units" ? "volume_share" : "revenue_share";
  check(d.channel === c.channel && d.metric === metric && digest(d.matched_market_sha256) &&
    digest(d.market_evidence_sha256) && equal([...d.evidence_ids].sort(), items.flatMap(p => p.evidence_ids).sort()));
  const changes = items.map(x => x.change);
  for (const [p, side] of [["previous", "before"], ["current", "after"]]) {
    const k = p + "_" + metric;
    const x = d["brand_" + side], m = d["market_" + side];
    check(x === matched[p][metric] && x === observed.growth[k] && m === market.growth[k] &&
      same(total(changes, k), x) && same(matched[p][key + "_pct"], share(x, m)));
  }
  const before = d.brand_before, after = d.brand_after, scale = Math.max(1, Number(before), Number(after));
  const first = d.market_before, last = d.market_after;
  check(same(d.net, diff(before, after), scale) && same(total(changes, metric + "_delta"), d.net, scale) &&
    same(matched[metric + "_growth_pct"], share(d.net, before)) &&
    same(matched[key + "_delta_pp"], diff(share(before, first), share(after, last)), 100));
  if (before === null || after === null || !Number(first) || !Number(last)) {
    check(!d.reconciled && d.larger === "unknown" && !d.offsetting &&
      [d.expected_at_old_share, d.share_effect, d.market_effect].every(x => x === null));
  } else {
    const expected = before * last / first;
    check(d.reconciled && same(d.expected_at_old_share, expected) && same(d.market_effect, expected - before, scale) &&
      same(d.share_effect, after - expected, scale) && same(Number(d.market_effect) + Number(d.share_effect), d.net, scale) &&
      d.offsetting === (d.market_effect * d.share_effect < 0));
  }
}

function checkDirections(c, items) {
  check(c.contributions.length === 4);
  for (const [i, d] of c.contributions.entries()) {
    const metric = i < 2 ? "units" : "revenue", sign = i % 2 === 0 ? -1 : 1;
    const amount = p => p.change[metric + "_delta"] * sign;
    const side = items.filter(p => amount(p) > 0).sort((a, b) => amount(b) - amount(a) || (a.sku < b.sku ? -1 : 1));
    const gross = items.length ? side.reduce((sum, p) => sum + amount(p), 0) : null;
    check(d.channel === c.channel && d.metric === metric && d.direction === (sign < 0 ? "down" : "up") &&
      d.matched_skus === items.length && d.participants === side.length && same(d.gross, gross) &&
      same(d.net, c.drivers[Math.floor(i / 2)].net));
    const leaders = [];
    for (const p of side) {
      const rank = 1 + side.filter(x => amount(x) > amount(p)).length;
      check(p[metric + "_rank"] === rank && same(p[metric + "_direction_pct"], share(amount(p), gross)));
      if (rank <= 3) leaders.push(p);
    }
    check(leaders.length === d.leaders.length);
    for (const [j, p] of leaders.entries()) {
      const r = d.leaders[j];
      check(r.sku === p.sku && r.model === p.model && r.rank === p[metric + "_rank"] &&
        r.tie_count === side.filter(x => amount(x) === amount(p)).length &&
        r.previous === p.change["previous_" + metric] && r.current === p.change["current_" + metric] &&
        r.delta === p.change[metric + "_delta"] && equal(r.evidence_ids, p.evidence_ids));
    }
  }
}

function checkMix(c, items) {
  const { mix, matched } = c;
  const missing = items.filter(p => !Number(p.previous_price) || !Number(p.current_price));
  check(mix.channel === c.channel && equal(mix.unavailable_skus, missing.map(p => p.sku)) &&
    mix.status === (!items.length ? "no_matched" : missing.length ? "missing_price" : "complete"));
  for (const p of items) {
    for (const period of ["previous", "current"]) {
      const qty = p.change[period + "_units"], revenue = p.change[period + "_revenue"];
      check(same(p[period + "_weight"], Number(matched[period].units) ? qty / matched[period].units : null) &&
        same(p[period + "_price"], Number(qty) ? revenue / qty : null));
    }
  }
  if (mix.status !== "complete") return check([mix.average_delta, mix.mix_effect, mix.price_effect,
    mix.volume_revenue, mix.mix_revenue, mix.price_revenue, mix.revenue_delta].every(v => v === null));
  const qty = matched.current.units;
  const a = matched.previous.revenue / matched.previous.units, b = matched.current.revenue / qty;
  const scale = Math.max(a, b, 1), amount = Math.max(matched.current.revenue, matched.previous.revenue, 1);
  check(same(mix.average_delta, b - a, scale) && same(mix.mix_effect,
    items.reduce((n, p) => n + (p.current_weight - p.previous_weight) * p.previous_price, 0), scale) &&
    same(Number(mix.mix_effect) + Number(mix.price_effect), mix.average_delta, scale) &&
    same(mix.mix_revenue, mix.mix_effect * qty, amount) && same(mix.price_revenue, mix.price_effect * qty, amount) &&
    same(mix.volume_revenue, (qty - matched.previous.units) * a, amount) &&
    same(mix.revenue_delta, c.drivers[1].net) && same(mix.revenue_delta,
      Number(mix.volume_revenue) + Number(mix.price_revenue) + Number(mix.mix_revenue), amount));
}

function checkChannel(data, c, q, roster, visible) {
  const rows = c.mix.products, items = rows.filter(p => p.change), stop = q.offset + q.limit;
  check(c.channel === c.market.channel && c.channel === c.observed.channel && rows.length === data.brand_members &&
    c.product_count === rows.length && unique(rows.map(p => p.sku)) && c.next_offset === (stop < rows.length ? stop : null) &&
    equal(c.products.map(p => p.sku), rows.slice(q.offset, stop).map(p => p.sku)) &&
    rows.filter(p => p.own).length === data.brand_own_members && c.drivers.length === 2 &&
    c.matched.brand_skus === items.length && c.observed.growth.matched_skus === items.length &&
    c.matched.market_skus === c.market.growth.matched_skus && c.matched.market_skus >= items.length);
  for (const p of rows) {
    check(p.model && p.sku && digest(p.member_sha256) && digest(p.product_sha256) && (!q.market || p.market === q.market) &&
      (!p.change || p.evidence_ids.length === q.weeks * 2));
    const key = [p.model, p.market, p.series, p.own, p.member_sha256];
    if (roster.has(p.sku)) check(equal(roster.get(p.sku), key));
    roster.set(p.sku, key);
  }
  for (const [i, p] of c.products.entries()) {
    const item = rows[q.offset + i];
    check(item.product_sha256 === hash(p) && equal(item.change, p.matched_change) && equal(item.evidence_ids, p.evidence_ids));
    visible.add(p.sku);
  }
  for (const period of ["current", "previous"]) {
    const pos = c[period + "_position"], weeks = data.windows[period].length;
    check(c.market[period].expected_cells === weeks * data.market_members &&
      c.observed[period].expected_cells === weeks * data.brand_members);
    if (!weeks) { check(pos === null); continue; }
    check(pos.channel === c.channel && pos.market === q.market && pos.field === null && pos.band === null &&
      equal(pos.denominator, c.market[period]) && (!pos.brand || pos.brand.key === q.brand));
    for (const key of ["units", "revenue"]) check((pos.brand?.[key] ?? null) === c.observed[period][key]);
  }
  for (const metric of ["units", "revenue"]) {
    const d = c.drivers[metric === "units" ? 0 : 1];
    checkDriver(c, metric, d, items);
    for (const group of [c.series.map(g => g.matched_change), c.base_markets.map(g => g.change)])
      check(same(total(group.filter(Boolean), metric + "_delta"), d.net, Math.max(1, d.brand_after, d.brand_before)));
  }
  checkDirections(c, items);
  checkMix(c, items);
}

function references(data) {
  const { report: { findings }, provenance: { evidence }, channels } = data;
  let cursor = 0;
  function cite(item, title, paths) {
    check(item.label === title && item.evidence_refs.length === paths.length);
    for (const [i, path] of paths.entries()) {
      const row = evidence[cursor++];
      check(row.field_path === path && row.evidence_id === item.evidence_refs[i] && (i || item.detail === row.excerpt));
    }
  }
  check(findings.length === channels.length * 5 + 1);
  for (const [i, c] of channels.entries()) {
    const entries = [["同款表现", "matched", "observed/growth", "market/growth"],
      ["大盘与份额", "drivers/1", "drivers/0"], ["结构与成交价", "mix"],
      ["增减贡献", "contributions", "mix/products", "series", "base_markets"],
      ["观察与覆盖", "current_position", ...(c.previous_position ? ["previous_position"] : []), "observed", "market", "reporting"]];
    for (const [j, [title, ...paths]] of entries.entries())
      cite(findings[i * 5 + j], c.channel + title, paths.map(path => "/channels/" + i + "/" + path));
  }
  cite(findings.at(-1), "品牌范围", ["/brand_members", "/brand_name", "/market_members", "/brand_own_members"]);
  check(cursor === evidence.length && data.follow_ups.length === 3);
  const base = Math.max(0, channels.findIndex(c => c.matched.brand_skus));
  for (const [i, j] of [1, 3, 2].entries()) {
    const item = findings[base * 5 + j], q = data.follow_ups[i];
    check(q.question.startsWith(channels[base].channel) && q.answer === item.detail && equal(q.evidence_refs, item.evidence_refs));
  }
}

export function verify(data, { args }) {
  const q = identity(data, args);
  windows(data, q);
  check(count(data.brand_members) && count(data.market_members) && data.brand_members <= data.market_members &&
    data.channels.length && unique(data.channels.map(c => c.channel)) &&
    (!q.channel || data.channels.length === 1 && data.channels[0].channel === q.channel));
  const roster = new Map(), visible = new Set();
  for (const c of data.channels) checkChannel(data, c, q, roster, visible);
  check(roster.size === data.brand_members && visible.size === data.members.length && data.members.every(m =>
    visible.delete(m.sku) && m.brand === args.brand && hash(m) === roster.get(m.sku)[4]));
  references(data);
  return true;
}
