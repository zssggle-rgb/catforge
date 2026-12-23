import { createHash } from "node:crypto";
import { isDeepStrictEqual as equal } from "node:util";
import { monday, weekMs } from "./MR-05-verify.mjs";

const text = x => typeof x === "string" && !!x.trim();
const decimal = x => text(x) && /^-?\d+(?:\.\d+)?(?:E[+-]?\d+)?$/u.test(x) && Number.isFinite(Number(x));
const positive = x => decimal(x) && Number(x) > 0;

function check(ok) {
  if (!ok) throw Error("调价试算的对象、基线、价位或引用不符。");
}

// Mirror brief.Writer.finish on PriceData, excluding aliases just as the
// resolved PerformanceRequest does. No money or unit calculations in JS.
function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort()
    .map(key => JSON.stringify(key) + ":" + canonical(value[key])).join(",") + "}";
  return JSON.stringify(value);
}

function identity(data, args) {
  const fields = ["version", "scope", "weekly_edition", "summary", "status", "price_adjustment", "price_decision"];
  const payload = Object.fromEntries(fields.map(key => [key, data[key]]));
  const query = { displayed_summary: null, channel: args.channel, view: args.view, price_step_pct: args.price_step_pct ?? null };
  const raw = ["suggestions-v1", "PriceData", payload, query, data.report, data.follow_ups, data.provenance.evidence];
  check(createHash("sha256").update(canonical(raw)).digest("hex") === data.analysis_id);
}

function period(row, end) {
  check(row?.expected_weeks === 4 && Number.isFinite(end) && monday(row.last_week) === end &&
    monday(row.first_week) === end - 3 * weekMs && Array.isArray(row.evidence_ids) &&
    row.evidence_ids.every(text) && new Set(row.evidence_ids).size === row.evidence_ids.length &&
    row.evidence_ids.length <= 4);
  for (const [field, count] of [["units", row.reported_volume_weeks], ["revenue", row.reported_revenue_weeks]]) {
    check(Number.isInteger(count) && count >= 0 && count <= row.evidence_ids.length &&
      (count === 4 ? decimal(row[field]) && Number(row[field]) >= 0 : row[field] === null));
  }
  check((positive(row.units) && row.revenue !== null) ? decimal(row.average_cny) : row.average_cny === null);
}

function checkReferences(p, decision, args) {
  const end = monday(p.weekly_edition?.weeks.at(-1) ?? p.baseline?.last_week);
  if (p.baseline) {
    period(p.baseline, end);
    check(equal(p.baseline, p.observed_trend?.current));
  } else check(!p.observed_trend);
  const products = [p.product];
  for (const role of ["competitor", "sibling"]) {
    const member = p[role], window = p[role + "_baseline"];
    check(Boolean(args[role]) === Boolean(member));
    if (member) {
      products.push(member);
      period(window, end);
    } else check(window === null);
  }
  check(products.every(row => text(row?.sku) && text(row.model)) && new Set(products.map(row => row.sku)).size === products.length);
  const peer = !p.competitor ? "not_selected" : p.competitor_baseline.average_cny === null ? "no_average" :
    p.competitor_same_market ? "comparable" : "background";
  const sibling = !p.sibling ? "not_selected" : p.sibling_baseline.average_cny === null ? "no_average" : "observed";
  check((p.competitor ? typeof p.competitor_same_market === "boolean" : p.competitor_same_market === null) &&
    decision.competitor_status === peer && decision.sibling_status === sibling &&
    (peer === "comparable" && p.baseline?.average_cny != null ? decimal(decision.competitor_gap_cny) :
      decision.competitor_gap_cny === null));
  if (p.market_position) {
    const m = p.market_position;
    check(m.field === null && m.size.channel === args.channel && text(m.label) &&
      (m.revenue_rank === null || (m.revenue_rank > 0 && m.revenue_rank <= m.ranked_revenue_skus)));
  }
}

