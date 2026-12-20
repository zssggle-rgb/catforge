import {createHash} from "node:crypto";
import {isDeepStrictEqual as equal} from "node:util";
import {verifyParticipants} from "../study-participants.mjs";
import {monday} from "./CI-03-verify.mjs";

function check(ok) {
  if (!ok) throw Error("促销名单、成交基线、优惠分摊、整台门槛或引用不符。");
}

function evidence(data, selection) {
  const refs = new Map(data.provenance.evidence.map(e => [e.evidence_id, e]));
  const rows = data.report.findings;
  const paths = (row,label,expected) => {
    const records = row.evidence_refs.map(ref => refs.get(ref));
    check(row.label === label && records.every(e => e.source === label && e.excerpt === row.detail) &&
      equal(records.map(e => e.field_path), expected));
  };
  const answer = (question, row) => check(question.answer === row.detail &&
    equal(question.evidence_refs, row.evidence_refs));
  const questions = data.follow_ups;
  check(questions.length === 3 && refs.size === data.provenance.evidence.length);
  if (selection) {
    const members = "/promotion_selection/members";
    paths(rows[0],"试销优先项",["/promotion_selection/candidate_skus", members]);
    paths(rows[1],"反例与待核",["/promotion_selection/excluded_skus", members]);
    paths(rows[2],"谁承担补贴",["/promotion_selection/limitations"]);
    const reasons = new Set(selection.members.map(m => m.reason));
    reasons.delete("volume_test");
    check(rows.length === (reasons.size > 3 ? 4 : 3));
    if (rows.length > 3) paths(rows[3],"其他未选原因",[members]);
    check(selection.limitations.length >= 2 && equal(data.gaps, selection.limitations));
    questions.forEach((q,i) => answer(q,rows[i]));
  } else {
    const plan = data.promotion_plan, items = "/promotion_review/items";
    check(plan.items.length + 2 === rows.length && plan.schedule.length >= 4 && plan.metrics.length >= 3);
    paths(rows[0],"投入与停止条件",["/promotion_review/budget","/promotion_plan/brief","/promotion_plan/schedule",items]);
    for (const [i,item] of plan.items.entries()) {
      paths(rows[i+1],"常态与促销",["/promotion_plan/items/" + i, items + "/" + i, "/promotion_plan/brief"]);
      check(rows[i+1].detail.includes(item.model));
    }
    paths(rows.at(-1),"试行与观察",["/promotion_plan/schedule","/promotion_plan/metrics"]);
    for (const q of questions.slice(0,2)) {
      check(equal(q.evidence_refs.map(id => refs.get(id).field_path), ["/promotion_plan/items",items]));
    }
    answer(questions[2], rows[0]);
    const gaps = plan.items.flatMap(item => item.gaps.map(gap => item.model + " 的" + gap));
    gaps.push(...plan.gaps, "只扣常态之外新增的优惠，按单台、每台全额核销试算。未声明的出资待核，券名不代表承担方。");
    if (plan.brief.objective !== "volume") gaps.push("保额门槛不能证明获客或库存消化效果。需独立核新客、流量、库存与账龄。");
    check(equal(data.gaps,[...new Set(gaps)]));
  }
}

export function verify(data, ctx) {
  const {args,participants:auth} = ctx;
  const selection = args.promotion_selection && data.promotion_selection;
  const report = selection || data.promotion_plan;
  check(args.view === "promotion_plan" && args.weeks === 4 && args.version === auth.version &&
    equal(args,auth.request) && report.method_version === "1.0" &&
    equal(report.scope, data.scope) && equal(report.weekly_edition,data.weekly_edition) &&
    data.status === (selection ? "screened" : report.status));
  verifyParticipants({question:"PS-02", args, models:ctx.models, tool:"get_market_size", study:{ctx}},data);
  windows(report,auth);
  if (selection) screen(selection,auth);
  else review(report,data.promotion_review);
  evidence(data,selection);
  identity(data,args);
  return true;
}

