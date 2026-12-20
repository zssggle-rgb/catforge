import { createHash } from "node:crypto";
import { isDeepStrictEqual as same } from "node:util";

function check(ok) {
  if (!ok) throw Error("迭代方案与本次机型、同档范围、条件或原题依据不一致，请重查。");
}

const text = x => typeof x === "string" && !!x.trim() && x.trim() !== "-";
const unique = xs => xs.every(text) && xs.length === new Set(xs).size;
const pathPart = key => String(key).replaceAll("~", "~0").replaceAll("/", "~1");

function signature(data, conditions) {
  const { scope, version, summary, iteration_plan, number_literals, report, provenance, follow_ups } = data;
  const seen = new Set();
  function canonical(v, path = "") {
    if (Array.isArray(v)) return "[" + v.map((x, i) => canonical(x, path + "/" + i)).join(",") + "]";
    if (!v || typeof v !== "object") {
      const key = path.slice("/2/iteration_plan".length);
      if (path.startsWith("/2/iteration_plan/") && Object.hasOwn(number_literals, key)) {
        const raw = number_literals[key];
        check(text(raw) && typeof v === "number" && JSON.parse(raw) === v);
        seen.add(key);
        return raw;
      }
      return JSON.stringify(v);
    }
    return "{" + Object.keys(v).sort().map(k => JSON.stringify(k) + ":" + canonical(v[k], path + "/" + pathPart(k))).join(",") + "}";
  }
  const query = { displayed_summary: null, channel: iteration_plan.channel, view: "iteration_plan", conditions };
  const wire = ["suggestions-v1", "IterationData", { scope, version, summary, iteration_plan, number_literals },
    query, report, follow_ups, provenance.evidence];
  check(createHash("sha256").update(canonical(wire)).digest("hex") === data.analysis_id &&
    Object.keys(number_literals).length === seen.size);
}

function verifySources(p, data, args) {
  const c = p.comparison, t = c.comparison;
  const own = c.own.definition.product, other = c.competitor.definition.product;
  const sources = ["PR-06/own", "CI-04/own", "CI-04/competitor", "CR-06"];
  if (args.conditions?.length && !p.in_group) sources.push("PR-06/competitor");
  check(same(Object.keys(p.source_analyses).sort(), sources.sort()) &&
    sources.every(key => /^[0-9a-f]{64}$/.test(p.source_analyses[key])) &&
    unique(Object.values(p.source_analyses)));
  check(p.method_version === "1.1" && p.question_id === "PI-02" && p.scope.category_code === "REFRIGERATOR" &&
    p.channel === args.channel && args.view === "iteration_plan" && same(p.source_methods,
      { "PR-06": "1.0", "CI-04": "1.0", "CR-06": "1.0" }));
  check(t.other_role === "competitor" && c.question_id === "CR-06" && c.method_version === "1.0" &&
    same(Object.keys(c.channels), [p.channel]) && t.editions.battlefield.version === p.benchmark_edition &&
    own.sku !== other.sku && own.node !== other.node);
  for (const part of [data, c, t, c.own.definition, c.own.demand, c.competitor.definition, c.competitor.demand])
    check(same(part.scope, p.scope) && part.version === p.version);
  for (const [product, side] of [[c.own, t.left], [c.competitor, t.right]]) {
    const { definition, demand } = product;
    check(definition.question_id === "PR-05" && demand.question_id === "CI-04" &&
      definition.method_version === "1.0" && demand.method_version === "1.0" &&
      same(definition.product, side.identity) && same(demand.product, side.identity));
    for (const x of [definition, demand])
      for (const [k, edition] of Object.entries(x.editions)) check(same(t.editions[k], edition));
    check(unique(demand.needs.map(n => n.node)) && unique(demand.needs.map(n => n.number)));
    for (const need of demand.needs) {
      const q = side.questions.find(x => x.question.node === need.node)?.question;
      check(q?.number === need.number && q.role === need.role && q.text === need.question);
      for (const criterion of need.criteria) {
        for (const r of criterion.responses) {
          if (!r.point || !r.quotes.length) continue;
          const point = definition.points[r.point.code];
          check(point?.node === r.point.node && point.name === r.point.name && r.quotes.length &&
            r.quotes.every(q => point.quotes.some(x => same(x, q))) &&
            q.paths.some(x => x.point === r.point.code && x.criterion === criterion.code &&
              x.position === criterion.position && x.standard === criterion.standard));
        }
      }
    }
  }
  check(["sku", "model", "node", "brand"].every(key => p.market[key] === own[key]));
  const ref = p.reference_scope;
  if (p.reference_state === "no_band_table") {
    check(!ref && !p.band_basis && !p.benchmark_week && p.benchmark_cohort === null && !p.market.band &&
      p.same_market_without_band === null && !p.capabilities.length && p.in_group === null);
    return [];
  }
  check(ref?.question_id === "MR-03" && ref.version === p.version && ref.channel === p.channel &&
    ref.band_basis === p.band_basis && text(ref.band_basis) && ref.price_period === p.benchmark_week &&
    c.weekly_edition?.version === ref.weekly_version && c.weekly_edition.weeks.includes(p.benchmark_week) &&
    unique(ref.members.map(m => m.sku)) && ref.members.every(m => m.market === p.market.market &&
      (!m.band || text(m.price_evidence))));
  if (p.market.market) {
    const target = ref.members.find(m => m.sku === own.sku);
    check(target?.node === own.node && target.model === own.model && target.band === p.market.band &&
      target.price_evidence === p.market.price_evidence);
  }
  check(p.same_market_without_band === ref.members.filter(x => !x.band).length);
  if (!p.market.band) {
    check(p.reference_state === "unassigned" && p.benchmark_cohort === null && p.in_group === null);
    return [];
  }
  const peers = ref.members.filter(m => m.band === p.market.band && m.sku !== own.sku);
  const peer = peers.find(x => x.sku === other.sku);
  check(p.reference_state === "grouped" && p.benchmark_cohort === peers.length && p.in_group === !!peer &&
    (!peer || peer.node === other.node && peer.model === other.model));
  return peers.map(x => x.sku);
}

