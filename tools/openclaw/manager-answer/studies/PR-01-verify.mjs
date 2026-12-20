import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";

const limit = "当前只观察一个授权品类和冻结快照。品牌持续性、跨品类一致性和消费者品牌认知需补证。";
const evidenceLimit = "方案标识按原名归集。不同名称未必代表技术不同。厂家标称及参数联系不能替代性能实测。";
const text = x => typeof x === "string" && !!x.trim();
const clean = s => s.normalize("NFKC").trim().toLowerCase();
const hash = s => createHash("sha256").update(s).digest("hex");
const escape = s => s.replaceAll("~", "~0").replaceAll("/", "~1");
const compare = (a, b) => a < b ? -1 : a > b ? 1 : 0;
const count = n => Number.isSafeInteger(n) && n >= 0;
const unique = a => new Set(a).size === a.length;
function check(ok) {
  if (!ok) throw Error("品牌价值回执的范围、分母、产品依据或引用不一致。");
}

// Reconstruct the exact Writer.finish payload, including Python's float spellings for material attributes.
function identity(data, args) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...page } = data;
  const literals = page.number_literals ?? {}, seen = new Set();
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
      canonical(x[k], path + "/" + escape(k))).join(",") + "}";
  }
  const q = { category_code: args.category_code, brand: data.brand, view: args.view ?? "solutions",
    value_code: args.value_code ?? null, week: args.week ?? null, weeks: args.weeks ?? 1,
    compare_week: args.compare_week ?? null, offset: args.offset ?? 0, limit: args.limit ?? 5,
    displayed_summary: args.displayed_summary ?? null };
  check(schema_version === "1.2" && !reply && ["rules", "fallback"].includes(generation) &&
    hash(canonical(["suggestions-v1", "BrandValuePage", page, q, report, follow_ups, provenance.evidence])) === analysis_id
    && seen.size === Object.keys(literals).length);
  return q;
}

function checkSeries(s) {
  const confirmed = s.status === "confirmed";
  check(["confirmed", "missing", "unverified", "conflicting"].includes(s.status) &&
    confirmed === Boolean(s.name) && (s.status === "missing") === !s.evidence.length);
  for (const e of s.evidence) {
    check(e.kind === "parameter" && e.label === "product_series" && text(e.evidence_id) &&
      (!confirmed || text(e.value) && clean(e.value) === clean(s.name)));
  }
}

function checkProof(proof, definition, solutions, sku) {
  const { source, quote, confidence } = proof;
  check(text(source.evidence_id) && text(source.source) && text(quote) && confidence === "manufacturer_statement" &&
    [source.label, source.value, source.tag].some(v => text(v) && v.includes(quote)));
  for (const point of proof.solutions) {
    const a = clean(quote), b = clean(point.quote);
    check(text(point.point_code) && text(point.point_node) && text(point.name) &&
      ["linked_parameters", "manufacturer_only", "check_parameters"].includes(point.evidence_scope) &&
      (a === b || Math.min([...a].length, [...b].length) >= 4 && (a.includes(b) || b.includes(a))));
    const key = hash(JSON.stringify([definition.node, clean(point.name).replace(/\s+/gu, " ")]));
    check(key === point.solution_id);
    if (!solutions.has(key)) solutions.set(key, new Set());
    solutions.get(key).add(sku);
  }
}

