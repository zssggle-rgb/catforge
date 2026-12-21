import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";

const named = v => typeof v === "string" && !!v.trim();
const clean = s => s.normalize("NFKC").trim().toLowerCase();
const unique = rows => rows.every(named) && new Set(rows).size === rows.length;
const exact = (rows, set) => unique(rows) && rows.length === set.size && rows.every(s => set.has(s));
const count = n => Number.isSafeInteger(n) && n >= 0;
const escape = s => s.replaceAll("~", "~0").replaceAll("/", "~1");
const atBand = (r, c) => r.market === c.market && r.band === c.band;
const bandKey = m => JSON.stringify([m.market, m.band]);

function check(ok) {
  if (!ok) throw Error("品牌、条件、同档分母或引用与回执不一致，请重新核对。");
}

// Bind both original names, including their order, before allowing PICK or a follow-up.
function identity(data, args) {
  const {schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...page} = data;
  const literals = data.number_literals, seen = new Set();
  function canonical(v, path = "") {
    if (typeof v === "number" && path.startsWith("/2/") && Object.hasOwn(literals, path.slice(2))) {
      const literal = literals[path.slice(2)];
      check(named(literal) && JSON.parse(literal) === v);
      seen.add(path);
      return literal;
    }
    if (Array.isArray(v)) return "[" + v.map((x,i) => canonical(x, path + "/" + i)).join(",") + "]";
    if (!v || typeof v !== "object") return JSON.stringify(v);
    const keys = Object.keys(v).sort((x,y) => Buffer.compare(Buffer.from(x), Buffer.from(y)));
    return "{" + keys.map(k => JSON.stringify(k) + ":" + canonical(v[k], path + "/" + escape(k))).join(",") + "}";
  }
  const q = {category_code:args.category_code, brand:args.brand, compare_brand:args.compare_brand ?? null,
    view:"capabilities", capability_insights:true, channel:args.channel, configuration:args.configuration ?? null,
    conditions:(args.conditions ?? []).map(c => c.maximum == null ? c : {...c, maximum:String(c.maximum)}),
    metric:args.metric ?? null, offset:args.offset ?? 0, limit:args.limit ?? 5,
    week:null, compare_week:null, weeks:1, value_code:null, displayed_summary:args.displayed_summary ?? null};
  check(!reply && schema_version === "1.2" && ["rules","fallback"].includes(generation) &&
    args.view === q.view && args.capability_insights === true && !args.week && !args.compare_week &&
    (args.weeks ?? 1) === 1 && !args.value_code && !args.market && !args.field &&
    data.question_id === "PR-02" && data.method_version === "1.1" &&
    data.source_methods["PR-01"] === "1.0" && data.source_methods["PR-06"] === "1.0" &&
    named(data.version) && (!args.version || data.version === args.version) && data.channel === q.channel &&
    data.scope.category_code === "REFRIGERATOR" && data.scope.category_code === q.category_code &&
    data.scope.snapshot === provenance.snapshot_id && named(data.weekly_edition.version) &&
    data.weekly_edition.version === provenance.weekly_version && data.configuration === q.configuration &&
    (!q.offset || args.version === data.version));
  const signature = ["suggestions-v1","CapabilityReview",page,q,report,follow_ups,provenance.evidence];
  check(createHash("sha256").update(canonical(signature)).digest("hex") === analysis_id &&
    seen.size === Object.keys(literals).length);
  return q;
}

function checkCondition(row, c) {
  check(same(row.condition,c));
  const values = new Set(), drawer = c.metric === "drawer_removal_90";
  for (const o of row.observations) {
    check(!o.offer && o.evidence_ids.length && o.evidence_ids.every(named) && named(o.excerpt));
    const quotes = o.excerpt.split(" ｜ ").map(clean);
    if (drawer) {
      check(o.unit === "boolean" && typeof o.value === "boolean" && quotes.some(q => {
        const m = /^开门(?:角度)?90(?:度|°)(可|不可)(?:完整取出抽屉|取出整个抽屉)$/u.exec(q);
        return m && (m[1] === "可") === o.value;
      }));
      values.add(o.value);
    } else {
      const axis = c.metric === "body_width" ? /^(?:黄金)?(?:宽度|宽距|宽)(?=$|零嵌|三侧|设计|机身|纯平)/u
        : /^(?:机身深度|机身厚度|整机深度)(?=$|设计|零嵌|纯平)/u;
      check(["mm","cm"].includes(o.unit) && Number(o.value)>0 && quotes.some(q => {
        const m = /^(\d{1,5}(?:\.\d{1,3})?)\s*(厘米|毫米|cm|mm)/u.exec(q);
        return m && axis.test(q.slice(m[0].length)) && Number(m[1]) === Number(o.value) &&
          (({厘米:"cm", 毫米:"mm"})[m[2]] ?? m[2]) === o.unit;
      }));
      values.add(Math.round(Number(o.value)*1000) * (o.unit === "cm" ? 10 : 1));
    }
  }
  if (values.size !== 1) return check(row.status === "unknown" && row.excess === null &&
    row.reason === (values.size ? "conflicting" : "missing"));
  const [value] = values;
  if (drawer) return check(row.excess === null && row.status === (value ? "pass" : "fail") &&
    row.reason === (value ? "explicit_yes" : "explicit_no"));
  const actual = value / (c.unit === "cm" ? 10000 : 1000);
  check(row.excess !== null && Math.abs(Number(row.excess) - (actual - Number(c.maximum))) < 1e-7 &&
    row.reason === (actual > Number(c.maximum) ? "above_limit" : "within_limit") &&
    row.status === (actual > Number(c.maximum) ? "fail" : "pass"));
}

