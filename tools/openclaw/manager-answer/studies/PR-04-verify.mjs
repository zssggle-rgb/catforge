import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { monday } from "./CI-03-verify.mjs";

function check(ok) {
  if (!ok) throw Error("产品布局的授权范围、周次、同题成员、分档或证据不一致。");
}
const named = s => typeof s === "string" && !!s.trim();
const distinct = a => Array.isArray(a) && a.every(named) && new Set(a).size === a.length;
const exact = (a, b) => distinct(a) && a.length === b.size && a.every(s => b.has(s));
const count = n => Number.isSafeInteger(n) && n >= 0;

// Match Writer.finish, including integer-looking SKU identifiers and non-ASCII keys.
function canonical(v) {
  if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
  if (!v || typeof v !== "object") return JSON.stringify(v);
  const keys = Object.keys(v).sort((a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b)));
  return "{" + keys.map(k => JSON.stringify(k) + ":" + canonical(v[k])).join(",") + "}";
}
const digest = v => createHash("sha256").update(canonical(v)).digest("hex");
const key = g => digest([g.market, g.band, g.value, g.need]);
const pairKey = p => digest([p.market, p.band, p.own_skus]);

function scope(data, args) {
  const {version, summary, product_layout: p, analysis: a, provenance, report, follow_ups} = data;
  const query = {category_code: args.category_code, view: "layout", layout_insights: true, channel: args.channel,
    section: args.section ?? "coverage", group: null, week: args.week ?? null, weeks: 1, compare_week: null,
    offset: args.offset ?? 0, limit: args.limit ?? 5, displayed_summary: args.displayed_summary ?? null};
  check(args.view === "layout" && args.layout_insights === true && !args.group && !args.compare_week &&
    (args.weeks ?? 1) === 1 && (!args.version || args.version === version) &&
    p.question_id === "PR-04" && p.method_version === "1.0" && a.method_version === "1.1" &&
    ["PR-03", "CI-03", "MR-04"].every(k => p.source_methods[k] === "1.0") && p.version === version &&
    p.scope.category_code === args.category_code && p.scope.snapshot === provenance.snapshot_id &&
    p.channel === args.channel && p.weekly_version === provenance.weekly_version &&
    p.weekly_version === a.weekly_edition.version && p.section === query.section &&
    p.offset === query.offset && (!p.offset || args.version));
  const weeks = new Map(a.weekly_edition.weeks.map(w => [monday(w), w]));
  check(weeks.size === a.weekly_edition.weeks.length && !weeks.has(NaN) &&
    weeks.get(args.week ? monday(args.week) : Math.max(...weeks.keys())) === p.week);
  check(digest(["suggestions-v1", "LayoutData", {version, summary, product_layout: p, analysis: a},
    query, report, follow_ups, provenance.evidence]) === data.analysis_id);
  for (const section of ["coverage", "members", "overlaps"]) {
    const keys = a.section_keys[section];
    check(distinct(keys) && p.totals[section] === keys.length);
    const entries = section === "members" ? Object.keys(p.members).map(digest)
      : p[section].map(section === "coverage" ? key : pairKey);
    if (section !== p.section) check(!entries.length);
    else {
      const stop = Math.min(p.offset + query.limit, keys.length);
      const expected = keys.slice(p.offset, stop);
      check((!p.offset || p.offset < keys.length) && p.next_offset === (stop < keys.length ? stop : null) &&
        (section === "members" ? exact(entries, new Set(expected)) : same(entries, expected)));
    }
  }
}

function totals(t, size) {
  check(t.expected_cells === size && count(t.observed_cells) && t.observed_cells <= size &&
    t.observed_skus === t.observed_cells);
  for (const k of ["units", "revenue"]) {
    const n = t[k + "_cells"];
    check(count(n) && n <= t.observed_cells &&
      (n ? named(t[k]) && Number.isFinite(Number(t[k])) && Number(t[k]) >= 0 : t[k] === null));
  }
}

function verifyMembers(p, a) {
  const skus = Object.keys(a.roster);
  check(skus.length === p.authorized && exact(a.observations[a.authorized_market].skus, new Set(skus)) &&
    exact(a.section_keys.members, new Set(skus.map(digest))) &&
    exact(p.unknown_market, new Set(skus.filter(s => !a.roster[s].market))) &&
    exact(p.unknown_band, new Set(skus.filter(s => !a.roster[s].band))));
  if (a.comparable_bands) check(p.band_basis && a.weekly_edition.weeks.includes(p.price_period));
  else check(p.unknown_band.length === p.authorized && !p.totals.coverage && !p.totals.overlaps);
  for (const s of skus) {
    const m = a.roster[s];
    check(named(m.model) && ["own", "competitor"].includes(m.role) &&
      (!m.series || m.series_ids.length) && (!m.band || m.market && m.price_evidence));
  }
  for (const [sku, m] of Object.entries(p.members)) {
    const r = a.roster[sku];
    check(m.sku === sku && ["role", "model", "market", "band", "price_evidence", "series"].every(k => m[k] === r[k]) &&
      same(m.series_sources.map(s => s.evidence_id), r.series_ids) &&
      m.pairs.every(g => g.question_nodes.length && distinct(g.question_nodes) &&
        m.values.includes(g.value) && m.needs.includes(g.need)));
  }
  for (const row of a.observations) {
    check(distinct(row.skus) && row.skus.every(s => Object.hasOwn(a.roster, s)) &&
      /^[0-9a-f]{64}$/u.test(row.evidence_sha256));
    totals(row.current, row.skus.length);
  }
  const unanswered = new Set();
  for (const [k, links] of Object.entries(a.unanswered)) {
    check(p.needs[k] && links.length && distinct(links.map(l => JSON.stringify([l.sku, l.node]))));
    for (const l of links) {
      check(named(l.node) && Object.hasOwn(a.roster, l.sku));
      unanswered.add(l.sku);
    }
  }
  check(exact(a.observations[a.unlinked_demand].skus, unanswered));
}

