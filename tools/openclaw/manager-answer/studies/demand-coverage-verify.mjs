import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { canonical, verifyTotals, verifyWeeks } from "./CI-03-verify.mjs";

const hash = x => createHash("sha256").update(canonical(x)).digest("hex");
const text = x => typeof x === "string" && Boolean(x.trim());
const digest = x => /^[0-9a-f]{64}$/u.test(x);
const distinct = values => new Set(values).size === values.length;
const equalSet = (values, set) => distinct(values) && values.length === set.size && values.every(s => set.has(s));
const difference = (a, b) => new Set([...a].filter(s => !b.has(s)));
const intersect = (a, b) => new Set([...a].filter(s => b.has(s)));

function check(ok) {
  if (!ok) throw Error("需求组合的同题证据、成员或成交回执不一致。");
}

function scaled(n) {
  const match = /^(\d+)(?:\.(\d{1,4}))?$/u.exec(n);
  check(match);
  return BigInt(match[1] + (match[2] ?? "").padEnd(4, "0"));
}

function identity(data, args) {
  const {version, summary, consumer_map, limitations, report, follow_ups, provenance} = data;
  const query = {category_code: args.category_code, view: "demand_coverage", channel: args.channel ?? null,
    section: "coverage", group: null, week: args.week ?? null, weeks: args.weeks ?? 1, compare_week: null,
    offset: args.offset ?? 0, limit: args.limit ?? 5, displayed_summary: args.displayed_summary ?? null};
  check(args.view === query.view && !args.layout_insights && (args.metric ?? "both") === "both" &&
    (args.section ?? "coverage") === "coverage" && !(args.group || args.group_name || args.compare_group ||
      args.compare_week || args.path_filter || args.rank_dimension) && (!args.version || args.version === version));
  check(hash(["suggestions-v1", "CoverageData", {version, summary, consumer_map, limitations}, query,
    report, follow_ups, provenance.evidence]) === data.analysis_id && same(data.gaps, limitations));
}

function observe(scope, skus, channel, weeks) {
  check(equalSet(scope.skus, skus) && digest(scope.evidence_sha256));
  verifyTotals(scope.current, skus.size, weeks);
  const totals = scope.skus.map(s => channel.individual[s].current);
  for (const field of ["observed_cells", "observed_skus", "units_cells", "revenue_cells"]) {
    check(totals.reduce((n, t) => n + t[field], 0) === scope.current[field]);
  }
  for (const metric of ["units", "revenue"]) {
    if (scope.current[metric] !== null) check(scaled(scope.current[metric]) ===
      totals.reduce((n, t) => n + scaled(t[metric] ?? "0"), 0n));
  }
}

function verifyPath(page, g, path) {
  const member = page.roster[path.sku];
  check(member && text(path.node) && text(path.scene_node) && text(path.audience_local) &&
    path.audience_code === g.audience.code && path.scene_code === g.scene.code && path.need === g.need &&
    (!path.allowed.length || path.allowed.includes(path.audience_local)) &&
    (path.task_node ? g.need.startsWith("task:") : path.concerns.some(c => g.need === "concern:" + c)));
  for (const proof of path.proofs) {
    check(page.value_evidence && Number.isSafeInteger(path.response_index) && path.response_index >= 0 &&
      text(path.criterion) && path.criterion === proof.criterion && proof.standard === path.standard &&
      path.position === proof.position && path.sku === proof.sku && proof.model === member.model &&
      proof.question_node === path.node && proof.question === path.question && proof.need === g.need &&
      proof.point_node === path.point?.node && path.point.code === path.point_code &&
      proof.audiences.includes(g.audience.name) && proof.scenes.includes(g.scene.name) &&
      path.quotes.some(q => q.evidence_id === proof.evidence_id && q.excerpt === proof.quote));
  }
}