function partition(c, states) {
  const pass = states.filter(s => s === "pass").length, fail = states.filter(s => s === "fail").length;
  check(c.n === states.length && c.passed === pass && c.failed === fail && c.known === pass + fail &&
    c.unknown === states.length - pass - fail && c.threshold === Math.max(3,Math.ceil(c.n/2)) &&
    (c.known ? named(c.known_rate) && Math.abs(Number(c.known_rate) - pass/c.known)<1e-12 : c.known_rate === null));
}

function verifySide(side, a, shared) {
  const pool = side.skus.map(s => a.roster[s]), released = a.basis !== "no_band_table";
  check(pool.length && side.results.length === a.conditions.length);
  for (const [i,m] of pool.entries()) {
    check(m.sku === side.skus[i] && m.brand === side.brand && named(m.node) && named(m.model) &&
      ["own","competitor"].includes(m.role) && (m.series.status === "confirmed") === named(m.series.name) &&
      (m.series.status === "missing") === !m.series.evidence.length);
    for (const row of m.series.evidence) check(row.kind === "parameter" && row.label === "product_series" &&
      named(row.evidence_id) && (!m.series.name || clean(row.value) === clean(m.series.name)));
    if (!released) check(!m.band && !m.price_evidence && m.reference === null && !Object.keys(m.configurations).length);
    else check(!m.band || named(m.price_evidence) && named(m.market));
    check(same(Object.keys(m.checks).sort(), a.conditions.map(c => c.metric).sort()));
    for (const c of a.conditions) {
      const row = m.checks[c.metric];
      checkCondition(row, c);
      if (!released) continue;
      const r = m.reference[c.metric], known = r.passed+r.failed, total = known+r.unknown;
      check([r.passed,r.failed,r.unknown].every(count));
      const result = !m.band ? "not_comparable" : row.status === "unknown" || known<Math.max(3,Math.ceil(total/2))
        ? "insufficient" : r.passed === r.failed ? "not_comparable" :
          (row.status === "pass") === (r.passed > r.failed) ? "comparable" :
            row.status === "pass" ? "leading" : "lagging";
      check(r.status === result);
    }
    for (const [k,r] of Object.entries(m.configurations)) check(named(r.value) && r.evidence_ids.length &&
      r.evidence_ids.every(named) && !["energy_level","power_consumption"].includes(k) &&
      (k !== "refrigerating_capacity" || named(r.unit)));
  }
  const skus = list => new Set(list.map(m => m.sku));
  check(exact(side.unknown_series, skus(pool.filter(m => !m.series.name))));
  if (released) check(exact(side.unpriced,skus(pool.filter(m => !m.band))));
  else check(side.unpriced === null);
  if (a.basis === "named") {
    check(exact(side.common,skus(pool.filter(m => shared.has(bandKey(m))))) &&
      exact(side.exclusive,skus(pool.filter(m => m.band && !shared.has(bandKey(m))))));
  } else check(side.common === null && side.exclusive === null);
  for (const [i,c] of a.conditions.entries()) {
    const r = side.results[i], k = c.metric;
    check(r.metric === k && exact(r.failures, skus(pool.filter(m => m.checks[k].status === "fail"))));
    partition(r.counts, pool.map(m => m.checks[k].status));
    const grades = {}, grade = m => m.reference?.[k].status;
    if (released) for (const m of pool) grades[grade(m)] = (grades[grade(m)] ?? 0)+1;
    check(same(r.grades, released ? grades : null) &&
      exact(r.leading_skus,skus(pool.filter(m => grade(m) === "leading"))) &&
      exact(r.lagging_skus,skus(pool.filter(m => grade(m) === "lagging"))) &&
      exact(r.leading_examples, new Set(r.series.filter(s => s.leading.length).map(s => s.name))) &&
      exact(r.series.flatMap(s => s.skus),skus(pool.filter(m => m.series.name))));
    for (const s of r.series) {
      const rows = pool.filter(m => m.series.name && clean(m.series.name) === clean(s.name));
      check(exact(s.skus,skus(rows)) && exact(s.leading,skus(rows.filter(m => grade(m) === "leading"))) &&
        exact(s.lagging,skus(rows.filter(m => grade(m) === "lagging"))) &&
        exact(s.unresolved,skus(rows.filter(m => !["leading","lagging","comparable"].includes(grade(m))))) &&
        s.evaluated === rows.length - s.unresolved.length);
    }
  }
}

