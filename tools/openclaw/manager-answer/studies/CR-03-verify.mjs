import { createHash } from "node:crypto";

function check(value) {
  if (!value) throw Error("战场竞争回执的范围、分母、排名或证据不一致。");
}

const weekMs = 604800000;
export function monday(label) {
  const parsed = /^(?:20)?(\d\d)W(\d\d)$/.exec(label);
  if (!parsed) return NaN;
  const year = 2000 + Number(parsed[1]);
  const jan4 = new Date(Date.UTC(year, 0, 4));
  const start = jan4.getTime() - ((jan4.getUTCDay() + 6) % 7) * 86400000 + (Number(parsed[2]) - 1) * weekMs;
  return new Date(start + 3 * 86400000).getUTCFullYear() === year ? start : NaN;
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}
const equal = (a, b) => canonical(a) === canonical(b);
const digest = value => /^[a-f0-9]{64}$/.test(value);
const count = n => Number.isSafeInteger(n) && n >= 0;
const unique = xs => new Set(xs).size === xs.length;
const compare = (a, b) => a < b ? -1 : a > b ? 1 : 0;
const same = (a, b) => a == null || b == null ? a === b :
  Math.abs(Number(a) - Number(b)) <= 1e-10 * Math.max(1, Math.abs(Number(a)), Math.abs(Number(b)));

function identity(data, args, legacy) {
  const keys = ["question_id", "method_version", "scope", "version", "edition", "weekly_edition", "windows",
    "coverage", "intersections", "total_battlefields", "battlefields", "next_offset", "summary"];
  if (!legacy) keys.push("selection", "roster", "available_channels", "channel_extremes", "offset");
  const payload = Object.fromEntries(keys.map(k => [k, data[k]]));
  const query = { view: "competition", market: args.market ?? null, fields: args.fields ?? [], operation: "intersection",
    coverage: "all", week: args.week ?? null, weeks: args.weeks ?? 1, compare_week: args.compare_week ?? null,
    channel: args.channel ?? null, category_code: args.category_code, dimension: "market", offset: args.offset ?? 0,
    limit: args.limit ?? 5, displayed_summary: args.displayed_summary ?? null };
  const value = canonical(["suggestions-v1", "CompetitionData", payload, query, data.report, data.follow_ups,
    data.provenance.evidence]);
  check(createHash("sha256").update(value).digest("hex") === data.analysis_id);
  return query;
}

function checkWindow(data, q) {
  const labels = new Map(data.weekly_edition.weeks.map(w => [monday(w), w]));
  check(!labels.has(NaN) && labels.size && labels.size === data.weekly_edition.weeks.length);
  const end = q.week ? monday(q.week) : Math.max(...labels.keys());
  const prior = q.compare_week ? monday(q.compare_week) : end - q.weeks * weekMs;
  const window = last => Array.from({ length: q.weeks }, (_, i) => labels.get(last - (q.weeks - 1 - i) * weekMs));
  const now = window(end), before = window(prior);
  check(count(q.weeks) && q.weeks > 0 && q.weeks <= 13 && now.every(Boolean) && equal(data.windows.current, now) &&
    prior <= end - q.weeks * weekMs && (before.every(Boolean) ? equal(data.windows.previous, before) :
      !q.compare_week && !data.windows.previous.length));
}