function pointers(p, decision) {
  const paths = new Map();
  const base = "/price_adjustment/baseline";
  const ready = positive(p.baseline?.units) && positive(p.baseline?.revenue);
  check(Array.isArray(decision.anchor_gaps) && (ready ? !decision.anchor_gaps.length : decision.anchor_gaps.length > 0));
  if (ready) paths.set("计算锚点", [base]);
  else paths.set("基线缺口", ["/price_decision/anchor_gaps", ...(p.baseline ? [base] : [])]);
  const options = p.price_options, trials = decision.thresholds;
  check(Array.isArray(options) && Array.isArray(trials) && (ready || !options.length) &&
    (p.status === "unavailable") === !options.length &&
    options.every(row => ["hold", "raise", "lower"].includes(row.action) && positive(row.test_price_cny) &&
      positive(row.revenue_neutral_units) && decimal(row.constant_volume_revenue_cny) && decimal(row.required_units_change_pct)) &&
    new Set(options.map(row => row.action)).size === options.length);
  const hold = options.findIndex(row => row.action === "hold");
  check(!options.length || hold >= 0);
  if (hold >= 0) {
    const h = options[hold];
    check(h.revenue_neutral_units === p.baseline.units && h.constant_volume_revenue_cny === p.baseline.revenue &&
      h.test_price_cny === p.baseline.average_cny);
    paths.set("维持对照", ["/price_adjustment/price_options/" + hold, base]);
  }
  check(trials.length === options.length - Number(hold >= 0));
  for (const [action, label] of [["raise", "上调试算"], ["lower", "下调试算"]]) {
    const i = options.findIndex(row => row.action === action), j = trials.findIndex(row => row.action === action);
    if (i < 0) {
      check(j < 0);
      if (ready) paths.set(label, ["/price_adjustment/step_pct", "/price_adjustment/price_options", base]);
      continue;
    }
    const trial = trials[j], option = options[i];
    check(trial && [trial.units_delta, trial.constant_volume_delta_cny, trial.one_less_revenue_cny,
      trial.threshold_revenue_cny].every(decimal) && /^\d+$/u.test(option.revenue_neutral_units) &&
      (action === "lower" ? Number(option.delta_cny) < 0 : Number(option.delta_cny) > 0));
    const observed = decision.sibling_status === "observed";
    check(observed ? ["unchanged", "was_equal", "now_equal", "reversed"].includes(trial.sibling_order) &&
      option.sibling_price_order_changes === (trial.sibling_order !== "unchanged") :
      trial.sibling_order === "not_checked" && option.sibling_price_order_changes === null);
    paths.set(label, ["/price_adjustment/price_options/" + i, "/price_decision/thresholds/" + j, base,
      "/price_adjustment/step_pct", "/price_decision/default_step",
      ...(observed ? ["/price_adjustment/sibling", "/price_adjustment/sibling_baseline"] : []),
      ...(action === "lower" && p.operating_watch ? ["/price_adjustment/operating_watch"] : [])]);
  }
  const refs = ["/price_decision/competitor_status", "/price_decision/sibling_status"];
  if (p.competitor) {
    refs.push("/price_adjustment/competitor", "/price_adjustment/competitor_baseline");
    if (decision.competitor_status !== "no_average") refs.push("/price_adjustment/competitor_same_market");
    if (decision.competitor_gap_cny !== null) refs.push("/price_decision/competitor_gap_cny", base);
  }
  if (p.sibling) refs.push("/price_adjustment/sibling", "/price_adjustment/sibling_baseline");
  paths.set("同门与竞品", refs);
  paths.set("试行与撤回", ["/price_adjustment/apply_checks", "/price_adjustment/rollback_checks", "/price_adjustment/review_after_weeks"]);
  if (p.market_position?.revenue_rank) paths.set("本款市场位置", ["/price_adjustment/market_position"]);
  return paths;
}

export function verify(data, { args }) {
  const p = data.price_adjustment, decision = data.price_decision;
  check(args.view === "price_adjustment" && args.lookup === "model" && p?.question_id === "PS-01" &&
    p.method_version === "1.0" && decision?.method_version === "1.0" && decision.goal === "hold_revenue" &&
    p.version === data.version && equal(p.scope, data.scope) && equal(p.weekly_edition, data.weekly_edition) &&
    p.channel === args.channel && p.step_pct === (args.price_step_pct ?? "5") &&
    decision.default_step === (args.price_step_pct == null) && p.status === data.status &&
    p.review_after_weeks === 4 && p.apply_checks?.length && p.rollback_checks?.length && equal(data.gaps, p.gaps));
  checkReferences(p, decision, args);
  if (p.operating_watch) {
    const w = p.operating_watch;
    check(!p.competitor && w.version === p.version && w.sku === p.product.sku && w.channels.length === 1 &&
      w.channels[0].channel === p.channel && equal(w.channels[0].subject, p.observed_trend));
  }
  const expected = pointers(p, decision);
  const evidence = new Map(data.provenance.evidence.map(row => [row.evidence_id, row]));
  for (const finding of data.report.findings) {
    const paths = expected.get(finding.label);
    check(paths && paths.length === finding.evidence_refs.length);
    for (const [index, id] of finding.evidence_refs.entries()) {
      const item = evidence.get(id);
      check(item?.field_path === paths[index] && item.source === finding.label && item.excerpt === finding.detail);
      evidence.delete(id);
    }
    expected.delete(finding.label);
  }
  check(!expected.size && !evidence.size);
  identity(data, args);
  return true;
}