function direction(l,r) {
  if (l.known<l.threshold || r.known<r.threshold) return "insufficient";
  const low = l.passed*r.n - (r.passed+r.unknown)*l.n;
  const high = (l.passed+l.unknown)*r.n - r.passed*l.n;
  return low > 0 ? "left" : high < 0 ? "right" : !low && !high ? "equal" : "uncertain";
}

function verifyCell(c, a, config) {
  const groups = a.sides.map(side => side.skus.filter(s => atBand(a.roster[s],c)));
  check(groups.every(list => list.length) && same(groups[0], c.left_skus) && same(groups[1], c.right_skus));
  const get = s => {
    const m = a.roster[s];
    if (!config) return m.checks[c.metric].status;
    const item = m.configurations[c.metric];
    return !item ? "unknown" : item.value === c.registered_value ? "pass" : "fail";
  };
  const bounds = b => {
    const {left:l, right:r} = b;
    const low = l.passed*r.n - (r.passed+r.unknown)*l.n;
    const high = (l.passed+l.unknown)*r.n - r.passed*l.n;
    check(direction(l,r) === b.direction && (l.n*r.n ? named(b.low_pp) && named(b.high_pp) &&
      Math.abs(Number(b.low_pp) - low*100/(l.n*r.n))<1e-9 &&
      Math.abs(Number(b.high_pp) - high*100/(l.n*r.n))<1e-9 : b.low_pp === null && b.high_pp === null));
  };
  partition(c.bounds.left,groups[0].map(get));
  partition(c.bounds.right,groups[1].map(get));
  bounds(c.bounds);
  // A truncated list of changed trials could turn a one-model exception into
  // a general claim. Check every SKU, even failed and undocumented models.
  const changed = new Map(c.sensitive.map(r => [r.sku,r])), before = c.bounds.direction;
  check(changed.size === c.sensitive.length && c.stable === (!changed.size && ["left","right"].includes(before)));
  for (const [i,group] of groups.entries()) {
    const side = i ? "right" : "left", other = i ? "left" : "right";
    const original = c.bounds[side], trials = new Map();
    for (const sku of group) {
      const state = get(sku);
      if (!trials.has(state)) {
        const n = original.n - 1, known = original.known - Number(state !== "unknown");
        const checkSide = {n,known,threshold:Math.max(3,Math.ceil(n/2)),
          passed:original.passed-Number(state === "pass"), unknown:n-known};
        const after = i ? direction(c.bounds.left,checkSide) : direction(checkSide,c.bounds.right);
        trials.set(state,{after, rows:after === before ? null : group.filter(s => s !== sku).map(get)});
      }
      const trial = trials.get(state), {after,rows} = trial;
      if (after === before) continue;
      const item = changed.get(sku);
      const effect = after === "insufficient" ? "lost_threshold" : !["left","right"].includes(before)
        ? "new_direction" : ["left","right"].includes(after) ? "reversed" : "disappeared";
      check(item && item.effect === effect && item.after.direction === after && same(item.after[other],c.bounds[other]));
      if (trial.checked) check(same(item.after,trial.checked));
      else {
        partition(item.after[side],rows);
        bounds(item.after);
        trial.checked = item.after;
      }
      changed.delete(sku);
    }
  }
  check(!changed.size);
}