function checkValue(row, breadth, skus) {
  const { value: v } = row, def = v.definition, code = def.code;
  const members = skus.filter(sku => Object.hasOwn(breadth.roster[sku].values, code));
  const n = breadth.authorized, k = breadth.mapped, m = members.length;
  check(m && same(members, v.skus) && def.kind === "common_selling_point" && def.domain === "claim" &&
    v.confidence === "manufacturer_statement" && row.supported === m && row.upper_supported === m + n - k &&
    row.after_removal === m - 1 && row.repeated === (m >= 2) && row.repeated_after_removal === (m >= 3) &&
    row.common_to_mapped === (m >= 3 && m === k) && row.broad_candidate === (m >= 3 && 2 * (m - 1) > n - 1));
  const solutions = new Map(), series = new Map(), unknown = [], missing = [];
  for (const sku of members) {
    const product = breadth.roster[sku];
    const proofs = product.values[code];
    check(proofs.length);
    for (const p of proofs) checkProof(p, def, solutions, sku);
    if (!proofs.some(p => p.solutions.length)) missing.push(sku);
    if (product.series.status !== "confirmed") unknown.push(sku);
    else {
      const key = clean(product.series.name);
      if (!series.has(key)) series.set(key, []);
      series.get(key).push(sku);
    }
  }
  check(same(v.unknown_series_skus, unknown) && same(v.missing_solution_skus, missing) &&
    v.basis === (series.size >= 2 ? "multiple_series" : series.size && !unknown.length ? "one_series" : "series_unresolved")
    && v.series.length === series.size && solutions.size === v.solutions.length && row.with_solution === m - missing.length);
  for (const group of v.series) {
    const key = clean(group.name);
    check(same(series.get(key), group.skus) && series.delete(key));
  }
  const width = Math.max(0, ...v.solutions.map(s => s.skus.length));
  for (const s of v.solutions) {
    check(text(s.name) && solutions.has(s.code) && same(s.skus, [...solutions.get(s.code)]) &&
      hash(JSON.stringify([def.node, clean(s.name).replace(/\s+/gu, " ")])) === s.code && solutions.delete(s.code));
  }
  check(same(row.widest_solutions, v.solutions.filter(s => s.skus.length === width).map(s => s.code).sort()));
  const selected = row.examples.map(e => {
    check(members.includes(e.sku) && count(e.proof_index));
    const proof = breadth.roster[e.sku].values[code][e.proof_index];
    check(proof && (width ? count(e.solution_index) : e.solution_index === null));
    return width ? proof.solutions[e.solution_index].solution_id : null;
  });
  check(selected.length === Math.min(2, Math.max(1, v.solutions.length)) && unique(selected));
}

function checkPage(d, q) {
  const b = d.value_breadth, roster = b.roster, skus = Object.keys(roster).sort();
  const missing = [], unknown = [], codes = new Set();
  for (const sku of skus) {
    const m = roster[sku];
    const values = Object.keys(m.values);
    check(m.sku === sku && text(m.model) && clean(m.brand) === clean(d.brand) &&
      ["own", "competitor"].includes(m.role) && ["mapped", "no_confirmed_value", "claim_review_missing"].includes(m.coverage)
      && (m.coverage === "mapped") === Boolean(values.length));
    checkSeries(m.series);
    for (const key of values) codes.add(key);
    if (!values.length) missing.push(sku);
    if (!m.series.name) unknown.push(sku);
  }
  check(b.source_method === "1.0" && skus.length === b.authorized && b.authorized === d.authorized_members &&
    b.mapped === b.authorized - missing.length && d.unmapped === missing.length && same(missing, b.unmapped_skus)
    && d.unknown_series === unknown.length && same(unknown, b.unknown_series_skus));
  const code = r => r.value.definition.code;
  const list = b.rows.map(code);
  check(unique(list) && same([...list].sort(), q.value_code ? [q.value_code] : [...codes].sort()));
  for (const [i, row] of b.rows.entries()) {
    checkValue(row, b, skus);
    if (i) {
      const prev = b.rows[i - 1];
      check((prev.supported - row.supported || prev.with_solution - row.with_solution || compare(code(row), code(prev))) > 0);
    }
  }
  const filter = test => b.rows.filter(test).map(code);
  check(same(b.top_codes, filter(r => r.supported === b.rows[0].supported)) &&
    same(b.common_codes, filter(r => r.common_to_mapped)) && same(b.broad_codes, filter(r => r.broad_candidate)) &&
    same(b.single_codes, filter(r => !r.repeated)));
  if (q.view === "members") {
    const selected = q.value_code ? b.rows[0].value.skus : skus;
    check(!d.values.length && d.matches === selected.length &&
      same(d.members.map(row => row.member.market.sku), selected.slice(q.offset, q.offset + q.limit)));
    for (const { member, series } of d.members) {
      const m = roster[member.market.sku];
      check(member.market.model === m.model && member.market.brand === m.brand && member.role === m.role &&
        member.coverage === m.coverage && same(member.values, m.values) && same(series, m.series));
    }
  } else {
    const sorted = [...b.rows].sort((a, b) => b.supported - a.supported || compare(code(a), code(b)));
    check(!d.members.length && d.matches === sorted.length &&
      same(d.values, sorted.slice(q.offset, q.offset + q.limit).map(r => r.value)));
  }
}


