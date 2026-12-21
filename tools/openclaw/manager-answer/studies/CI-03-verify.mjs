import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { requireInput } from "../study-kit.mjs";

function check(ok) {
  if (!ok) throw Error("需求地图的范围、同题关系、周成交或引用不一致。");
}

const weekMs = 604800000;
export function monday(label) {
  const match = /^(?:20)?(\d{2})W(\d{2})$/u.exec(label);
  if (!match) return NaN;
  const year = 2000 + Number(match[1]), jan = new Date(Date.UTC(year, 0, 4));
  const day = jan.getTime() + ((Number(match[2]) - 1) * 7 - (jan.getUTCDay() + 6) % 7) * 86400000;
  return new Date(day + 3 * 86400000).getUTCFullYear() === year ? day : NaN;
}

export function verifyWeeks(page, args) {
  const labels = new Map(page.weekly_edition.weeks.map(w => [monday(w), w]));
  const n = args.weeks ?? 1;
  check(labels.size && labels.size === page.weekly_edition.weeks.length && !labels.has(NaN) &&
    Number.isSafeInteger(n) && n > 0 && n <= 13);
  const end = args.week ? monday(args.week) : Math.max(...labels.keys());
  const previous = args.compare_week ? monday(args.compare_week) : end - n * weekMs;
  const window = last => Array.from({length: n}, (_, i) => labels.get(last - (n - i - 1) * weekMs));
  const prior = window(previous);
  check(previous <= end - n * weekMs && same(page.windows.current, window(end)) &&
    (prior.every(Boolean) ? same(page.windows.previous, prior) : !args.compare_week && !page.windows.previous.length));
}

// Writer.finish hashes the exact response and the non-session request fields.
// This checks consistency only. Transport authority is held by follow-binding.
export function canonical(data) {
  if (Array.isArray(data)) return "[" + data.map(canonical).join(",") + "]";
  if (!data || typeof data !== "object") return JSON.stringify(data);
  const keys = Object.keys(data).sort((a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b)));
  return "{" + keys.map(k => JSON.stringify(k) + ":" + canonical(data[k])).join(",") + "}";
}

function identity(data, args) {
  const {insights, version, summary, consumer_map, report, follow_ups, provenance} = data;
  const payload = {version, summary, consumer_map};
  const query = {category_code: args.category_code, group: args.group ?? null, week: args.week ?? null,
    compare_week: args.compare_week ?? null, weeks: args.weeks ?? 1, limit: args.limit ?? 5,
    offset: args.offset ?? 0, displayed_summary: args.displayed_summary ?? null};
  if (insights) {
    const filter = args.path_filter ? {scene: null, audience: null, concern: null, value: null, ...args.path_filter} : null;
    Object.assign(query, {metric: args.metric ?? "both", path_filter: filter, group_name: args.group_name ?? null,
      compare_group: args.compare_group ?? null, rank_dimension: args.rank_dimension ?? null});
    check(insights.method_version === "1.1" && insights.metric === query.metric &&
      insights.rank_dimension === query.rank_dimension && same(filter, insights.path_filter));
    payload.insights = insights;
  } else {
    requireInput(!args.group_name && !args.compare_group && !args.path_filter && !args.rank_dimension &&
      (!args.metric || args.metric === "both"),
      "旧版地图只支持原有分组与款数摘要，无法核对指定条件。");
  }
  const content = ["suggestions-v1", "ConsumerMapData", payload, query, report, follow_ups, provenance.evidence];
  check(createHash("sha256").update(canonical(content)).digest("hex") === data.analysis_id);
}

const named = v => typeof v === "string" && !!v.trim();
const unique = a => Array.isArray(a) && a.every(named) && new Set(a).size === a.length;
const count = n => Number.isSafeInteger(n) && n >= 0;
const sameSet = (a, b) => unique(a) && a.length === b.size && a.every(s => b.has(s));
const common = n => n.criteria.flatMap(c => c.responses.flatMap(r => r.common));
const keys = n => {
  const tasks = n.tasks.flatMap(t => t.tags);
  return new Set(tasks.length ? tasks.map(t => "task:" + t.code) : common(n).map(t => "concern:" + t.code));
};
const pairKey = (s, n) => JSON.stringify([s, n]);
const tagMatches = (t, term) => !term || term === t.code || term === t.name;
const scaled = value => {
  const parsed = /^(\d+)(?:\.(\d{1,4}))?$/u.exec(value);
  check(parsed);
  return BigInt(parsed[1] + (parsed[2] ?? "").padEnd(4, "0"));
};