function checks(p, expected, peers) {
  const peer = p.comparison.competitor.definition.product;
  check(p.obstacles.length === expected.length && (!p.reference_scope || p.capabilities.length === expected.length));
  for (const [i, row] of p.obstacles.entries()) {
    for (const item of [row.target, ...(row.competitor ? [row.competitor] : [])]) {
      check(same(item.condition, expected[i]) && (item.status === "unknown" || item.observations.length) &&
        item.observations.every(x => text(x.excerpt) && x.evidence_ids.length && x.evidence_ids.every(text)));
    }
    if (!p.reference_scope) continue;
    const cap = p.capabilities[i];
    check(same(cap.target, row.target) && same(peers, cap.peer_checks.map(x => x.sku)) &&
      cap.peer_checks.every(x => same(x.check.condition, expected[i])));
    const actual = cap.peer_checks.find(x => x.sku === peer.sku);
    if (actual) check(row.competitor_source === "peer" && same(row.competitor, actual.check));
    else check(row.competitor_source !== "peer");
    check(cap.passed + cap.failed + cap.unknown === peers.length);
    if (!p.market.band || cap.passed + cap.failed < Math.max(3, Math.ceil(peers.length / 2)) ||
        cap.passed === cap.failed || cap.target.status === "unknown") check(cap.benchmark === null);
  }
  if (p.reference_state !== "grouped")
    check(!p.order.length && !p.alignments.length && Object.values(p.actions).every(xs => !xs.length));
}

function verifyRows(data, p, conditions) {
  const { evidence } = data.provenance;
  const findings = data.report.findings;
  const paths = new Map(evidence.map(e => [e.evidence_id, e]));
  const order = p.order.filter(t => t.action !== "verify");
  const expected = ["market", ...p.obstacles.map((_, i) => "obstacles/" + i + "/target"),
    ...order.map(t => "actions/" + t.action + "/" + t.index), "actions"];
  check(findings.length === expected.length && unique(expected) && order.length === Object.values(p.actions).flat().length);
  for (const [i, row] of findings.entries()) {
    check(paths.get(row.evidence_refs[0])?.field_path === "/iteration_plan/" + expected[i] &&
      row.evidence_refs.every(id => paths.get(id)?.excerpt === row.detail));
  }
  check(same(findings.flatMap(row => row.evidence_refs), evidence.map(e => e.evidence_id)));
  for (const t of order) {
    const item = p.actions[t.action][t.index];
    check(item.action === t.action && item.evidence_ids.length && unique(item.evidence_ids) &&
      t.cited === item.evidence_ids.length && t.affected_questions === new Set(item.question_nodes).size);
    if (t.action === "improve") check(p.obstacles[item.condition_index].target.status === "fail");
    if (t.action === "add") check(p.obstacles[item.condition_index].verdict === "alternative" &&
      p.alignments.some(x => x.status === "trial" && x.comparison_row === item.comparison_row &&
        x.conditions.includes(item.condition_index) && same(x.question_nodes, item.question_nodes)));
  }
  check(data.follow_ups.length === 3 && data.follow_ups.every(x => x.evidence_refs.length &&
    x.evidence_refs.every(id => paths.has(id))));
  check(same(data.gaps, [...p.gaps, "机身尺寸不等于柜位净尺寸。安装预留、散热与开门空间须另核。",
    ...(p.obstacles.length && !conditions.length ? ["未指定上限，默认只核开门 90° 完整取出抽屉。"] : [])]));
}

export function verify(data, { args }) {
  const p = data.iteration_plan, peers = verifySources(p, data, args);
  const conditions = (args.conditions ?? []).map(c => c.maximum == null ? c : { ...c, maximum: String(c.maximum) });
  checks(p, conditions.length || !p.reference_scope ? conditions : [{ metric: "drawer_removal_90" }], peers);
  verifyRows(data, p, conditions);
  signature(data, conditions);
  return true;
}
