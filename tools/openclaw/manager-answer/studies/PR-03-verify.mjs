import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";

const text = s => typeof s === "string" && !!s.trim();
const digest = s => /^[0-9a-f]{64}$/u.test(s);
const distinct = xs => xs.every(text) && new Set(xs).size === xs.length;
const set = xs => new Set(xs);
const equal = (xs, ys) => distinct(xs) && same(set(xs), set(ys));
const clean = s => s.normalize("NFKC").trim().toLowerCase();
const weekMs = 604800000;
const sha = s => createHash("sha256").update(s).digest("hex");

function check(ok) {
  if (!ok) throw Error("价值地图与本次品类、周窗、完整成员或证据不一致，请重新查询。");
}

export function weekStart(s) {
  const m = /^(?:20)?(\d{2})W(\d{2})$/iu.exec(s);
  if (!m) return NaN;
  const year = 2000 + Number(m[1]), jan = Date.UTC(year, 0, 4);
  const day = jan - ((new Date(jan).getUTCDay() + 6) % 7) * 86400000 + (Number(m[2]) - 1) * weekMs;
  return new Date(day + 3 * 86400000).getUTCFullYear() === year ? day : NaN;
}

function window(data, q) {
  const available = data.weekly_edition.weeks.map(weekStart);
  check(available.length && available.every(Number.isFinite) && new Set(available).size === available.length);
  const now = q.week ? weekStart(q.week) : Math.max(...available);
  const prior = q.compare_week ? weekStart(q.compare_week) : now - q.weeks * weekMs;
  const range = end => Array.from({ length: q.weeks }, (_, i) => end - (q.weeks - 1 - i) * weekMs);
  const covered = end => range(end).every(t => available.includes(t));
  const { current, previous } = data.windows;
  check(prior <= now - q.weeks * weekMs && covered(now) && (!q.compare_week || covered(prior)) &&
    same(current.map(weekStart), range(now)) && same(previous.map(weekStart), covered(prior) ? range(prior) : []));
}

function identity(data, q) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...page } = data;
  const literals = page.analysis.number_literals, seen = new Set();
  function canonical(x, path = "") {
    if (typeof x === "number" && path.startsWith("/2/") && Object.hasOwn(literals, path.slice(2))) {
      const literal = literals[path.slice(2)];
      check(text(literal) && JSON.parse(literal) === x);
      seen.add(path);
      return literal;
    }
    if (!x || typeof x !== "object") return JSON.stringify(x);
    if (Array.isArray(x)) return "[" + x.map((v, i) => canonical(v, path + "/" + i)).join(",") + "]";
    return "{" + Object.keys(x).sort().map(k => JSON.stringify(k) + ":" +
      canonical(x[k], path + "/" + k.replaceAll("~", "~0").replaceAll("/", "~1"))).join(",") + "}";
  }
  const body = ["suggestions-v1", "ValueMapPage", page, q, report, follow_ups, provenance.evidence];
  check(!reply && schema_version === "1.2" && ["rules", "fallback"].includes(generation) &&
    sha(canonical(body)) === analysis_id && seen.size === Object.keys(literals).length);
  const expected = ["同款在同周同渠道只计一次。组间重叠回到机型并集，渠道分开看。各组新增覆盖只扣除严格排在前面的组，并列用相同基准，不能相加或解释成新增销售。",
    "用当前映射回看两期。同名表述未确认技术等价。厂家描述和关联成交不能说明真实偏好、效果或因果贡献。"];
  if (!data.band_basis) expected.push("本版没有价带分界，量额保留未分档。");
  if (data.next_offset != null || q.offset)
    expected.push("全图排序在分页前计算。当前明细从第 " + (q.offset + 1) + " 条开始，共 " + data.matches + " 条。");
  check(same(expected, gaps));
}

function totals(t, expected) {
  check(t.expected_cells === expected && [t.observed_cells, t.units_cells, t.revenue_cells, t.observed_skus]
    .every(n => Number.isSafeInteger(n) && n >= 0 && n <= t.observed_cells) && t.observed_cells <= expected);
  for (const m of ["revenue", "units"]) check(t[m + "_cells"] ? decimal(t[m]) >= 0n : t[m] === null);
}

