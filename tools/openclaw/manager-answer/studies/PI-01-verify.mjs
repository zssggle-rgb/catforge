import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";
import { weekStart } from "./PR-03-verify.mjs";

function check(ok) {
  if (!ok) throw Error("新品定义书、渠道周次、同题依据或引用不一致，请重新查询。");
}

const text = x => typeof x === "string" && !!x.trim() && x.trim() !== "-";
const unique = x => new Set(x).size === x.length;
const digest = x => typeof x === "string" && /^[a-f0-9]{64}$/u.test(x);
const routes = ["existing", "iteration", "prototype", "verify"];

function canonical(x) {
  if (!x || typeof x !== "object") return JSON.stringify(x);
  if (Array.isArray(x)) return "[" + x.map(canonical).join(",") + "]";
  return "{" + Object.keys(x).sort().map(k => JSON.stringify(k) + ":" + canonical(x[k])).join(",") + "}";
}

const hash = x => createHash("sha256").update(canonical(x)).digest("hex");

function identity(data, args) {
  const { schema_version, analysis_id, report, gaps, follow_ups, provenance, generation, reply, ...body } = data;
  const { new_product_plan: plan, scope, version } = body;
  const query = { category_code: args.category_code, view: "new_product", value_code: null, displayed_summary: null,
    market: args.market, channel: args.channel, field: null, week: args.week ?? null, weeks: 1, compare_week: null,
    offset: 0, limit: 5, need: args.need ?? null, band: args.band ?? null };
  check(schema_version === "1.2" && !reply && ["rules","fallback"].includes(generation) &&
    args.view === query.view && args.weeks === 1 && (!args.version || args.version === version) &&
    plan.question_id === "PI-01" && plan.method_version === "1.1" && same(plan.scope, scope) &&
    scope.category_code === query.category_code && scope.snapshot === provenance.snapshot_id &&
    text(version) && plan.version === version && plan.weekly_edition.version === provenance.weekly_version &&
    same(plan.source_methods, {"MR-04":"1.0","PR-04":"1.0","CI-03":"1.0","CR-04":"1.0"}) &&
    plan.channel === args.channel && plan.market === args.market && plan.selected_band === query.band &&
    plan.selected_need === query.need && same(plan.gaps, gaps) && gaps.length &&
    hash(["suggestions-v1","NewProductData",body,query,report,follow_ups,provenance.evidence]) === analysis_id);
  const dates = plan.weekly_edition.weeks.map(weekStart);
  check(unique(dates) && dates.every(Number.isFinite) && dates.includes(weekStart(plan.week)) &&
    weekStart(plan.week) === (query.week ? weekStart(query.week) : Math.max(...dates)));
  return plan;
}

function verifyDecision(d, plan, combined) {
  const { roster, rules, unknown_own_market: missing } = plan.review, c = d.cell;
  const members = [...c.own, ...c.market_reference];
  const inBand = (s, role) => roster[s]?.role === role && roster[s].band === c.band;
  check(routes.includes(d.action) && digest(d.proof_sha256) && text(d.reason) &&
    c.market === plan.market && rules.labels.includes(c.band) &&
    (!plan.selected_band || c.band === plan.selected_band) && (!plan.selected_need || c.need === plan.selected_need) &&
    members.length && unique(members) && members.length === c.expected_cells && c.observed_cells === c.expected_cells &&
    c.own.every(s => c.own_scope.includes(s)) && c.own_scope.every(s => inBand(s, "own")) &&
    c.market_reference.every(s => inBand(s, "competitor")) &&
    c.unresolved.every(s => roster[s]?.role === "own" || missing.includes(s)) &&
    (d.existing === null || c.own_scope.includes(d.existing)) &&
    (d.reference === null || c.market_reference.includes(d.reference)) &&
    Object.values(d.fields).every(group => unique(group) && group.every(s => c.market_reference.includes(s))) &&
    unique(d.supported) && d.supported.every(s => Object.values(d.fields).some(group => group.includes(s))) &&
    (d.removed === null ? !d.supported.length : d.supported.includes(d.removed)) &&
    (d.remaining_revenue === null) === (d.supported.length < 2));
  if (d.action === "existing" || d.action === "iteration") check(d.existing);
  if (d.action === "prototype") check(!d.existing && c.own_scope.length && !c.unresolved.length &&
    d.supported.length >= 2 && d.supported.includes(d.reference));
  for (const sku of members) combined.add(sku);
}

