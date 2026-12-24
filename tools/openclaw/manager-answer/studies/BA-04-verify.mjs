import { createHash } from "node:crypto";

function check(ok) {
  if (!ok) throw Error("组合名册、周窗、量额、页码或证据与请求不一致。");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const hash = value => createHash("sha256").update(canonical(value)).digest("hex");
const equal = (a, b) => canonical(a) === canonical(b);
const digest = value => /^[a-f0-9]{64}$/.test(value);
const count = n => Number.isSafeInteger(n) && n >= 0;
const sameSet = (a, b) => equal([...a].sort(), [...b].sort());
const weekMs = 7 * 86400000;

export function monday(label) {
  const parsed = /^(?:20)?(\d\d)W(\d\d)$/.exec(label);
  if (!parsed) return NaN;
  const year = 2000 + Number(parsed[1]);
  const jan4 = new Date(Date.UTC(year, 0, 4));
  const start = jan4.getTime() - ((jan4.getUTCDay() + 6) % 7) * 86400000 + (Number(parsed[2]) - 1) * weekMs;
  return new Date(start + 3 * 86400000).getUTCFullYear() === year ? start : NaN;
}

function checkWindows(data, args) {
  const { current, previous } = data.windows;
  const labels = new Map(data.weekly_edition.weeks.map(w => [monday(w), w]));
  const weeks = args.weeks ?? 1;
  check(!labels.has(NaN) && labels.size === data.weekly_edition.weeks.length && labels.size &&
    count(weeks) && weeks >= 1 && weeks <= 13);
  const end = args.week ? monday(args.week) : Math.max(...labels.keys());
  const prior = args.compare_week ? monday(args.compare_week) : end - weeks * weekMs;
  const expected = last => Array.from({ length: weeks }, (_, i) => labels.get(last - (weeks - 1 - i) * weekMs));
  const before = expected(prior);
  check(current.every(Boolean) && equal(current, expected(end)) && prior <= end - weeks * weekMs
    && (before.every(Boolean) ? equal(previous, before) : !args.compare_week && !previous.length));
}

// The presentation includes the complete query and all suggested original answers.
// Compare this in addition to the common runtime's trusted receipt binding.
function checkIdentity(data, args) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...payload } = data;
  const query = { ...data.selection, week: args.week ?? null, weeks: args.weeks ?? 1,
    compare_week: args.compare_week ?? null, channel: args.channel ?? null, category_code: args.category_code,
    dimension: "market", offset: args.offset ?? 0, limit: args.limit ?? 5, view: "portfolio",
    brand: args.brand ?? null, portfolio_focus: args.portfolio_focus ?? "overview",
    displayed_summary: args.displayed_summary ?? null };
  check(schema_version === "1.2" && generation === "rules" && !reply && equal(gaps, data.limitations) &&
    hash(["suggestions-v1", "ContributionData", payload, query, report, follow_ups, provenance.evidence]) === analysis_id);
}

function scaled(value) {
  const match = /^(-?)(\d+)(?:\.(\d{1,4}))?$/.exec(value);
  check(match);
  return BigInt(match[1] + match[2] + (match[3] ?? "").padEnd(4, "0"));
}

function checkShare(n, d, pct) {
  if (n === null || !Number(d)) return check(pct === null);
  check(pct != null && Math.abs(Number(pct) - Number(n) * 100 / Number(d)) < 1e-9);
}