function decimal(n) {
  check(typeof n === "string" && /^\d+(?:\.\d{1,4})?$/u.test(n));
  const [whole, fraction = ""] = n.split(".");
  return BigInt(whole + fraction.padEnd(4, "0"));
}

function channel(ch, name, count, windows) {
  check(ch.channel === name && digest(ch.evidence_sha256) && ch.evidence_examples.every(text));
  totals(ch.current, count * windows.current.length);
  totals(ch.previous, count * windows.previous.length);
  const g = ch.growth;
  check(Number.isSafeInteger(g.matched_skus) && g.matched_skus >= 0 && g.matched_skus <= count &&
    (!g.matched_skus || windows.previous.length));
  for (const key of ["units", "revenue"]) {
    const before = g["previous_" + key], after = g["current_" + key];
    check(g.matched_skus ? decimal(before) >= 0n && decimal(after) >= 0n : before == null && after == null);
    check((g[key + "_pct"] == null) === (!g.matched_skus || decimal(before) === 0n));
  }
}

function sameColumn(quote, point) {
  if (!point) return;
  const a = clean(quote), b = clean(point.quote);
  check(text(point.name) && text(point.point_node) && text(point.point_code) && digest(point.solution_id) &&
    distinct(point.question_nodes) && (a === b || (Math.min([...a].length, [...b].length) >= 4 &&
      (a.includes(b) || b.includes(a)))));
}

function validatePage(d, q, index) {
  const a = d.analysis, selected = d.selected, members = q.view === "members";
  const keys = members ? a.parent_skus : [...index.keys()];
  const page = keys.slice(q.offset, q.offset + q.limit), { values, solutions } = d;
  check(d.matches === keys.length && (!q.offset || q.offset < d.matches) &&
    d.next_offset === (q.offset + q.limit < keys.length ? q.offset + q.limit : null) &&
    same(d.members.map(x => x.market.sku), members ? page : []) &&
    same(values.map(x => x.definition.code), !members && !selected ? page : []) &&
    same(solutions.map(x => x.solution_id), !members && selected ? page : []));
  for (const row of [...values, ...solutions]) {
    const group = index.get(row.solution_id ?? row.definition.code);
    check(row.solution_id ? same(group.skus, row.skus) && group.title === row.name :
      group.title === row.definition.title && row.members === group.skus.length &&
      group.solution_count === row.solutions && group.solution_unknown.length === row.solution_unknown);
    check(row.retail.length === a.rankings.length);
    row.retail.forEach((r, i) => {
      const ranked = a.rankings[i].rows.find(x => x.key === group.key);
      check(same(r.channel, ranked.channel) && ranked.detail &&
        ranked.detail.bands.leading.every(c => r.bands.some(item => same(item, c))));
    });
  }
  for (const m of d.members) {
    const sku = m.market.sku;
    const expected = selected ? [selected.definition.code] : a.groups.filter(g => g.skus.includes(sku)).map(g => g.key);
    check(text(m.market.model) && text(m.market.node) && equal(Object.keys(m.values), expected) &&
      m.coverage === (expected.length ? "mapped" : a.review_missing.skus.includes(sku) ?
        "claim_review_missing" : "no_confirmed_value"));
    for (const proofs of Object.values(m.values)) {
      check(proofs.length);
      for (const p of proofs) {
        check(text(p.source.evidence_id) && text(p.quote) && p.confidence === "manufacturer_statement" &&
          [p.source.label, p.source.value, p.source.tag].some(x => text(x) && x.includes(p.quote)));
        for (const s of p.solutions) {
          sameColumn(p.quote, s);
          if (selected) check(index.get(s.solution_id).skus.includes(sku));
        }
      }
    }
  }
}