function roster(data, q) {
  const members = new Map(), fields = new Map(), pairs = new Map();
  const counts = { members: data.roster.length, with_fields: 0, base_only: 0, unassigned: 0, conflicts: 0,
    supplement: 0, memberships: 0, with_multiple_fields: 0 };
  for (const m of data.roster) {
    check(!members.has(m.sku) && m.sku && unique(m.fields) && (!q.market || m.market === q.market) &&
      (!q.fields.length || m.fields.includes(q.fields[0])));
    members.set(m.sku, m.brand);
    const codes = [...m.fields].sort();
    if (m.source === "unassigned" || m.source === "conflict") {
      check(!m.market && !codes.length);
      counts[m.source === "conflict" ? "conflicts" : "unassigned"]++;
    } else {
      check(m.market && ["graph", "supplement"].includes(m.source));
      if (m.source === "supplement") counts.supplement++;
      counts[codes.length ? "with_fields" : "base_only"]++;
    }
    counts.memberships += codes.length;
    if (codes.length > 1) counts.with_multiple_fields++;
    for (const [i, code] of codes.entries()) {
      const key = canonical([m.market, code]);
      if (!q.fields.length || code === q.fields[0]) {
        if (!fields.has(key)) fields.set(key, []);
        fields.get(key).push(m.sku);
      }
      for (const right of codes.slice(i + 1)) {
        const pair = canonical([code, right]);
        pairs.set(pair, (pairs.get(pair) ?? 0) + 1);
      }
    }
  }
  check(equal(counts, data.coverage) && pairs.size === data.intersections.length);
  for (const p of data.intersections) {
    const key = canonical([p.left, p.right]);
    check(p.members > 0 && pairs.get(key) === p.members && pairs.delete(key));
  }
  check(!pairs.size && fields.size === data.total_battlefields);
  return { members, fields };
}

// Preserve the exact revenue threshold and the ordering of Decimal HHI before display rounding.
function scaled(value, places = 4) {
  const m = /^(-?)(\d+)(?:\.(\d+))?(?:E([+-]?\d+))?$/i.exec(value);
  check(m);
  const decimals = m[3] ?? "";
  const zeros = places + Number(m[4] ?? 0) - decimals.length;
  check(zeros >= 0 && zeros <= 100);
  return BigInt(m[1] + m[2] + decimals + "0".repeat(zeros));
}
function checkAmounts(rows, measure, total) {
  const amounts = rows.map(r => r[measure]).filter(a => a != null);
  check(amounts.length ? total != null && amounts.reduce((n, x) => n + scaled(x), 0n) === scaled(total) : total === null);
  for (const r of rows) {
    const part = r[measure];
    check((part === null || scaled(part) >= 0n) &&
      same(r[measure + "_share_pct"], part !== null && Number(total) ? Number(part) * 100 / Number(total) : null));
  }
}

function checkMix(rows, metric, totals, skus, members, completeWeeks) {
  const counts = new Map();
  for (const sku of skus) {
    check(members.has(sku));
    const brand = members.get(sku);
    counts.set(brand, (counts.get(brand) ?? 0) + 1);
  }
  check(unique(skus) && rows.length === counts.size);
  for (const r of rows) {
    check(r.label === (r.key ?? "品牌未知") && r.members === counts.get(r.key) && counts.delete(r.key) &&
      count(r.observed_cells) && (!completeWeeks || r.observed_cells === completeWeeks * r.members));
  }
  checkAmounts(rows, "revenue", totals.revenue);
  checkAmounts(rows, "units", totals.units);
  const unknown = rows.find(r => r.key === null)?.revenue ?? null;
  const valid = rows.filter(r => r.key !== null && Number(r.revenue) > 0);
  const money = r => scaled(r.revenue);
  check(metric.unknown_brand_revenue === unknown && metric.observed_brands === valid.length);
  if (Number(unknown) || !valid.length) {
    check(metric.hhi === null && metric.effective_brands === null && metric.lead_gap_pp === null &&
      !metric.leading_brands.length && !metric.close_rivals.length);
    return null;
  }
  check(valid.every((r, i) => rows[i] === r && (!i || money(valid[i - 1]) >= money(r))));
  valid.sort((a, b) => compare(money(b), money(a)) || compare(a.key, b.key));
  const top = money(valid[0]), keys = xs => xs.map(r => r.key);
  const leaders = keys(valid.filter(r => money(r) === top));
  const close = keys(valid.filter(r => money(r) < top && money(r) * 5n >= top * 4n));
  const hhi = valid.reduce((n, r) => n + Number(r.revenue_share_pct) ** 2, 0);
  const gap = valid.length > 1 ? Number(top - money(valid[1])) * 100 / Number(scaled(totals.revenue)) : null;
  check(equal(metric.leading_brands, leaders) && equal(metric.close_rivals, close) && same(metric.lead_gap_pp, gap)
    && same(metric.hhi, hhi) && same(metric.effective_brands, 10000 / hhi));
  return valid.map((r, i) => [r.key, i > 0 && money(valid[i - 1]) === money(r)]);
}