function checkBands(page, g, channel, sales) {
  const cells = new Map();
  for (const path of g.paths) {
    const sku = path.sku, band = channel.assigned[sku];
    if (!band) continue;
    for (const proof of path.proofs) {
      const key = JSON.stringify([page.roster[sku].market, band, proof.value]);
      if (!cells.has(key)) cells.set(key, new Set());
      cells.get(key).add(sku);
    }
  }
  for (const b of sales.bands) {
    const k = JSON.stringify([b.market, b.band, b.value]), members = cells.get(k);
    check(channel.bands_available && members && cells.delete(k));
    const own = new Set([...members].filter(s => page.roster[s].role === "own"));
    const cohort = Object.keys(channel.assigned).filter(s => channel.assigned[s] === b.band &&
      page.roster[s].market === b.market && page.roster[s].role === "own");
    check(equalSet(b.own, own) && equalSet(b.reference, difference(members, own)) &&
      [...b.unresolved, ...b.partial].every(s => page.roster[s].role === "own" && !own.has(s)));
    const status = own.size ? "covered" : b.unresolved.length ? "data_unknown" :
      cohort.length ? "observed_gap" : "no_own_in_observed_band";
    check(b.status === status && (!b.investigate || !own.size && !b.unresolved.length &&
      !b.partial.length && b.reference.length && b.reference.every(s =>
        Number(channel.individual[s].current.units) > 0 && Number(channel.individual[s].current.revenue) > 0)));
  }
  check(!cells.size);
}

function verifyGroup(page, g) {
  check(g.key === hash([g.audience.code, g.scene.code, g.need]) && g.paths.length &&
    g.sales.length === page.channels.length);
  const members = new Set(), own = new Set(), rivals = new Set(), complete = new Set();
  for (const path of g.paths) {
    verifyPath(page, g, path);
    members.add(path.sku);
    if (path.proofs.length) (page.roster[path.sku].role === "own" ? own : rivals).add(path.sku);
    if (path.task_node && path.concerns.length && path.benefits.length) complete.add(path.sku);
  }
  for (const [i, s] of g.sales.entries()) {
    const c = page.channels[i], weeks = page.windows.current.length;
    check(s.channel === c.channel && [...members].every(sku => c.associated.skus.includes(sku)));
    for (const [obs, set] of [[s.associated, members], [s.complete, complete], [s.own, own], [s.reference, rivals],
      [s.unanswered, difference(members, new Set([...own, ...rivals]))],
      [s.remaining, difference(members, new Set([s.removed]))]]) observe(obs, set, c, weeks);
    const amount = sku => scaled(c.individual[sku].current.revenue ?? "0");
    check(s.removed === null ? [...members].every(sku => amount(sku) === 0n) :
      members.has(s.removed) && amount(s.removed) > 0n && [...members].every(sku => amount(sku) <= amount(s.removed)));
    const inc = s.increment;
    if (inc) {
      check(inc.key === g.key && inc.rank > 0 && inc.additional_skus.every(sku => members.has(sku)) &&
        (inc.rank !== 1 || equalSet(inc.additional_skus, members)));
      observe({...inc, skus: inc.additional_skus}, new Set(inc.additional_skus), c, weeks);
    } else check(s.associated.current.revenue === null || !Number(c.market.current.revenue));
    checkBands(page, g, c, s);
  }
}