function groups(p, a) {
  const table = new Map(), counts = {}, own = new Set(), refs = new Set();
  const owners = Object.keys(a.roster).filter(s => a.roster[s].role === "own");
  let single = 0;
  for (const [i, g] of a.groups.entries()) {
    check(key(g) === g.key && !table.has(g.key) && p.values[g.value] && p.needs[g.need] &&
      /^(?:task|concern):./u.test(g.need));
    table.set(g.key, g);
    const left = a.observations[g.own].skus, right = a.observations[g.reference].skus;
    check(left.length + right.length > 0);
    for (const [list, role, set] of [[left, "own", own], [right, "competitor", refs]]) {
      for (const sku of list) {
        const m = a.roster[sku];
        check(m.role === role && m.market === g.market && m.band === g.band);
        set.add(sku);
      }
    }
    if (!g.band) {
      check(i >= p.totals.coverage && !g.comparable && g.review === "unbanded" && g.status === "unbanded" &&
        !g.partial.length && !g.unresolved.length);
      continue;
    }
    check(g.key === a.section_keys.coverage[i] && distinct(g.unresolved) && distinct(g.partial));
    const inBand = owners.filter(s => a.roster[s].band === g.band && a.roster[s].market === g.market);
    const pending = owners.filter(s => !a.roster[s].band && (!a.roster[s].market || a.roster[s].market === g.market)
      || inBand.includes(s) && [p.unlinked, p.unknown_need, p.unknown_value].some(list => list.includes(s)));
    check(exact(g.unresolved, new Set(pending)) &&
      g.partial.every(s => inBand.includes(s) && !pending.includes(s) && !left.includes(s)));
    const status = left.length ? "covered" : pending.length ? "data_unknown" :
      inBand.length ? "observed_gap" : "no_own_in_observed_band";
    check(g.status === status && g.review === (left.length ? "covered" :
      pending.length || g.partial.length || !g.comparable ? "check_data" : "investigate"));
    if (left.length === 1) single++;
    counts[status] = (counts[status] ?? 0) + 1;
    const cell = p.coverage[i - p.offset];
    if (cell) check(key(cell) === g.key && cell.status === status && same(g.unresolved, cell.unresolved) &&
      exact(left, new Set(cell.own)) && exact(right, new Set(cell.market_reference)) &&
      exact(cell.own_scope, new Set(inBand)) && cell.expected_cells === left.length + right.length &&
      cell.observed_cells === cell.expected_cells && cell.observed_units > 0 && cell.observed_revenue > 0);
  }
  check(same(counts, p.status_counts) && single === a.single_own && table.size >= p.totals.coverage &&
    exact(a.observations[a.own_supply].skus, own) && exact(a.observations[a.reference_supply].skus, refs) &&
    exact(a.observations[a.supply_union].skus, new Set([...own, ...refs])));
  for (const c of a.cases) {
    const g = table.get(c.key);
    check(exact(Object.keys(c.own_checks), new Set(owners)) && Object.values(c.own_checks).every(named));
    for (const side of ["own", "reference"]) {
      const proof = c[side], pool = a.observations[g[side]].skus;
      if (!pool.length) check(proof === null);
      else {
        check(pool.includes(proof.sku) && proof.model === a.roster[proof.sku].model &&
          proof.need === g.need && proof.value === g.value &&
          ["question_node", "criterion", "standard", "point_node", "evidence_id", "quote"].every(k => named(proof[k])));
        if (Object.hasOwn(p.members, proof.sku)) check(p.members[proof.sku].pairs.some(pair =>
          pair.value === g.value && pair.need === g.need && pair.question_nodes.includes(proof.question_node)));
      }
    }
  }
  return table;
}