export function verifyTotals(t, size, weeks) {
  check(t.expected_cells === size * weeks && count(t.observed_cells) && t.observed_cells <= t.expected_cells &&
    count(t.observed_skus) && t.observed_skus <= Math.min(size, t.observed_cells) &&
    t.observed_cells <= t.observed_skus * weeks);
  for (const k of ["units", "revenue"]) {
    const n = t[k + "_cells"];
    check(count(n) && n <= t.observed_cells &&
      (n ? named(t[k]) && Number.isFinite(Number(t[k])) && Number(t[k]) >= 0 : t[k] === null));
  }
}

function verifyChannels(page, rows, size, shares = true) {
  check(rows.length === page.category_channels.length);
  for (const [i, row] of rows.entries()) {
    const base = page.category_channels[i];
    check(base.channel === row.channel && /^[0-9a-f]{64}$/u.test(row.evidence_sha256));
    verifyTotals(row.current, size, page.windows.current.length);
    verifyTotals(row.previous, size, page.windows.previous.length);
    if (shares) for (const [metric, field] of [["units", "volume_share_pct"], ["revenue", "revenue_share_pct"]]) {
      const n = row.current[metric], d = base.current[metric];
      check(row.current[metric + "_cells"] <= base.current[metric + "_cells"] &&
        (n === null || !Number(d) ? row[field] === null :
          named(row[field]) && Number(n) <= Number(d) && Math.abs(Number(row[field]) - Number(n) * 100 / Number(d)) < 1e-8));
    }
  }
}

function verifyMap(page, args, insights) {
  check(page.question_id === "CI-03" && page.method_version === "1.0" &&
    page.source_methods["CI-04"] === "1.0" && page.source_methods["MR-04"] === "1.0" &&
    count(page.total) && page.total > 0 && count(page.matched) && page.matched <= page.total &&
    page.offset === (args.offset ?? 0) && (!page.offset || args.version) &&
    (!page.offset || page.offset < page.matched));
  const members = Object.keys(page.members), skus = new Set();
  const stop = Math.min(page.offset + (args.limit ?? 5), page.matched);
  check(members.length === stop - page.offset && page.next_offset === (stop === page.matched ? null : stop));
  check(unique(page.category_channels.map(c => c.channel)) && unique(page.groups.map(g => g.key)));
  verifyChannels(page, page.category_channels, page.total, false);
  verifyChannels(page, page.ungrouped_channels, page.ungrouped.length, false);
  for (const sku of members) {
    const p = page.members[sku];
    check(p.product.sku === sku && p.question_id === "CI-04" && p.version === page.version &&
      same(p.scope, page.scope) && same(p.editions, page.editions) && unique(p.needs.map(n => n.node)) &&
      page.no_questions.includes(sku) === !p.needs.length);
  }
  for (const group of page.groups) {
    check(group.key.startsWith(group.basis + ":") && group.skus.length && unique(group.skus));
    group.skus.forEach(s => skus.add(s));
    verifyChannels(page, group.channels, group.skus.length);
    const expected = new Set();
    for (const sku of members) {
      const hits = page.members[sku].needs.filter(n => keys(n).has(group.key));
      check(!!hits.length === group.skus.includes(sku));
      hits.forEach(n => expected.add(pairKey(sku, n.node)));
    }
    check(sameSet(group.links.map(l => pairKey(l.sku, l.node)), expected));
  }
  check(unique(page.ungrouped) && page.ungrouped.every(s => !skus.has(s)) &&
    unique(page.no_questions) && page.no_questions.every(s => page.ungrouped.includes(s)));
  if (insights?.clarification) return;
  if (page.selected_group) {
    check(page.groups.length === (args.compare_group ? 2 : 1) && page.selected_group === page.groups[0].key &&
      skus.size === page.matched);
    for (const [i, group] of page.groups.entries()) {
      const term = i ? args.compare_group : args.group ?? args.group_name;
      check(named(term) && (term === group.key || (i || !args.group) && group.label.includes(term)));
    }
  } else {
    check(!args.group && !args.group_name && !args.compare_group && page.total === page.matched &&
      page.total === skus.size + page.ungrouped.length);
    page.ungrouped.forEach(s => skus.add(s));
    const counts = new Map();
    for (const g of page.groups) for (const sku of g.skus) counts.set(sku, (counts.get(sku) || 0) + 1);
    check(sameSet(page.multiple_groups, new Set([...counts.keys()].filter(s => counts.get(s) > 1))));
  }
  if (insights) {
    check(unique(insights.roster) && insights.roster.length === page.total &&
      [...skus].every(s => insights.roster.includes(s)));
    const ordered = page.selected_group ? [...skus].sort() : insights.roster;
    check(sameSet(members, new Set(ordered.slice(page.offset, stop))));
  }
}