function changes(pair, head) {
  const a = pair.current, b = pair.previous;
  if (a.hhi === null || b.hhi === null) {
    check(pair.change === "unavailable" && pair.hhi_delta === null && head === null);
    return;
  }
  const delta = scaled(a.hhi, 60) - scaled(b.hhi, 60);
  check(same(pair.hhi_delta, Number(delta) / 1e60) && compare(scaled(pair.hhi_delta, 60), 0n) === compare(delta, 0n));
  const now = [...a.leading_brands, ...a.close_rivals], prior = [...b.leading_brands, ...b.close_rivals];
  const n = now.length - prior.length;
  check(head.count_delta === n && head.leaders_changed === !equal(a.leading_brands, b.leading_brands)
    && equal(head.joined, now.filter(x => !prior.includes(x)).sort())
    && equal(head.departed, prior.filter(x => !now.includes(x)).sort())
    && equal(head.retained, prior.filter(x => now.includes(x)).sort()));
  let change = "unavailable";
  if (a.lead_gap_pp === null || b.lead_gap_pp === null) check(head.gap_delta_pp === null);
  else {
    const gap = scaled(a.lead_gap_pp, 60) - scaled(b.lead_gap_pp, 60);
    // Decimal subtraction may round the last place for gaps of different orders.
    check(same(head.gap_delta_pp, Number(gap) / 1e60) && compare(scaled(head.gap_delta_pp, 60), 0n) === compare(gap, 0n));
    const closer = gap < 0n || n > 0, less = gap > 0n || n < 0;
    change = closer && less ? "mixed" : closer ? "closer" : less ? "less_close" : "stable";
  }
  check(pair.change === change && head.conflicting ===
    (change === "mixed" || change === "closer" && delta > 0n || change === "less_close" && delta < 0n));
}

function checkRow(row, channel, members, windows) {
  const { current, brands, channel_size: size, comparable: pair, matched } = row.result;
  const skus = row.member_skus, growth = size.growth;
  check(size.channel === channel && digest(size.evidence_sha256) && digest(matched.evidence_sha256)
    && growth.matched_skus === pair.skus && pair.skus === matched.member_skus.length
    && matched.member_skus.every(sku => skus.includes(sku)));
  for (const key of ["current", "previous"]) {
    const totals = size[key], weeks = windows[key].length;
    check(totals.expected_cells === skus.length * weeks && count(totals.observed_cells) &&
      totals.observed_cells <= totals.expected_cells && count(totals.observed_skus) &&
      totals.observed_skus <= Math.min(skus.length, totals.observed_cells) && totals.observed_skus >= pair.skus);
    for (const metric of ["revenue", "units"]) {
      const cells = totals[metric + "_cells"];
      check(count(cells) && cells <= totals.observed_cells && cells >= weeks * pair.skus &&
        (cells === 0) === (totals[metric] === null));
    }
  }
  check(brands.reduce((n, x) => n + x.observed_cells, 0) === size.current.observed_cells);
  const full = checkMix(brands, current, size.current, skus, members);
  const mix = key => checkMix(matched[key], pair[key],
    { units: growth[key + "_units"], revenue: growth[key + "_revenue"] },
    matched.member_skus, members, windows[key].length);
  const sample = mix("current");
  mix("previous");
  const exclusion = full ? null : Number(current.unknown_brand_revenue) ? "unknown_brand" :
    size.current.revenue === null ? "missing_revenue" : "zero_revenue";
  check(row.exclusion === exclusion && row.sample_order_changed === (full && sample && !equal(full, sample)) &&
    row.sample_leaders_changed === (full && sample && !equal(current.leading_brands, pair.current.leading_brands))
    && same(row.sample_hhi_delta, full && sample && Number(pair.current.hhi) - Number(current.hhi)));
  changes(pair, row.head_changes);
}