const compare = (a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b));
const unique = list => list.length === new Set(list).size;
const sum = list => list.length ? list.reduce((a,b) => a + b) : null;
const known = list => sum(list.filter(v => v !== null));
const total = list => list.includes(null) ? null : sum(list);
const mean = (q,r) => q && r !== null ? (200n*r + q) / (2n*q) : null;
const threshold = (r,h) => r && h ? (r + h - 1n) / h : null;

function fixed(value, digits = 4, signed = false) {
  if (value === null) return null;
  const parts = typeof value === "string" && /^(-?)(\d{1,48})(?:\.(\d+))?$/u.exec(value);
  check(parts && (signed || !parts[1]) && !/[1-9]/u.test(parts[3]?.slice(digits) ?? ""));
  return BigInt(parts[1] + parts[2] + (parts[3] ?? "").slice(0, digits).padEnd(digits, "0"));
}
const cents = value => fixed(value, 2);
const count = value => fixed(value, 0);

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (!value || typeof value !== "object") return JSON.stringify(value);
  return "{" + Object.keys(value).sort(compare).map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
}

// Writer.finish excludes session/version. The authorized request, roster and
// version are checked independently before reconstructing the original hash.
function identity(data, args) {
  const {version, scope, weekly_edition, summary, status, promotion_plan, promotion_review, promotion_selection} = data;
  const payload = {version, scope, weekly_edition, summary, status, ...(args.promotion_selection ?
    {promotion_selection} : {promotion_plan, promotion_review})};
  const query = {category_code: args.category_code, channel: args.channel, view:"promotion_plan",
    displayed_summary:null, market:null, fields:[], operation:"intersection", coverage:"all", week:null,
    weeks:4, compare_week:null, dimension:"market", offset:0, limit:5, brand:null,
    ...(args.promotion_selection ? {promotion_selection:args.promotion_selection} : {promotion_brief:promotion_plan.brief})};
  const original = ["suggestions-v1", "PromotionData", payload, query, data.report, data.follow_ups, data.provenance.evidence];
  check(data.schema_version === "1.2" && !data.reply && data.generation === "rules" &&
    data.analysis_id === createHash("sha256").update(canonical(original)).digest("hex"));
}

function windows(report, auth) {
  const list = report.weekly_edition.weeks, labels = new Map(list.map(w => [monday(w), w]));
  check(labels.size >= 4 && labels.size === list.length && !labels.has(NaN));
  const end = Math.max(...labels.keys());
  const window = offset => Array.from({length:4}, (_, i) => labels.get(end - (offset + 3 - i) * 604800000));
  const current = window(0), prior = window(4), previous = prior.every(Boolean) ? prior : [];
  check(current.every(Boolean) && equal(auth.weeks, current) && equal(report.portfolio_windows, {current, previous}));
}

function period(rows, weeks, totals, price) {
  const lines = rows.filter(o => weeks.includes(o.week));
  const values = key => lines.filter(o => o[key] !== null).map(o => fixed(o[key]));
  const units = values("quantity"), amounts = values("amount");
  const q = sum(units), r = sum(amounts), full = units.length === 4 && amounts.length === 4;
  check(totals.expected_cells === weeks.length && totals.observed_cells === lines.length &&
    totals.observed_skus === Number(!!lines.length) && totals.units_cells === units.length &&
    totals.revenue_cells === amounts.length && fixed(totals.units) === q && fixed(totals.revenue) === r &&
    cents(price) === (full ? mean(q,r) : null));
  return {q,r,full};
}

function reason(now, prior, goal) {
  if (!now.full) return "current_incomplete";
  if (!now.q) return "zero_units";
  if (!now.r) return "zero_revenue";
  if (!prior.full) return "previous_incomplete";
  if (!prior.q || !prior.r) return "zero_base";
  if (goal !== "volume") return goal + "_check";
  if (now.q >= prior.q) return now.q === prior.q ? "flat" : "gain";
  return now.r * prior.q < prior.r * now.q ? "price_already_lower" : "volume_test";
}