function verifyExample(page, group, trace, filters, pool) {
  const e = trace.example;
  if (!pool.length) return check(e === null);
  check(e?.key === group.key && named(e.model) && named(e.node) && pool.includes(e.sku));
  const {audience, criterion, task, scene, concern, value} = e;
  if (group.basis === "task") check(task.tags.some(t => "task:" + t.code === group.key));
  else check(task === null && (!criterion || "concern:" + concern.code === group.key) && !trace.complete);
  if (filters?.scene) check(scene.tags.some(t => tagMatches(t, filters.scene)));
  if (filters?.audience) check(audience.tags.some(t => tagMatches(t, filters.audience)));
  if (filters?.value) check(value && value.name === filters.value);
  if (filters?.concern) check(concern && tagMatches(concern, filters.concern));
  if (criterion) {
    const r = criterion.responses[e.response_index];
    check(r && (!concern || r.common.some(t => same(t, concern))) &&
      (!value || criterion.groups.some(t => same(t, value))) &&
      (!Object.keys(criterion.local_audiences).length || audience && Object.hasOwn(criterion.local_audiences, audience.local)));
  } else check(!concern && !value && e.response_index === null);
  if (!filters && trace.complete) check(audience && scene && task && concern && value && trace.complete_market.skus.includes(e.sku));
  if (Object.hasOwn(page.members, e.sku)) {
    const p = page.members[e.sku], n = p.needs.find(n => n.node === e.node);
    check(n && keys(n).has(group.key) && n.factor === e.factor && p.product.model === e.model && p.product.brand === e.brand);
    for (const [item, original] of [[audience, n.audiences], [scene, n.scenes], [task, n.tasks], [criterion, n.criteria]])
      check(!item || original.some(t => same(item, t)));
  }
}