function ranking(group) {
  const rows = group.rows, indices = rows.map((_, i) => i);
  const tie = (i, j) => compare(rows[i].battlefield_code, rows[j].battlefield_code) ||
    compare(rows[i].market, rows[j].market);
  const hhi = i => scaled(rows[i].result.current.hhi, 60);
  const eligible = indices.filter(i => !rows[i].exclusion);
  const order = [...eligible].sort((a, b) => compare(hhi(b), hhi(a)) || tie(a, b));
  const end = i => order.length < 2 ? [] : order.filter(j => hhi(j) === hhi(i));
  check(group.eligible === order.length && equal(group.descending, order) &&
    equal(group.highest, end(order[0])) && equal(group.lowest, end(order.at(-1))) &&
    equal(group.excluded, indices.filter(i => rows[i].exclusion)) &&
    group.comparable === rows.filter(r => r.result.comparable.change !== "unavailable").length);
  const current = i => rows[i].result.current;
  const competing = eligible.filter(i => current(i).lead_gap_pp !== null);
  const gaps = competing.map(i => scaled(current(i).lead_gap_pp, 60));
  const minimum = [...gaps].sort(compare)[0];
  const maximum = Math.max(0, ...competing.map(i => current(i).close_rivals.length));
  check(equal(group.narrowest_gap, competing.filter((i, j) => gaps[j] === minimum)) &&
    equal(group.most_rivals, competing.filter(i => maximum && current(i).close_rivals.length === maximum)));
  function priority(i) {
    const r = rows[i], head = r.head_changes;
    if (head?.conflicting) return 0;
    if (head && (head.leaders_changed || head.joined.length || head.departed.length)) return 1;
    if (r.sample_leaders_changed) return 2;
    return r.result.comparable.change === "unavailable" ? 4 : 3;
  }
  const distance = i => scaled(String(rows[i].head_changes?.gap_delta_pp ?? "0").replace(/^-/, ""), 60);
  eligible.sort((a, b) => priority(a) - priority(b) || compare(distance(b), distance(a)) || tie(a, b));
  check(equal(group.conflicts, eligible.filter(i => rows[i].head_changes?.conflicting))
    && group.focus === (eligible[0] ?? null));
}

function checkTables(data, q) {
  const { members, fields } = roster(data, q);
  const channels = data.available_channels, groups = data.channel_extremes;
  check(unique(channels) && (!q.channel || channels.includes(q.channel)) &&
    equal(groups.map(g => g.channel), q.channel ? [q.channel] : channels));
  const key = f => canonical([f.market, f.battlefield_code]);
  for (const g of groups) {
    check(g.total === data.total_battlefields && g.rows.length === g.total && unique(g.rows.map(key))
      && equal(g.rows.map(key), groups[0].rows.map(key)));
    for (const [j, row] of g.rows.entries()) {
      check(row.battlefield && row.battlefield === groups[0].rows[j].battlefield &&
        equal(row.member_skus, fields.get(key(row))));
      checkRow(row, g.channel, members, data.windows);
    }
    ranking(g);
  }
  for (const [j, f] of data.battlefields.entries()) {
    check(equal(f.member_skus, fields.get(key(f))) && f.channels.length === groups.length);
    for (const [i, g] of groups.entries()) {
      const row = g.rows[q.offset + j];
      check(key(row) === key(f) && row.battlefield === f.battlefield && equal(row.result, f.channels[i]));
    }
  }
}