function verifyExample(e, r) {
  const d = r.directions[e.index], cell = d.cell;
  for (const side of ["existing","reference"]) {
    const proof = e[side];
    if (proof === null) { check(d[side] === null); continue; }
    const p = proof.response, member = r.roster[p.sku];
    check(p.sku === d[side] && member.model === p.model && member.band === cell.band &&
      p.need === cell.need && [p.question_node,p.criterion,p.evidence_id,p.point_node,p.quote,p.value_quote].every(text));
    if (side === "reference") check(p.value === cell.value && proof.fields.includes(e.field) &&
      d.fields[e.field].includes(p.sku) && e.strength.competitor_skus.includes(p.sku));
  }
  if (e.field !== null) check(e.strength.band === cell.band && digest(e.strength.evidence_sha256) &&
    e.strength.own_skus.every(s => r.roster[s].role === "own" && r.roster[s].band === cell.band) &&
    e.strength.competitor_skus.every(s => r.roster[s].role === "competitor" && r.roster[s].band === cell.band));
}

export function verifyPlan(data, args) {
  const p = identity(data, args), r = p.review, o = p.market_observation;
  const skus = Object.keys(r.roster), combined = new Set();
  check(o.channel === p.channel && digest(o.evidence_sha256) && o.current.expected_cells === skus.length &&
    o.current.observed_cells === skus.filter(s => r.roster[s].evidence_id !== null).length &&
    same(r.unpriced, skus.filter(s => !r.roster[s].band).sort()));
  if (!r.rules) check(!r.directions.length && !r.examples.length && !p.candidates.length);
  else check(text(r.band_basis) && p.weekly_edition.weeks.includes(p.price_period) &&
    r.rules.labels.length === r.rules.cuts.length + 1 && unique(r.rules.labels) &&
    (!p.selected_band || r.rules.labels.includes(p.selected_band)));
  for (const d of r.directions) verifyDecision(d, p, combined);
  check(unique(r.directions.map(d => JSON.stringify([d.cell.band,d.cell.need,d.cell.value]))) &&
    routes.every(key => r.totals[key] === r.directions.filter(d => d.action === key).length) &&
    same(r.combined_skus, [...combined].sort()) && r.combined.observed_cells === combined.size &&
    r.combined_sha256 === hash([...combined].map(s => r.roster[s].evidence_id).sort()));
  check(unique(r.examples.map(e => e.index)) && r.trials.length <= 3 && unique(r.trials) &&
    p.candidates.length === r.trials.length);
  for (const e of r.examples) verifyExample(e, r);
  for (const [i, candidate] of p.candidates.entries()) {
    const index = r.trials[i], e = r.examples.find(x => x.index === index);
    const ref = candidate.references[0], p = e.reference.response;
    check(r.directions[index].action !== "existing" && same(candidate.position, r.directions[index].cell) &&
      candidate.references.length === 1 && ref.sku === p.sku && ref.model === p.model &&
      candidate.market_field === e.field && candidate.competition.evidence_sha256 === e.strength.evidence_sha256 &&
      same(ref.question_nodes, [p.question_node]) && same(ref.evidence_ids, [p.evidence_id]) &&
      same(ref.tasks, e.reference.tasks) && same(ref.scenes, e.reference.scenes) &&
      same(ref.audiences, e.reference.people) && same(candidate.required, [p.standard]));
  }
  return true;
}