function screen(input, auth) {
  const roster = new Map(auth.roster.map(m => [m.sku, m]));
  check(roster.size && roster.size === auth.roster.length && roster.size === input.members.length);
  const {current, previous} = input.portfolio_windows;
  const priority = {volume_test:0, price_already_lower:1, gain:2, inventory_check:3, traffic_check:3};
  const candidates = [], excluded = [];
  let last;
  for (const m of input.members) {
    const {sku, observations:rows, contribution:p} = m;
    check(roster.get(sku)?.model === m.model && roster.get(sku).brand === m.brand && roster.delete(sku) &&
      p.sku === sku && rows.every(r => r.sku === sku && r.channel === input.channel && r.source && r.evidence_id &&
        (current.includes(r.week) || previous.includes(r.week))) && unique(rows.map(r => r.week)) &&
      unique(p.evidence_ids) && equal(p.evidence_ids, rows.map(r => r.evidence_id)));
    const now = period(rows, current, p.current, m.current_price_cny);
    const prior = period(rows, previous, p.previous, m.previous_price_cny);
    const change = p.matched_change, matched = now.full && prior.full;
    const delta = matched ? now.q - prior.q : 0n;
    check(m.reason === reason(now, prior, input.objective));
    if (matched) check(fixed(change.current_units) === now.q && fixed(change.current_revenue) === now.r &&
      fixed(change.previous_units) === prior.q && fixed(change.previous_revenue) === prior.r &&
      fixed(change.units_delta,4,true) === delta && fixed(change.revenue_delta,4,true) === now.r - prior.r);
    else check(change === null);
    const rank = [priority[m.reason] ?? 4, delta < 0n ? delta : -delta, -(now.r ?? 0n), sku];
    if (last) {
      const index = rank.findIndex((value,i) => value !== last[i]);
      check(index === 3 ? compare(last[3],sku) < 0 : last[index] < rank[index]);
    }
    last = rank;
    (m.reason === "volume_test" ? candidates : excluded).push(sku);
  }
  check(!roster.size && equal(candidates, input.candidate_skus) && equal(excluded, input.excluded_skus));
}

function reference(item, weeks) {
  const base = item.baseline.baseline, p = item.portfolio_sku, t = p.current;
  const q = fixed(base.units), r = fixed(base.revenue);
  check(t.expected_cells === 4 && t.units_cells === base.reported_volume_weeks &&
    t.revenue_cells === base.reported_revenue_weeks &&
    q === (t.units_cells === 4 ? fixed(t.units) : null) && r === (t.revenue_cells === 4 ? fixed(t.revenue) : null) &&
    cents(base.average_cny) === mean(q,r) && unique(base.evidence_ids) && base.evidence_ids.length === t.observed_cells &&
    base.evidence_ids.every(id => p.evidence_ids.includes(id)));
  const ref = q && r ? (r * weeks + 200n) / 400n || null : null;
  check(cents(item.revenue_reference_cny) === ref);
  // 4-place units × weeks / 4 is exact at 6 decimal places.
  return {ref, units:ref ? q * weeks * 25n : null};
}

function order(h, t, before, after, sibling) {
  if (!sibling) return "not_requested";
  if ([h,t,before,after].includes(null)) return "unknown";
  if (h === before) return "was_equal";
  if (t === after) return "tied";
  return (h > before) !== (t > after) ? "reversed" : "unchanged";
}

function funding(term, split, index) {
  const shares = ["seller_cny", "platform_cny", "brand_cny", "other_cny"];
  const residual = cents(term.amount_cny) - (known(shares.map(k => cents(term[k]))) ?? 0n);
  check(split.index === index && residual >= 0n && ["amount_cny", ...shares].every(k => term[k] === split[k]) &&
    cents(split.unassigned_cny) === residual);
  return cents(term.seller_cny);
}