function ranking(a, table, channel) {
  const list = a.priority, prior = new Set(), layer = new Set();
  const expected = a.groups.filter(g => g.review === "investigate").map(g => g.key);
  check(list.metric === "revenue" && list.channel === channel && !list.unranked.length &&
    exact(list.order.map(r => r.key), new Set(expected)));
  let previous, rank, tied = 0;
  for (const [i, r] of list.order.entries()) {
    const pool = a.observations[table.get(r.key).reference];
    const amount = Number(pool.current.revenue);
    check(amount > 0 && Number(pool.current.units) > 0 && (!i || previous >= amount));
    if (amount !== previous) {
      layer.forEach(s => prior.add(s));
      layer.clear();
      rank = i + 1;
    }
    check(r.rank === rank && exact(r.additional_skus, new Set(pool.skus.filter(s => !prior.has(s)))));
    totals(r.current, r.additional_skus.length);
    r.additional_skus.forEach(s => layer.add(s));
    if (i + 1 > rank && list.order[i + 1]?.rank !== rank) {
      const total = list.tied_totals[tied++];
      check(total.rank === rank && exact(total.additional_skus, layer));
      totals(total.current, layer.size);
    }
    previous = amount;
  }
  check(tied === list.tied_totals.length &&
    exact(a.observations[a.priority_union].skus, new Set([...prior, ...layer])) &&
    (!expected.length || a.cases[0].key === list.order[0].key));
}

function differences(p, a) {
  check(Boolean(a.overlap) === Boolean(p.totals.overlaps));
  if (!a.overlap) return;
  const d = a.overlap, pair = d.pair;
  check(a.section_keys.overlaps.includes(pairKey(pair)) && pair.own_skus.length === 2 && distinct(pair.own_skus) &&
    pair.own_skus.every(s => a.roster[s].role === "own" && a.roster[s].market === pair.market &&
      a.roster[s].band === pair.band) && pair.combinations.length &&
    pair.union_count === pair.combinations.length + d.left_only.length + d.right_only.length);
  for (const [i, side] of ["left", "right"].entries()) {
    const hits = a.groups.filter(g => g.market === pair.market && g.band === pair.band &&
      a.observations[g.own].skus.includes(pair.own_skus[i]));
    const items = rows => rows.map(g => JSON.stringify([g.value, g.need]));
    const hasOther = g => a.observations[g.own].skus.includes(pair.own_skus[1-i]);
    check(exact(pair.combinations.map(canonical), new Set(items(hits.filter(hasOther)))) &&
      exact(d[side + "_only"].map(canonical), new Set(items(hits.filter(g => !hasOther(g))))) &&
      exact(d[side + "_at_risk"].map(canonical), new Set(items(hits.filter(g => a.observations[g.own].skus.length === 1)))));
  }
}

function references(data, p, a) {
  const evidence = data.provenance.evidence, rows = data.report.findings;
  let i = 0, j = 0;
  function read(...paths) {
    const r = rows[i++];
    const ids = paths.map(path => {
      const e = evidence[j++];
      check(e.field_path === path && e.excerpt === r.detail);
      return e.evidence_id;
    });
    check(same(r.evidence_refs, ids));
    return ids;
  }
  read("/product_layout/status_counts", "/analysis/comparable_bands", "/product_layout/unknown_band", "/analysis/single_own");
  const sales = read("/analysis/observations", "/analysis/roster", "/analysis/priority");
  read("/analysis/unanswered", "/analysis/observations/" + a.unlinked_demand);
  for (const [n, c] of a.cases.entries()) {
    const index = a.groups.findIndex(g => g.key === c.key), g = a.groups[index];
    read("/analysis/cases/" + n, "/analysis/groups/" + index, "/analysis/observations/" + g.own,
      "/analysis/observations/" + g.reference);
  }
  const gaps = read("/analysis/checks", "/analysis/roster", "/product_layout/unknown_value",
    "/product_layout/unknown_need", "/product_layout/unlinked");
  const overlap = read(a.overlap ? "/analysis/overlap" : "/product_layout/totals/overlaps",
    "/product_layout/unknown_band", "/analysis/groups");
  const members = new Map(Object.keys(p.members).map(s => [digest(s), s]));
  if (p.section === "members") {
    for (const k of a.section_keys.members.slice(p.offset, p.offset + Math.min(3, members.size))) {
      read("/product_layout/members/" + members.get(k).replaceAll("~", "~0").replaceAll("/", "~1"));
    }
  } else for (const n of p[p.section].slice(0, 3).keys()) read("/product_layout/" + p.section + "/" + n);
  const notes = ["同款、同题、同一选择标准的直接回应只说明有供给，不能证明满足全部条件、购买动机或新增销量。",
    "成交按机型、周和渠道去重。组合可重合，新增只扣除严格排在前面的组，并列共用同一基准。",
    "定位重合只用于核查，不能据此合并产品或决定上下市。"];
  if (p.offset || p.next_offset !== null) notes.push("优先项按全表计算。本页明细从第 " + (p.offset + 1) +
    " 项开始，共 " + p.totals[p.section] + " 项。");
  check(i === rows.length && j === evidence.length && same(data.gaps, notes) &&
    same(data.follow_ups.map(q => q.evidence_refs), [gaps, sales, overlap]));
}

export function verify(data, {args}) {
  const p = data.product_layout, a = data.analysis;
  scope(data, args);
  verifyMembers(p, a);
  const table = groups(p, a);
  ranking(a, table, p.channel);
  differences(p, a);
  references(data, p, a);
  return true;
}