function verifyMap(data, q) {
  const a = data.comparison, skus = a.sides.flatMap(s => s.skus);
  const names = [q.brand,...(q.compare_brand ? [q.compare_brand] : [])].map(clean);
  check(a.flagship_identification === "unavailable" && unique(names) && count(a.unknown_brand_count) &&
    same(names,a.sides.map(s => clean(s.brand))) && data.brand === a.sides[0].brand &&
    data.compare_brand === (a.sides[1]?.brand ?? null) && exact(skus,new Set(Object.keys(a.roster))) &&
    same(a.conditions,q.conditions.length ? q.conditions : [{metric:"drawer_removal_90"}]) &&
    data.selected_metric === (q.metric ?? a.conditions[0].metric));
  const stop = Math.min(skus.length, q.offset + q.limit);
  check(q.offset === data.offset && q.offset < skus.length &&
    data.next_offset === (stop < skus.length ? stop : null) &&
    same(data.members,skus.slice(q.offset,stop).map(s => a.roster[s])));
  if (!data.band_basis) check(a.basis === "no_band_table" && data.price_period === null);
  else check(named(data.price_period) && a.basis === (names.length === 2 ? "named" : "all_other_models"));
  const sets = a.sides.map(s => new Set(s.skus.map(k => a.roster[k]).filter(m => m.band).map(bandKey)));
  const shared = new Set([...sets[0]].filter(k => sets[1]?.has(k)));
  for (const side of a.sides) verifySide(side,a,shared);
  if (a.basis !== "named") return check(!a.ranges.length && !a.configurations.length);
  check(exact(a.ranges.map(r => r.metric),new Set(a.conditions.map(c => c.metric))));
  for (const r of a.ranges) {
    check(exact(r.cells.map(bandKey),shared) && r.stable_count === r.cells.filter(c => c.stable).length);
    for (const c of r.cells) {
      check(c.metric === r.metric && c.registered_value === null);
      verifyCell(c,a,false);
    }
    const directions = new Set(r.cells.map(c => c.bounds.direction));
    const scope = !shared.size ? "no_common_band" : directions.has("left") && directions.has("right") ? "opposed" :
      r.stable_count >= 2 && r.stable_count === shared.size ? r.cells[0].bounds.direction :
        directions.has("left") || directions.has("right") ? "local" :
          directions.size === 1 && directions.has("equal") ? "equal" : "uncertain";
    check(scope === r.scope && (shared.size ? r.cells[r.priority] : r.priority === null) &&
      (scope === "opposed" ? r.cells[r.counterexample].bounds.direction !== r.cells[r.priority].bounds.direction :
        r.counterexample === null));
  }
  for (const c of a.configurations) {
    check(named(c.registered_value) && shared.has(bandKey(c)) && (!q.configuration || c.metric === q.configuration));
    verifyCell(c,a,true);
  }
}

function references(d) {
  const a = d.comparison, rows = d.report.findings, evidence = d.provenance.evidence;
  let i = 0, j = 0;
  const take = paths => {
    const row = rows[i++];
    const refs = paths.map(path => {
      const e = evidence[j++];
      check(e.field_path === path && e.excerpt === row.detail);
      return e.evidence_id;
    });
    check(same(row.evidence_refs,refs));
    return refs;
  };
  const base = "/comparison/sides", roster = "/comparison/roster";
  const scope = take([base,"/comparison/basis"]);
  const paths = k => [...a.sides.map((_,n) => base+"/"+n+"/results/"+k),roster];
  const selected = a.conditions.findIndex(c => c.metric === d.selected_metric);
  const indices = a.conditions.map((_,i) => i);
  const fail = k => a.sides.some(s => s.results[k].failures.length);
  for (const k of indices.toSorted((l,r) => Number(fail(r))-Number(fail(l)) ||
    Number(r === selected)-Number(l === selected))) take(paths(k));
  let changes = scope;
  for (const [n,r] of a.ranges.entries()) {
    const refs = take(["/comparison/ranges/"+n,roster]);
    if (r.metric === d.selected_metric) changes = refs;
  }
  if (a.basis !== "no_band_table") for (const k of indices) {
    const refs = take(paths(k));
    if (!a.ranges.length && k === selected) changes = refs;
  }
  if (d.configuration || a.configurations.length) take(["/comparison/configurations",roster]);
  const series = take([base,"/comparison/flagship_identification",roster]);
  take(["/members/0"]);
  const notes = ["明确不符可能同时落在任一相对等级中。未知不能当失败，安装还需核对预留和安装图。",
    "单款等级按同档全体其余款计算，具名差界只比较指定双方。系列样例不证明品牌全线或长期领先。"];
  if (d.offset || d.next_offset !== null) notes.push("以全部授权成员研究。本页明细从第 "+(d.offset+1)+
    " 款开始，共 "+Object.keys(a.roster).length+" 款。");
  check(i === rows.length && j === evidence.length && same(notes,d.gaps) &&
    same(d.follow_ups.map(q => q.evidence_refs),[scope,changes,series]));
}

export function verify(data,{args}) {
  const q = identity(data,args);
  verifyMap(data,q);
  references(data);
  return true;
}