function verifyChannel(page, i) {
  const c = page.channels[i], weeks = page.windows.current.length, roster = new Set(Object.keys(page.roster));
  check(equalSet(Object.keys(c.individual), roster) && c.positive + c.units_only <= page.total &&
    (!c.bands_available || weeks === 1 && page.band_basis && page.weekly_edition.weeks.includes(page.price_period)));
  for (const sku of roster) {
    const r = c.individual[sku];
    check(same(r.skus, [sku]) && digest(r.evidence_sha256));
    verifyTotals(r.current, 1, weeks);
  }
  check(Object.keys(c.assigned).every(s => c.bands_available && page.roster[s].market &&
    Number(c.individual[s].current.revenue) > 0 && Number(c.individual[s].current.units) > 0));
  observe(c.market, roster, c, weeks);
  observe(c.associated, difference(roster, new Set(c.unclassified.skus)), c, weeks);
  observe(c.unclassified, difference(roster, new Set(c.associated.skus)), c, weeks);
  const sales = key => page.examples[key].sales[i];
  check(distinct(c.leaders) && c.leaders.length === (c.positive ? Math.min(c.positive, 2) : c.units_only ? 1 : 0));
  for (const [n, key] of c.leaders.entries()) {
    const s = sales(key);
    check(c.positive ? Number(s.associated.current.revenue) > 0 && s.increment.rank <= n + 1 :
      s.associated.current.revenue === null && Number(s.associated.current.units) > 0);
  }
  if (c.own_example) check(sales(c.own_example).own.skus.length > 0);
  if (c.reference_only) check(!sales(c.reference_only).own.skus.length &&
    Number(sales(c.reference_only).reference.current.revenue) > 0);
  const chosen = new Set();
  for (const p of c.priority) {
    const id = JSON.stringify([p.group, p.market, p.band, p.value]);
    const cell = sales(p.group).bands.find(b => b.investigate && b.market === p.market &&
      b.value === p.value && b.band === p.band);
    check(cell && text(p.title) && !chosen.has(id) &&
      scaled(p.reference.current.revenue) === scaled(c.priority[0].reference.current.revenue));
    chosen.add(id);
    observe(p.reference, new Set(cell.reference), c, weeks);
  }
  const pair = c.overlap;
  if (!pair) return;
  const left = new Set(sales(pair.left).associated.skus), right = new Set(sales(pair.right).associated.skus);
  check(pair.left !== pair.right && pair.shared.skus.length);
  observe(pair.shared, intersect(left, right), c, weeks);
  observe(pair.union, new Set([...left, ...right]), c, weeks);
  observe(pair.left_only, difference(left, right), c, weeks);
  observe(pair.right_only, difference(right, left), c, weeks);
  const id = p => JSON.stringify([p.sku, p.node]);
  const links = new Set(page.examples[pair.left].paths.map(id));
  check(equalSet(pair.same_question_skus, new Set(page.examples[pair.right].paths.filter(p => links.has(id(p))).map(p => p.sku))));
}

export function verifyCoverage(data, args) {
  const page = data.consumer_map, {evidence, snapshot_id, weekly_version} = data.provenance;
  identity(data, args);
  verifyWeeks(page, args);
  check(page.question_id === "CI-03" && page.method_version === "1.0" && page.version === data.version &&
    page.scope.category_code === args.category_code && page.scope.snapshot === snapshot_id &&
    page.weekly_edition.version === weekly_version && page.channel === (args.channel ?? null) &&
    page.channels.length && distinct(page.published_channels) && (!args.channel || page.published_channels.includes(args.channel)) &&
    same(page.channels.map(c => c.channel), args.channel ? [args.channel] : page.published_channels) &&
    Object.values(page.roster).every(m => ["own","competitor"].includes(m.role) && text(m.model)));
  const start = args.offset ?? 0, stop = start + (args.limit ?? 5);
  check(page.offset === start && page.groups.length === Math.min(page.total, stop) - start &&
    page.next_offset === (stop < page.total ? stop : null) && distinct(page.groups.map(g => g.key)) &&
    digest(page.groups_sha256) && (start || page.next_offset || hash(page.groups.map(g => g.key)) === page.groups_sha256));
  for (const g of page.groups) {
    verifyGroup(page, g);
    if (page.examples[g.key]) check(same(g, page.examples[g.key]));
  }
  for (const [key, g] of Object.entries(page.examples)) {
    check(key === g.key);
    verifyGroup(page, g);
  }
  page.channels.forEach((_, i) => verifyChannel(page, i));
  const paths = [...page.channels.map((_, i) => "/consumer_map/channels/" + i),
    "/consumer_map/channels", "/consumer_map/examples", "/consumer_map/channels"];
  const rows = data.report.findings;
  check(rows.length === paths.length && evidence.length === paths.length && paths.every((path, i) =>
    evidence[i].field_path === path && evidence[i].excerpt === rows[i].detail &&
    same(rows[i].evidence_refs, [evidence[i].evidence_id])));
  check(data.follow_ups.length === 3 && data.follow_ups.every((q, i) =>
    q.answer === rows[i + page.channels.length].detail && same(q.evidence_refs, rows[i + page.channels.length].evidence_refs)));
  return true;
}