function verifyInsights(page, insights, args) {
  const table = new Map();
  const roster = new Set(insights.roster);
  const covered = new Set();
  for (const r of insights.dimension_markets) {
    check(unique(r.skus) && r.skus.length && r.skus.every(s => roster.has(s)));
    verifyChannels(page, r.channels, r.skus.length);
  }
  for (const d of insights.dimensions) {
    check(["audience", "scene", "task", "concern", "value"].includes(d.dimension) &&
      named(d.name) && (d.dimension === "value" ? d.code === null : named(d.code)) &&
      count(d.market_index) && count(d.questions) && d.questions <= insights.questions &&
      insights.dimension_markets[d.market_index]?.skus.length <= d.questions &&
      /^[0-9a-f]{64}$/u.test(d.links_sha256));
  }
  check(insights.path_coverage.length === page.groups.length && count(insights.questions) &&
    count(insights.grouped_questions) && insights.grouped_questions <= insights.questions &&
    count(insights.complete_questions) && insights.complete_questions <= insights.grouped_questions &&
    count(insights.complete_skus) && insights.complete_skus <= Math.min(page.total, insights.complete_questions));
  for (const [i, t] of insights.path_coverage.entries()) {
    const g = page.groups[i];
    const steps = [t.questions, t.with_audience, t.with_scene, t.with_task, t.with_concern, t.complete];
    check(t.key === g.key && steps.every((n, j) => count(n) && (!j || n <= steps[j-1])) &&
      t.questions >= g.skus.length && t.questions >= g.links.length && t.complete_market.skus.length <= t.complete);
    const pool = t.filtered_market ?? g;
    check(Boolean(t.filtered_market) === Boolean(args.path_filter) &&
      sameSet(t.filtered_market?.skus ?? [], new Set(t.matching.map(l => l.sku))) &&
      count(t.unregistered) && Object.values(t.brands).every(count) &&
      Object.values(t.brands).reduce((s, n) => s + n, t.unregistered) === pool.skus.length);
    for (const r of [t.complete_market, pool]) {
      check(unique(r.skus) && r.skus.every(s => g.skus.includes(s)));
      verifyChannels(page, r.channels, r.skus.length);
    }
    verifyExample(page, g, t, args.path_filter, pool.skus);
    pool.skus.forEach(s => covered.add(s));
    table.set(t.key, pool);
  }
  check(Boolean(insights.filtered_union) === Boolean(args.path_filter));
  if (insights.filtered_union) {
    check(sameSet(insights.filtered_union.skus, covered));
    verifyChannels(page, insights.filtered_union.channels, covered.size);
  }
  if (args.rank_dimension) {
    const axis = args.rank_dimension;
    check(["audience","scene","concern"].includes(axis) && !args.path_filter && !page.selected_group);
    table.clear();
    for (const entry of insights.dimensions.filter(d => d.dimension === axis)) {
      check(!table.has(entry.code));
      table.set(entry.code, insights.dimension_markets[entry.market_index]);
    }
    const sample = insights.dimension_focus;
    if (table.size) {
      const lead = insights.market_examples.find(r => r.order.length &&
        (insights.metric === "both" || insights.metric === r.metric));
      check(sample && sample.code === (lead?.order[0].key ?? table.keys().next().value));
      const pool = table.get(sample.code).skus;
      check(pool.includes(sample.sku) && named(sample.node) && named(sample.model) &&
        count(sample.unregistered) && Object.values(sample.brands).every(count) &&
        Object.values(sample.brands).reduce((s, n) => s + n, sample.unregistered) === pool.length);
      if (Object.hasOwn(page.members, sample.sku)) {
        const p = page.members[sample.sku], n = p.needs.find(n => n.node === sample.node);
        check(n?.factor === sample.factor && p.product.model === sample.model);
        const tags = axis === "concern" ? common(n) : n[axis + "s"].flatMap(x => x.tags);
        check(tags.some(t => t.code === sample.code));
      }
    } else check(sample === null);
  } else check(insights.dimension_focus === null);
  check(insights.market_examples.length === page.category_channels.length * 2);
  for (const [n, list] of insights.market_examples.entries()) {
    const i = Math.floor(n / 2), base = page.category_channels[i], m = list.metric;
    check(list.channel === base.channel && m === (n % 2 ? "revenue" : "units") &&
      sameSet([...list.order.map(t => t.key), ...list.unranked], new Set(table.keys())));
    const prior = new Set(), level = new Set();
    let last, rank, tied = 0;
    for (const [j, r] of list.order.entries()) {
      const pool = table.get(r.key);
      const value = pool.channels[i].current[m];
      check(Number(base.current[m]) > 0 && value !== null && (!j || scaled(last) >= scaled(value)));
      if (!j || scaled(last) !== scaled(value)) {
        level.forEach(s => prior.add(s));
        level.clear();
        rank = j + 1;
      }
      check(r.rank === rank && sameSet(r.additional_skus, new Set(pool.skus.filter(s => !prior.has(s)))));
      verifyTotals(r.current, r.additional_skus.length, page.windows.current.length);
      r.additional_skus.forEach(s => level.add(s));
      if (j + 1 > rank && list.order[j + 1]?.rank !== rank) {
        const total = list.tied_totals[tied++];
        check(total.rank === rank && sameSet(total.additional_skus, level));
        verifyTotals(total.current, level.size, page.windows.current.length);
      }
      last = value;
    }
    check(tied === list.tied_totals.length);
    check(list.unranked.every(k => !Number(base.current[m]) || table.get(k).channels[i].current[m] === null));
  }
  const pair = insights.comparison;
  if (!pair) return check(!args.compare_group && !insights.largest_pairs.length);
  const a = new Set(table.get(pair.left).skus), b = new Set(table.get(pair.right).skus);
  check(pair.left !== pair.right && (args.compare_group ? same([pair.left, pair.right], [...table.keys()]) :
    same([pair.left, pair.right], insights.largest_pairs[0])));
  for (const [row, skus] of [[pair.shared, [...a].filter(s => b.has(s))], [pair.union, [...a, ...b]],
    [pair.left_only, [...a].filter(s => !b.has(s))], [pair.right_only, [...b].filter(s => !a.has(s))]]) {
    check(sameSet(row.skus, new Set(skus)));
    verifyChannels(page, row.channels, row.skus.length);
  }
  check(unique(pair.same_question_skus) && pair.same_question_skus.every(s => a.has(s) && b.has(s)));
}