function validateRanking(d, ranking, i, index) {
  const a = d.analysis, name = ranking.channel;
  channel(d.retail[i].channel, name, a.parent_skus.length, d.windows);
  check(equal(ranking.rows.map(r => r.key), index.keys()));
  const covered = new Set(), tied = new Set();
  let prior, rank;
  for (const [n, row] of ranking.rows.entries()) {
    const group = index.get(row.key);
    channel(row.channel, name, group.skus.length, d.windows);
    const amount = a.rank_by === "members" ? String(group.skus.length) : row.channel.current[a.rank_by];
    check(amount === row.score);
    const score = amount == null ? -1n : decimal(amount);
    check(prior === undefined || prior >= score);
    if (score !== prior) {
      for (const sku of tied) covered.add(sku);
      tied.clear();
      rank = amount === null ? null : n + 1;
    }
    check(row.rank === rank && same(row.added.skus, group.skus.filter(sku => !covered.has(sku))) &&
      digest(row.added.evidence_sha256));
    totals(row.added.current, row.added.skus.length * d.windows.current.length);
    for (const sku of group.skus) tied.add(sku);
    prior = score;
    if (n < 2) check(row.detail);
    if (!row.detail) continue;
    const { bands, example, exception } = row.detail;
    check(bands.available || !bands.leading.length && bands.second == null && bands.sensitive == null);
    check(d.band_basis || !bands.available);
    for (const sample of [example, exception]) {
      if (!sample) continue;
      check(group.skus.includes(sample.sku) && sample.value_code === (d.selected?.definition.code ?? row.key) &&
        text(sample.model) && text(sample.evidence_id) && text(sample.quote));
      sameColumn(sample.quote, sample.solution);
      if (sample.solution && d.selected) check(sample.solution.solution_id === row.key);
    }
    if (example) check(example.solution && example.sales_evidence.length && example.sales_evidence.every(text) &&
      (!bands.leading.length || bands.leading.some(c => c.key === example.band)));
    if (example && exception) check(example.sku !== exception.sku);
  }
}

function validateScopes(d, q, index) {
  const a = d.analysis, pair = a.overlap;
  const authorized = a.authorized_skus, names = a.rankings.map(r => r.channel);
  check(d.authorized === authorized.length && distinct(authorized) && distinct(names) &&
    d.retail.length === names.length && a.review_missing.skus.length === d.claim_review_missing &&
    a.no_value.skus.length === d.no_confirmed_value &&
    d.mapped + d.claim_review_missing + d.no_confirmed_value === d.authorized);
  const scopes = [a.review_missing, a.no_value];
  const unverified = [...a.review_missing.skus, ...a.no_value.skus];
  const linked = a.groups.flatMap(g => g.skus);
  check(distinct(unverified) && unverified.every(sku => authorized.includes(sku)) && index.size === a.groups.length);
  for (const g of a.groups) check(text(g.key) && text(g.title) && distinct(g.skus) && g.skus.length &&
    distinct(g.solution_unknown) && g.solution_unknown.every(k => g.skus.includes(k)));
  if (d.selected) {
    check(d.selected.members === a.parent_skus.length && d.selected.solutions === a.groups.length &&
      same(d.selected.retail, d.retail) && a.parent_skus.every(k => authorized.includes(k) && !unverified.includes(k)) &&
      d.selected.solution_unknown === a.solution_unknown.skus.length &&
      equal(a.parent_skus, [...linked, ...a.solution_unknown.skus]) &&
      a.solution_unknown.skus.every(k => !linked.includes(k)));
    scopes.push(a.solution_unknown);
  } else {
    check(!a.solution_unknown && same(a.parent_skus, authorized) && equal(authorized, [...linked, ...unverified]) &&
      set(linked).size === d.mapped && d.intersects.length === index.size * (index.size - 1) / 2);
    for (const p of d.intersects) {
      const left = index.get(p.left).skus, right = set(index.get(p.right).skus);
      check(p.intersection === left.filter(s => right.has(s)).length && p.union === set([...left, ...right]).size);
    }
  }
  check(!!pair === (index.size > 1));
  if (pair) {
    if (q.compare_codes.length) check(same(q.compare_codes, [pair.left, pair.right]));
    const left = index.get(pair.left).skus, right = index.get(pair.right).skus;
    check(pair.left !== pair.right && equal(pair.intersection.skus, left.filter(k => right.includes(k))) &&
      equal(pair.union.skus, [...left, ...right]) && equal(pair.left_only.skus, left.filter(k => !right.includes(k))) &&
      equal(pair.right_only.skus, right.filter(k => !left.includes(k))));
    scopes.push(pair.intersection, pair.union, pair.left_only, pair.right_only);
  }
  for (const s of scopes) {
    check(distinct(s.skus) && s.channels.length === names.length);
    s.channels.forEach((ch, i) => channel(ch, names[i], s.skus.length, d.windows));
  }
}