function checkDrivers(page, roster, matched, weeks) {
  check(page.drivers.length === 4 && !!page.matched_change === !!matched.length);
  for (const [i, row] of page.drivers.entries()) {
    const metric = i < 2 ? "units" : "revenue", sign = i % 2 ? 1n : -1n;
    const key = metric + "_delta";
    check(row.metric === metric && row.direction === (sign < 0 ? "down" : "up") && row.channel === page.channel
      && row.matched_skus === matched.length && row.net === (page.matched_change?.[key] ?? null));
    if (!matched.length) {
      check(row.gross === null && !row.leaders.length && row.participants === 0);
      continue;
    }
    const values = matched.map(r => ({ sku: r.sku, value: sign * scaled(r[key]), source: r.evidence_sha256 }));
    const active = values.filter(r => r.value > 0n);
    check(active.length === row.participants && active.reduce((n, r) => n + r.value, 0n) === scaled(row.gross)
      && values.reduce((n, r) => n + r.value, 0n) === sign * scaled(row.net));
    active.sort((a, b) => a.value === b.value ? (a.sku < b.sku ? -1 : 1) : a.value > b.value ? -1 : 1);
    const top = active.filter((r, i) => i < 3 || active[2].value === r.value);
    check(row.leaders.length === top.length);
    for (const [j, item] of row.leaders.entries()) {
      const { value, sku, source } = top[j];
      check(item.sku === sku && item.model === roster.get(sku).model && hash(item.evidence_ids) === source &&
        sign * scaled(item.delta) === value &&
        scaled(item.current) - scaled(item.previous) === scaled(item.delta) &&
        item.rank === 1 + active.filter(a => a.value > value).length &&
        item.tie_count === active.filter(a => a.value === value).length && item.evidence_ids.length === weeks * 2);
      checkShare(value, scaled(row.gross), item.direction_share_pct);
      const product = page.products.find(p => p.sku === sku);
      if (product) check(equal(item.evidence_ids, product.evidence_ids) &&
        item.current === product.current[metric] && item.previous === product.previous[metric]);
    }
  }
}

function checkTotals(t, n, weeks) {
  check(t.expected_cells === n * weeks && count(t.observed_cells) && t.observed_cells <= t.expected_cells
    && count(t.observed_skus) && t.observed_skus <= n);
  for (const key of ["units", "revenue"]) {
    const cells = t[key + "_cells"];
    check(count(cells) && cells <= t.observed_cells && (cells ? scaled(t[key]) >= 0n : t[key] === null));
  }
}

function checkChannel(data, page, roster, visible) {
  const { offset, limit, windows } = data;
  const { own, market, order, products, reporting_groups: groups } = page;
  check(page.channel && own.channel === page.channel && market.channel === page.channel &&
    digest(own.evidence_sha256) && digest(market.evidence_sha256) && page.product_count === roster.size
    && sameSet(order.map(p => p.sku), roster.keys()) && (!offset || offset < roster.size));
  for (const period of ["previous", "current"]) {
    checkTotals(own[period], roster.size, windows[period].length);
    checkTotals(market[period], data.market_coverage.members, windows[period].length);
    for (const metric of ["units", "revenue"]) {
      checkShare(own[period][metric], market[period][metric], page[period + "_" + metric + "_share_pct"]);
    }
  }
  const matched = order.filter(p => p.units_delta != null);
  check(order.every(p => digest(p.evidence_sha256) && digest(p.product_sha256) &&
      (p.first_positive_week === null) === (p.first_positive_evidence_id === null) &&
      (p.units_delta === null) === (p.revenue_delta === null))
    && matched.length === own.growth.matched_skus && sameSet(matched.map(r => r.sku), groups[0].skus)
    && equal(groups.map(g => g.status), ["matched", "current_only", "previous_only", "incomplete", "unseen"])
    && sameSet(groups.flatMap(g => g.skus), roster.keys()));
  for (const group of groups) {
    check(digest(group.evidence_sha256));
    for (const period of ["previous", "current"]) checkTotals(group[period], group.skus.length, windows[period].length);
  }
  const slice = order.slice(offset, offset + limit);
  check(products.length === slice.length && page.next_offset === (offset + limit < roster.size ? offset + limit : null));
  for (const [i, p] of products.entries()) {
    visible.add(p.sku);
    const first = p.first_positive;
    check(slice[i].sku === p.sku && hash(p) === slice[i].product_sha256 &&
      slice[i].observed_turn === p.observed_turn && hash(p.evidence_ids) === slice[i].evidence_sha256 &&
      slice[i].first_positive_week === (first?.week ?? null) &&
      slice[i].first_positive_evidence_id === (first?.evidence_id ?? null) &&
      (!first || first.sku === p.sku && first.channel === page.channel && Number(first.quantity) > 0 &&
        data.weekly_edition.weeks.includes(first.week) && monday(first.week) <= monday(windows.current.at(-1))));
    for (const key of ["units_delta", "revenue_delta"]) check(slice[i][key] === (p.matched_change?.[key] ?? null));
  }
  checkDrivers(page, roster, matched, windows.current.length);
  if (page.band_changes !== null) {
    check(data.band_basis && data.weekly_edition.weeks.includes(data.price_period) &&
      sameSet(page.band_changes.map(m => m.sku), groups[0].skus));
    for (const move of page.band_changes) {
      const a = move.previous, b = move.current;
      check(move.model === roster.get(move.sku).model && move.evidence_ids.length === 2 * windows.current.length &&
        move.status === (a.length > 1 || b.length > 1 ? "mixed" : !a.length || !b.length ? "unclassified"
          : a[0] === b[0] ? "same" : "moved"));
    }
  }
}