function variant(v, expected, indexes, basis) {
  const {offer, ref, units, budget, before, after} = basis;
  check(v.mode === expected && v.splits.length === indexes.length);
  const sellers = indexes.map((index,i) => funding(offer.discounts[index], v.splits[i], index));
  const h = cents(offer.regular_hand_price_cny);
  const discount = sum(indexes.map(i => cents(offer.discounts[i].amount_cny)));
  const t = h && discount ? h - discount : null;
  const n = threshold(ref,t), fee = total(sellers), paid = known(sellers);
  const cost = n !== null && fee !== null ? n * fee : null;
  const part = n !== null && paid !== null ? n * paid : null;
  const cap = budget !== null && fee ? budget / fee : null;
  check((t === null || t > 0n) && cents(v.hand_cny) === t && count(v.neutral_units) === n &&
    fixed(v.units_delta,6,true) === (n ? n * 1000000n - units : null) &&
    cents(v.seller_per_unit_cny) === fee && cents(v.seller_at_neutral_cny) === cost &&
    cents(v.known_seller_cny) === part && count(v.redemption_limit) === cap &&
    v.sibling_order === order(h,t,before,after,offer.sibling));
  return {t,n,cost,part};
}

function trial(item, row, items, brief) {
  const {offer} = item, sibling = items.get(offer.sibling);
  const {ref, units} = reference(item, BigInt(brief.duration_weeks));
  const observed = item.baseline.sibling_baseline;
  if (observed) check(cents(observed.average_cny) === mean(fixed(observed.units),fixed(observed.revenue)));
  if (sibling) check(equal(sibling.baseline.baseline, observed));
  const avg = observed ? cents(observed.average_cny) || null : null;
  const before = sibling ? cents(sibling.offer.regular_hand_price_cny) : avg;
  const after = sibling ? cents(sibling.promotional_hand_price_cny) : avg;
  const h = cents(offer.regular_hand_price_cny);
  const budget = items.size === 1 ? cents(brief.seller_budget_cny) : null;
  check(row.sibling_basis === (sibling ? "both_participate" : offer.sibling ? "observed" : "not_requested") &&
    cents(row.sibling_regular_cny) === before && cents(row.sibling_hand_cny) === after &&
    fixed(row.baseline_units,6) === units && count(row.regular_neutral_units) === threshold(ref,h));
  const indexes = offer.discounts.map((_,i) => i);
  const separate = indexes.length > 1 && offer.can_stack !== true;
  const mode = separate ? offer.can_stack === false ? "exclusive" : "unconfirmed" :
    ["pending", "single"][indexes.length] ?? "stacked";
  check(row.variants.length === (separate ? indexes.length : 1));
  const result = row.variants.map((v,i) => variant(v,mode,separate ? [i] : indexes,
    {offer,ref,units,budget,before,after}));
  const {t,n,cost,part} = separate ? {t:null,n:null,cost:null,part:null} : result[0];
  const state = order(h,t,before,after,offer.sibling);
  const changed = ["unknown","not_requested"].includes(state) ? null :
    state === "was_equal" ? t !== after : state !== "unchanged";
  check(cents(item.promotional_hand_price_cny) === t && count(item.revenue_neutral_units) === n &&
    cents(item.seller_outlay_at_neutral_cny) === cost && item.sibling_price_order_changes === changed);
  return {cost,part,separate};
}

function review(plan, report) {
  const {brief} = plan, {budget} = report;
  check(equal(plan.source_methods, {"BA-04":"1.0", "PS-01":"1.0"}) && report.items.length === plan.items.length);
  const items = new Map(plan.items.map(m => [m.offer.sku,m]));
  const rows = plan.items.map((item,i) => trial(item, report.items[i], items, brief));
  const limit = cents(brief.seller_budget_cny);
  const cost = total(rows.map(r => r.cost)), part = known(rows.map(r => r.part));
  const balance = cost !== null && limit !== null ? limit - cost : null;
  const status = limit === null ? "not_declared" : balance !== null && balance < 0n ? "over" :
    part !== null && part > limit ? "known_over" : rows.some(r => r.separate) ? "choose_offer" :
    cost === null ? "incomplete" : "within";
  check(cents(plan.total_seller_outlay_at_neutral_cny) === cost &&
    plan.within_declared_budget === (balance === null ? null : balance >= 0n) &&
    cents(budget.budget_cny) === limit && cents(budget.required_cny) === cost &&
    cents(budget.known_seller_cny) === part && fixed(budget.balance_cny,2,true) === balance && budget.status === status &&
    plan.status === (brief.objective && status === "within" && plan.items.every(r => !r.gaps.length) ? "draft" : "partial"));
}