export function verify(data, {args}) {
  const page = data.consumer_map;
  check(args.view === "demand" && !args.channel && page.version === data.version &&
    (!args.version || args.version === data.version) && page.scope.category_code === args.category_code &&
    page.scope.snapshot === data.provenance.snapshot_id && page.weekly_edition.version === data.provenance.weekly_version);
  verifyWeeks(page, args);
  identity(data, args);
  verifyMap(page, args, data.insights);
  const evidence = data.provenance.evidence;
  const rows = data.report.findings;
  if (!data.insights) {
    check(rows.length === 1 + Math.min(5, page.groups.length) && rows[0].label === "授权范围" &&
      data.summary === rows[0].detail && evidence[0].field_path === "/consumer_map" &&
      same(data.gaps, ["关联机型可跨组重叠。价量按每个渠道分别观察，实际购买理由和人群规模需独立证据。"]));
    return true;
  }
  requireInput(!data.insights.clarification, data.insights.clarification);
  verifyInsights(page, data.insights, args);
  const items = data.insights.path_coverage;
  const lead = data.insights.market_examples.find(r => r.order.length &&
    (data.insights.metric === "both" || data.insights.metric === r.metric));
  const axis = args.rank_dimension;
  const focus = axis ? -1 : page.selected_group || !lead ? items.findIndex(t => t.example)
    : items.findIndex(t => t.key === lead.order[0].key);
  const pointers = ["/insights/market_examples"];
  if (data.insights.dimension_focus) pointers.push("/insights/dimension_focus");
  else if (!axis && items.some(t => t.example)) {
    check(focus >= 0);
    pointers.push("/insights/path_coverage/" + focus);
  }
  pointers.push(data.insights.comparison ? "/insights/comparison" : "/insights/largest_pairs", "/insights");
  const missing = pointers.length - 1;
  for (const [i] of items.entries()) if (page.selected_group || i === focus)
    pointers.push(args.path_filter ? "/insights/path_coverage/" + i + "/filtered_market" : "/consumer_map/groups/" + i);
  check(pointers.length === rows.length);
  const add = pointer => pointers.push(pointer) - 1;
  const market = [0, add("/consumer_map/category_channels")];
  if (axis) market.push(add("/insights/dimensions"), add("/insights/dimension_markets"));
  else market.push(add(args.path_filter ? "/insights/path_coverage" : "/consumer_map/groups"));
  if (args.path_filter) market.push(add("/insights/filtered_union"));
  const path = data.insights.dimension_focus ? [1, ...market.slice(2)] :
    focus < 0 ? [] : [1, add("/insights/path_coverage/" + focus + "/example")];
  const ids = list => list.map(i => evidence[i].evidence_id);
  check(pointers.length === evidence.length && rows[0].detail === data.summary &&
    evidence.every((e, i) => e.field_path === pointers[i]) &&
    rows.every((r, i) => evidence[i].excerpt === r.detail &&
      same(r.evidence_refs, ids(i === 0 ? market : i === 1 && path.length ? path : [i]))) &&
    same(data.gaps, ["关联款可跨组，渠道分列。缺报保留未知。成交不证明真实偏好、购买原因或人数。"]));
  const refs = [[0, ...path], [missing - 1], [missing]];
  check(data.follow_ups.length === 3 && data.follow_ups.every((q,i) =>
    same(q.evidence_refs, refs[i].map(j => evidence[j].evidence_id))));
  return true;
}