function checkReferences(data) {
  let i = 0;
  const findings = data.report.findings, evidence = data.provenance.evidence;
  function take(label, path, source) {
    const row = findings[i], ref = evidence[i++];
    check(row.label === label && equal(row.evidence_refs, [ref.evidence_id]) && ref.evidence_id === "E" + i &&
      row.detail === ref.excerpt && ref.field_path === path && ref.source === source);
  }
  take("名册", "/roster", "授权本品与事实主品牌交集");
  for (const [j, page] of data.channels.entries()) {
    const name = page.channel, path = "/channels/" + j;
    take(name + "增减与覆盖", path, "同渠道本品与市场周成交 " + page.own.evidence_sha256);
    for (const [k, title] of ["销量减量", "销量增量", "销额减量", "销额增量"].entries())
      take(name + title, path + "/drivers/" + k, "齐报本品同向贡献");
    take(name + "上线和首见", path + "/groups", "同一可比组分维度对账");
    take(name + "系列", path + "/groups", "同一可比组分维度对账");
    take(name + "成交价档", path, "同一可比组分维度对账");
  }
  check(i === findings.length && i === evidence.length && data.follow_ups.length === 3);
}

// PI-03 also verifies the entire filtered roster, including identities
// outside the first BA-04 page, against the same member digests.
export function matchesMemberKey(key, m) {
  return !!key && !!m && key.sku === m.sku && key.model === m.model &&
    key.brand === m.brand && key.market === m.market && key.series === m.series &&
    key.registered_online_week === m.registered_online_week && hash(m) === key.member_sha256;
}

export function verify(data, { args: a }) {
  check(a.view === "portfolio" && !a.period_comparison && !a.compare_channel && !a.promotion_brief &&
    (!a.dimension || a.dimension === "market") && data.question_id === "BA-04" && data.method_version === "1.1" &&
    data.brand === (a.brand ?? null) && data.portfolio_focus === (a.portfolio_focus ?? "overview") &&
    data.scope.category_code === a.category_code && data.version && (!a.version || a.version === data.version) &&
    data.scope.snapshot === data.provenance.snapshot_id && data.weekly_edition.version === data.provenance.weekly_version
    && data.offset === (a.offset ?? 0) && data.limit === (a.limit ?? 5) && (!data.offset || a.version && a.channel)
    && equal(data.selection, { market: a.market ?? null, fields: a.fields ?? [],
      operation: a.operation ?? "intersection", coverage: a.coverage ?? "all" }));
  checkWindows(data, a);
  const roster = new Map(data.roster.map(m => [m.sku, m]));
  check(roster.size === data.roster.length && roster.size === data.portfolio_coverage.members &&
    roster.size <= data.market_coverage.members && data.market_coverage.members <= data.category_coverage.members &&
    digest(data.market_members_sha256) && data.roster.every(m => m.sku && m.model && digest(m.member_sha256)
      && (!a.brand || m.brand === a.brand)) && new Set(data.channels.map(c => c.channel)).size === data.channels.length &&
    (!a.channel || data.channels.length === 1 && data.channels[0].channel === a.channel));
  const visible = new Set();
  for (const page of data.channels) checkChannel(data, page, roster, visible);
  check(sameSet(data.members.map(m => m.sku), visible) &&
    data.members.every(m => matchesMemberKey(roster.get(m.sku), m)));
  checkReferences(data);
  checkIdentity(data, a);
  return true;
}