function validateRefs(d, q) {
  const refs = new Map(d.provenance.evidence.map(r => [r.evidence_id, r]));
  const rows = d.report.findings;
  const consumed = new Set(), leads = [];
  let pos = 0;
  function take(...paths) {
    const row = rows[pos++];
    check(row.evidence_refs.length === paths.length && text(row.detail));
    row.evidence_refs.forEach((id, n) => {
      const ref = refs.get(id);
      check(!consumed.has(id) && ref?.field_path === paths[n] && ref.excerpt === row.detail && text(ref.source));
      consumed.add(id);
    });
    return row.evidence_refs[0];
  }
  const cover = take("/analysis/parent_skus");
  for (const [i, ranking] of d.analysis.rankings.entries()) {
    const path = "/analysis/rankings/" + i;
    leads.push(take(path, "/retail/" + i, ...(ranking.rows.length ? [path + "/rows/0"] : [])));
    const opp = ranking.rows.findIndex(r => r.opposite.length);
    if (opp > 0 && !q.compare_codes.includes(ranking.rows[opp].key)) take(path + "/rows/" + opp);
    for (const key of q.compare_codes) {
      const j = ranking.rows.findIndex(r => r.key === key);
      if (j !== 0) take(path + "/rows/" + j);
    }
    if (ranking.rows.length) take(path + "/rows");
  }
  const pair = d.analysis.overlap && take("/analysis/overlap");
  const name = d.selected ? "solutions" : "values";
  d[name].forEach((item, i) => d.analysis.rankings.forEach((ranking, j) => {
    const k = ranking.rows.findIndex(r => r.key === (item.solution_id ?? item.definition.code));
    take("/" + name + "/" + i + "/retail/" + j, "/analysis/rankings/" + j + "/rows/" + k);
  }));
  d.members.forEach((_, i) => take("/members/" + i));
  check(pos === rows.length && consumed.size === d.provenance.evidence.length && d.follow_ups.length === 3);
  ["重叠机型的成交如何去重？", "哪款有同栏原文可以复查？", "为何同款变化和观察结果可能不同？"].forEach((question, i) => {
    const f = d.follow_ups[i];
    check(f.question === question && text(f.answer) && same(f.evidence_refs, i ? leads.length ? leads : [cover] : [pair || cover]));
  });
}

export function verify(d, { args, category, question }) {
  const { version, ...input } = args;
  const q = { week: null, weeks: 1, compare_week: null, displayed_summary: null, value_code: null,
    value_title: null, view: "solutions", compare_codes: [], offset: 0, limit: 5, ...input };
  const a = d.analysis;
  check((!question || question === "PR-03") && d.question_id === "PR-03" && d.method_version === "1.0" &&
    d.scope.category_code === q.category_code && (!category || category === q.category_code) &&
    ["instance", "project_id", "source_id", "snapshot", "fact_manifest_hash"].every(k => text(d.scope[k])) &&
    d.scope.snapshot === d.provenance.snapshot_id && d.weekly_edition.version === d.provenance.weekly_version &&
    ["claim", "parsed", "battlefield"].every(k => text(d.editions[k].version) && digest(d.editions[k].manifest_sha256)) &&
    text(d.version) && (!version || version === d.version) && (!q.offset || version) &&
    a.view === q.view && a.rank_by === q.rank_by && a.limit === q.limit && a.offset === q.offset &&
    (!!d.selected === !!(q.value_code || q.value_title)) && (!q.value_code || q.value_code === d.selected.definition.code) &&
    (!q.value_title || clean(q.value_title) === clean(d.selected.definition.title)) &&
    (d.band_basis == null ? !d.price_period : /^band_basis:[a-f0-9]{64}$/u.test(d.band_basis) && text(d.price_period)));
  window(d, q);
  const index = new Map(a.groups.map(g => [g.key, g]));
  validateScopes(d, q, index);
  validatePage(d, q, index);
  a.rankings.forEach((r, i) => validateRanking(d, r, i, index));
  validateRefs(d, q);
  identity(d, q);
  return true;
}