function checkEvidence(d, legacy) {
  const findings = d.report.findings, refs = new Map(d.provenance.evidence.map(x => [x.evidence_id, x]));
  const paths = item => item.evidence_refs.map(id => refs.get(id).field_path);
  let i = 0;
  function take(label, expected) {
    const item = findings[i++];
    check(item.label === label && same(paths(item), expected) && refs.get(item.evidence_refs[0]).excerpt === item.detail);
    return item;
  }
  if (legacy) {
    take("主品牌授权覆盖", ["/authorized_members"]);
    for (const [j, v] of d.values.entries()) take(v.definition.title, ["/values/" + j]);
  } else {
    const b = d.value_breadth, root = "/value_breadth";
    take("资料覆盖", [root]);
    take("移去一款后", [root + "/rows"]);
    if (d.members.length) take("本页机型", ["/members"]);
    for (const [index, row] of b.rows.slice(0, 8).entries()) {
      const code = row.value.definition.code;
      const sources = row.examples.map(x => root + "/roster/" + escape(x.sku) + "/values/" + escape(code) + "/" + x.proof_index);
      const title = ["代表做法", "另一项价值"][index] ?? "方案补充 · " + row.value.definition.title;
      const item = take(title, [root + "/rows/" + index, ...sources]);
      for (const [j, x] of row.examples.entries()) {
        const proof = b.roster[x.sku].values[code][x.proof_index];
        const e = refs.get(item.evidence_refs[j + 1]);
        check(e.excerpt === proof.quote && e.source === "本款厂家原栏 " + proof.source.evidence_id);
      }
      if (index === Math.min(1, b.rows.length - 1)) take("系列和特例", [root]);
    }
    const targets = [[root, root + "/rows"], [root + "/rows", root], [root, "/longitudinal_evidence"]];
    for (const [j, title] of ["哪些机型共用方案？", "去掉一款后还成立吗？", "跨了哪些系列，能说明长期持续吗？"].entries()) {
      const f = d.follow_ups[j];
      check(f.question === title && same(paths(f), targets[j]));
    }
  }
  for (const [j, m] of d.members.entries()) take(m.member.market.model, ["/members/" + j]);
  check(i === findings.length && refs.size === d.provenance.evidence.length && d.follow_ups.length === 3);
}

export function verify(data, { args }) {
  const legacy = data.method_version === "1.0";
  check(data.question_id === "PR-01" && (legacy || data.method_version === "1.1") && text(data.brand) &&
    clean(args.brand) === clean(data.brand) && data.scope.category_code === args.category_code &&
    data.scope.snapshot === data.provenance.snapshot_id && (!args.version || args.version === data.version) &&
    data.longitudinal_evidence === "single_snapshot" && data.editions.claim && data.editions.parsed &&
    count(data.authorized_members) && data.authorized_members && count(data.unknown_brand_count) &&
    !args.rank_by && !args.market && !args.channel && !args.value_title && !args.compare_codes?.length &&
    same(data.gaps, legacy ? [limit] : [limit, evidenceLimit]));
  const q = identity(data, args);
  check(["members", "solutions"].includes(q.view) && count(q.offset) && q.limit >= 1 && q.limit <= 15 &&
    (!q.offset || args.version && q.offset < data.matches) &&
    data.next_offset === (q.offset + q.limit < data.matches ? q.offset + q.limit : null));
  if (legacy) {
    check(!data.value_breadth && data.values.length + data.members.length === Math.min(q.limit, data.matches - q.offset)
      && (q.view === "members" ? !data.values.length : !data.members.length)
      && data.members.every(m => clean(m.member.market.brand) === clean(data.brand) &&
        (!q.value_code || Object.hasOwn(m.member.values, q.value_code)))
      && data.values.every(v => !q.value_code || q.value_code === v.definition.code));
  } else {
    check(data.selected_code === q.value_code && data.view === q.view && data.offset === q.offset);
    checkPage(data, q);
  }
  checkEvidence(data, legacy);
  return true;
}