function references(data, legacy) {
  const evidence = data.provenance.evidence, findings = data.report.findings;
  const refs = item => item.evidence_refs.map(id => {
    const e = evidence.find(x => x.evidence_id === id);
    check(e);
    return e.field_path;
  });
  let index = 0;
  function take(label, paths) {
    const item = findings[index++];
    check(item.label === label && equal(refs(item), paths) && evidence[index - 1].excerpt === item.detail &&
      item.evidence_refs[0] === evidence[index - 1].evidence_id);
  }
  if (legacy) {
    check(equal(data.gaps, ["集中度按可见销额计算。渠道间成交及跨战场份额不加总。"]));
    take("战场覆盖", ["/coverage"]);
    for (const [j, field] of data.battlefields.entries()) {
      for (const [i, row] of field.channels.entries()) {
        take(field.battlefield + " · " + row.channel_size.channel, ["/battlefields/" + j + "/channels/" + i]);
      }
    }
    check(index === findings.length && data.follow_ups.every(item => equal(refs(item), ["/coverage"])));
    return;
  }
  check(equal(data.gaps, ["销额集中度不能代表竞争强弱。短窗变化不足以证明竞争持续加剧。渠道分列，同款跨场，不能加总。"]));
  const peaks = [], changes = ["/channel_extremes"], lists = [];
  for (const [i, group] of data.channel_extremes.entries()) {
    const root = "/channel_extremes/" + i, path = root + "/rows/";
    const ends = new Set(group.highest.length ? [...group.highest, ...group.lowest] : group.descending.slice(0, 1));
    for (const j of [...group.narrowest_gap, ...group.most_rivals]) ends.add(j);
    peaks.push(root);
    take(group.channel + " · 集中度有效" + group.eligible + "/" + group.total + "场，头部变化可比" + group.comparable + "场",
      [root, ...[...ends].map(j => path + j)]);
    if (group.focus !== null) {
      changes.push(path + group.focus + "/result/comparable");
      lists.push([group.channel + " " + group.rows[group.focus].battlefield_code + " · 头部名单", [path + group.focus]]);
    }
  }
  take("同款对照", changes);
  take("样本与排除", ["/coverage", ...peaks]);
  for (const list of lists) take(...list);
  check(index === findings.length);
  for (const [i, question] of ["哪些品牌追得近？", "能判断竞争加剧了吗？", "哪些战场不能比？"].entries()) {
    const expected = [peaks.length ? peaks : ["/coverage"], changes, ["/coverage", ...peaks]];
    check(data.follow_ups[i].question === question && equal(refs(data.follow_ups[i]), expected[i]));
  }
}

export function verify(data, { args }) {
  const legacy = data.method_version === "1.0";
  check((legacy || data.method_version === "1.1") && data.question_id === "CR-03" && !data.reply &&
    args.view === "competition" && !args.brand && !args.period_comparison && (args.dimension ?? "market") === "market" &&
    (args.coverage ?? "all") === "all" && (args.operation ?? "intersection") === "intersection" &&
    data.scope.category_code === args.category_code && data.scope.snapshot === data.provenance.snapshot_id &&
    data.weekly_edition.version === data.provenance.weekly_version && (!args.version || data.version === args.version));
  const q = identity(data, args, legacy);
  checkWindow(data, q);
  const total = data.total_battlefields, end = q.offset + q.limit;
  check(count(total) && count(q.offset) && (!q.offset || (q.channel && args.version && q.offset < total)) &&
    q.fields.length <= 1 && (!q.fields.length || q.market && total === 1) &&
    data.battlefields.length === Math.min(q.limit, total - q.offset) && data.next_offset === (end < total ? end : null) &&
    data.battlefields.every(f => (!q.market || q.market === f.market) && (!q.fields.length || q.fields[0] === f.battlefield_code)
      && (!q.channel || f.channels.length === 1 && f.channels[0].channel_size.channel === q.channel)));
  if (!legacy) {
    check(data.offset === q.offset && equal(data.selection,
      { market: q.market, fields: q.fields, operation: q.operation, coverage: q.coverage }));
    checkTables(data, q);
  } else check(!data.channel_extremes && !data.roster && !data.selection);
  references(data, legacy);
  return true;
}
