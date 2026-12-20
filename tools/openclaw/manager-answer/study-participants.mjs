import { isDeepStrictEqual as equal } from "node:util";
import { modelText, requireInput } from "./study-kit.mjs";
import { matchesMemberKey } from "./studies/BA-04-verify.mjs";

// Local scheduling contract, never an MCP argument. Only the trusted selector
// may supply this independent snapshot after authorized own lookup / same-version
// reread. An adapter, the prompt and the result under test cannot grant access.
/**
 * @typedef {{sku:string, brand:string, model:string, role:"own", requested:string}} Pick
 * @typedef {{question:string, scope:object, version:string, weekly_version:string,
 *   request:object, members:Pick[], remove_skus?:[string],
 *   roster?:{sku:string, brand:string|null, model:string, market?:string|null, member_sha256?:string}[],
 *   weeks?:string[], windows?:{current:string[],previous:string[]}}} Participants
 * request retains confirmed filters and terms before category/version injection.
 * remove_skus is the local single-removal selection from a full PI-03 report.
 * Joint removal uses request.portfolio_trial: {remove_skus:string[]} exclusively.
 * PS-02 selection uses request.promotion_selection: {brand:string,
 *   objective:"traffic"|"inventory"|"volume"} and has no picked members.
 * Its independent BA-04 roster is used only to verify the full partition.
 */
const views = { "PS-02": "promotion_plan", "PS-03": "pricing_ladder", "PI-03": "portfolio_plan" };
const special = ["promotion_selection", "promotion_brief", "pricing_trial", "portfolio_trial"];
const objectives = ["traffic", "inventory", "volume"];
const text = x => typeof x === "string" && !!x.trim() && x.trim() !== "-";
const clean = x => modelText(x).replace(/\s+/gu, "");
const unique = values => new Set(values).size === values.length;

function sameSet(a, b) {
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
  const remaining = new Set(a);
  return remaining.size === a.length && b.every(x => remaining.delete(x)) && !remaining.size;
}

function check(ok) {
  if (!ok) throw Error("inconsistent study participants");
}

function fields(row, allowed) {
  check(row && Object.getPrototypeOf(row) === Object.prototype &&
    Object.keys(row).every(key => allowed.includes(key)));
}

function matches(pick, category) {
  const name = clean(pick.requested), brand = clean(pick.brand), full = clean(pick.model);
  if (name === full || name === brand + full) return true;
  const capacity = name.startsWith(brand) && name.slice(brand.length).match(/^([1-9]\d{1,3})(?:L|升)?(?:冰箱)?$/u);
  return category === "REFRIGERATOR" && capacity && full.match(/^[A-Z]+-(\d+)/u)?.[1] === capacity[1];
}

function product(pick, row) {
  check(pick && row && pick.sku === row.sku && pick.model === row.model && pick.brand === row.brand);
}

// Mirror promotion_plan.py Money and Pydantic defaults without treating null
// as zero or converting decimal strings to binary floating point.
function cents(value, positive = false) {
  if (value == null && !positive) return null;
  check(text(value) || (typeof value === "number" && Number.isFinite(value) && value <= Number.MAX_SAFE_INTEGER / 100));
  const parts = String(value).match(/^(\d{1,14})(?:\.(\d{1,2})0*)?$/u);
  check(parts);
  const result = BigInt(parts[1] + (parts[2] ?? "").padEnd(2, "0"));
  check(!positive || result > 0n);
  return result;
}

function discount(item) {
  fields(item, ["mechanism", "amount_cny", "seller_cny", "platform_cny", "brand_cny", "other_cny", "condition"]);
  const { mechanism, condition = null } = item;
  const amount = cents(item.amount_cny, true), seller = cents(item.seller_cny);
  const platform = cents(item.platform_cny), brand = cents(item.brand_cny), other = cents(item.other_cny);
  check(["direct_rebate", "shop_coupon", "platform_coupon"].includes(mechanism) &&
    (condition === null || text(condition)) &&
    [seller, platform, brand, other].reduce((sum, value) => sum + (value ?? 0n), 0n) <= amount);
  return { mechanism, amount, seller, platform, brand, other, condition };
}

function offer(row) {
  fields(row, ["sku", "sibling", "page_price_cny", "regular_hand_price_cny", "discounts", "can_stack"]);
  const { sku, sibling = null, discounts = [], can_stack = null } = row;
  check(text(sku) && sku.length <= 256 && (sibling === null || (text(sibling) && sibling.length <= 256 && sibling !== sku)) &&
    [null, true, false].includes(can_stack) && Array.isArray(discounts) && discounts.length <= 3 &&
    unique(discounts.map(d => d.mechanism)));
  const page = cents(row.page_price_cny), hand = cents(row.regular_hand_price_cny);
  check(page !== 0n && hand !== 0n && (page === null || hand === null || hand <= page));
  return { sku, sibling, page, hand, can_stack, discounts: discounts.map(discount) };
}

function brief(input) {
  fields(input, ["objective", "duration_weeks", "seller_budget_cny", "items"]);
  const { objective = null, duration_weeks = 1, items } = input;
  check((objective === null || objectives.includes(objective)) && [1, 2, 3, 4].includes(duration_weeks) &&
    Array.isArray(items) && items.length >= 1 && items.length <= 5 && unique(items.map(row => row.sku)));
  return { objective, duration_weeks, budget: cents(input.seller_budget_cny), items: items.map(offer) };
}

// Proposed PS-03 fields, not enabled by this module. Money is decimal CNY.
// An upstream source must already have been reread by the trusted selector
// with these exact conditions. Manual prices are hypotheses only.
/**
 * @typedef {{kind:"hypothesis"} | {kind:"PS-01"|"PS-02", analysis_id:string,
 *   version:string, weekly_version:string, channel:string, sku:string, weeks:string[]}} PriceSource
 * @typedef {{kind:"amount"|"discount"|"reduction", value:string, condition:string}} PriceTerm
 * @typedef {{role:"lower"|"upper", sku:string, brand:string, model:string, channel:string,
 *   basis_cny:string, source:PriceSource, valid_from:string, valid_until:string,
 *   can_stack:boolean|null, candidate_cny?:string, discounts?:PriceTerm[]}} PriceItem
 * pricing_trial: {items:PriceItem[]}. Either a price or explicit terms, never both.
 */
function date(value) {
  return text(value) && /^\d{4}-\d\d-\d\d$/u.test(value) && Number.isFinite(Date.parse(value)) &&
    new Date(value).toISOString().startsWith(value);
}

// retail.monday accepts YYWww and 20YYWww. ISO week one contains January 4,
// and each week's Thursday must still be in that ISO year (including W53).
const day = 86400000;
function monday(label) {
  const parts = text(label) && label.match(/^(?:20)?(\d\d)W(\d\d)$/u);
  check(parts);
  const year = 2000 + Number(parts[1]);
  const fourth = Date.UTC(year, 0, 4);
  const start = fourth - ((new Date(fourth).getUTCDay() + 6) % 7) * day;
  const value = start + (Number(parts[2]) - 1) * 7 * day;
  check(new Date(value + 3 * day).getUTCFullYear() === year);
  return value;
}

function fourWeeks(weeks) {
  check(Array.isArray(weeks) && weeks.length === 4);
  const first = monday(weeks[0]);
  for (const [index, label] of weeks.entries()) check(monday(label) === first + index * 7 * day);
}

function priceItem(row, auth) {
  fields(row, ["role", "sku", "brand", "model", "channel", "basis_cny", "source", "valid_from",
    "valid_until", "can_stack", "candidate_cny", "discounts"]);
  const { source, discounts } = row;
  check(["lower", "upper"].includes(row.role) && row.channel === auth.request.channel &&
    date(row.valid_from) && date(row.valid_until) && row.valid_from <= row.valid_until &&
    [true, false, null].includes(row.can_stack) && ("candidate_cny" in row) !== ("discounts" in row));
  check(text(row.basis_cny));
  cents(row.basis_cny, true);
  if (source?.kind === "hypothesis") fields(source, ["kind"]);
  else {
    fields(source, ["kind", "analysis_id", "version", "weekly_version", "channel", "sku", "weeks"]);
    check(["PS-01", "PS-02"].includes(source.kind) && text(source.analysis_id) &&
      source.version === auth.version && source.weekly_version === auth.weekly_version &&
      source.channel === row.channel && source.sku === row.sku);
    fourWeeks(source.weeks);
  }
  if ("candidate_cny" in row) {
    check(text(row.candidate_cny));
    cents(row.candidate_cny, true);
  } else {
    // Exclusive or uncertain combinations require separate scenarios.
    check(Array.isArray(discounts) && discounts.length > 0 && (discounts.length === 1 || row.can_stack === true));
    for (const term of discounts) {
      fields(term, ["kind", "value", "condition"]);
      check(text(term.condition) && text(term.value));
      if (term.kind === "amount") cents(term.value, true);
      else check(["discount", "reduction"].includes(term.kind) && /^0\.\d*[1-9]\d*$/u.test(term.value));
    }
  }
}

function participants(question, args, ctx) {
  const options = special.filter(k => Object.hasOwn(args, k));
  if (!Object.hasOwn(views, question)) {
    check(!options.length && !Object.values(views).includes(args.view) && !ctx?.participants);
    return;
  }
  const { models, participants: auth } = ctx;
  check((!ctx.question || ctx.question === question) && (!ctx.tool || ctx.tool === "get_market_size") &&
    args.view === views[question] && options.length <= 1 && Array.isArray(models) &&
    !["sku", "own", "competitor", "sibling", "lookup", "participants", "remove_skus"].some(k => k in args));
  requireInput(text(args.channel) && (!ctx.channel || ctx.channel === args.channel) &&
    (!ctx.channels || sameSet(ctx.channels, [args.channel, args.compare_channel].filter(text))),
    "请确认本次查询的主渠道和对照渠道。");
  const category = args.category_code ?? ctx.category;
  requireInput(text(category), "请确认本次研究的品类。");
  check((!ctx.category || ctx.category === category) && !args.offset && !args.fields?.length &&
    (!args.coverage || args.coverage === "all") && (!args.dimension || args.dimension === "market") &&
    (!("compare_channel" in args) || (question === "PS-03" && text(args.compare_channel) &&
      args.compare_channel !== args.channel)));
  const [option] = options;
  if (question === "PS-02") {
    check(!("brand" in args) && ["promotion_selection", "promotion_brief"].includes(option) &&
      !args.market && !args.week && !args.compare_week && [1, 4].includes(args.weeks ?? 1));
    if (option === "promotion_selection") {
      requireInput(!models.length, "请先核对已点名的参加款及对照款，不能改为全体选款。");
      fields(args.promotion_selection, ["brand", "objective"]);
      requireInput(text(args.promotion_selection.brand) && objectives.includes(args.promotion_selection.objective),
        "请明确选款品牌与促销目标。");
    }
  } else if (question === "PS-03") {
    check((!option || option === "pricing_trial") && category === "REFRIGERATOR" && (args.weeks ?? 1) === 1 &&
      !args.market && !args.compare_week);
  } else check(!option || option === "portfolio_trial");

  if (!models.length && !option && !auth) return new Map();
  requireInput(auth && auth.question === question && Array.isArray(auth.members) &&
    text(auth.version) && text(auth.weekly_version) && auth.scope?.category_code === category &&
    ["snapshot", "instance", "source_id", "project_id", "fact_manifest_hash"].every(k => text(auth.scope[k])),
    "请先在本次授权范围内核实选款和版本。");
  const pinned = input => ({ category_code: category, version: auth.version, ...input });
  check(auth.request && equal(pinned(args), pinned(auth.request)) &&
    (!("version" in args) || args.version === auth.version) &&
    (!("remove_skus" in auth) || (question === "PI-03" && !option && auth.remove_skus?.length === 1)));
  const picks = new Map();
  for (const pick of auth.members) {
    requireInput(pick?.role === "own" && [pick.sku, pick.brand, pick.model, pick.requested].every(text) &&
      !picks.has(pick.sku) && matches(pick, category) && (!args.brand || args.brand === pick.brand),
      "请核对授权本品的品牌、完整型号及角色。");
    picks.set(pick.sku, pick);
  }
  requireInput(sameSet(models, auth.members.map(p => p.requested)) && unique(auth.members.map(p => clean(p.model))),
    "请逐一确认点名的完整型号，不能重复或遗漏。");
  const skus = [...picks.keys()];
  if (option === "promotion_selection") {
    requireInput(Array.isArray(auth.roster) && auth.roster.length && auth.roster.every(row =>
      text(row?.sku) && text(row.model) && row.brand === args.promotion_selection.brand) &&
      unique(auth.roster.map(row => row.sku)), "请核对本次选款品牌在授权本品中的完整名单。");
    fourWeeks(auth.weeks);
  } else if (option === "promotion_brief") {
    const rows = brief(args.promotion_brief).items;
    const involved = rows.flatMap(row => row.sibling === null ? [row.sku] : [row.sku, row.sibling]);
    check(sameSet(skus, [...new Set(involved)]));
  } else if (option === "pricing_trial") {
    fields(args.pricing_trial, ["items"]);
    const { items } = args.pricing_trial;
    check(Array.isArray(items) && items.length && unique(items.map(row => row.role)) && unique(items.map(row => row.sku)));
    for (const row of items) {
      product(picks.get(row.sku), row);
      priceItem(row, auth);
    }
  } else if (option === "portfolio_trial") {
    fields(args.portfolio_trial, ["remove_skus"]);
    check(skus.length >= 2 && sameSet(skus, args.portfolio_trial.remove_skus));
  } else if (auth.remove_skus) check(sameSet(skus, auth.remove_skus));
  if (question === "PI-03" && (option || auth.remove_skus)) {
    check(args.weeks === 4 && Array.isArray(auth.roster) && auth.roster.length &&
      unique(auth.roster.map(m => m.sku)) && equal(auth.windows?.current, auth.weeks) &&
      Array.isArray(auth.windows?.previous));
    fourWeeks(auth.weeks);
  }
  return picks;
}

/** @param {{models:string[], participants?:Participants}} ctx */
export function checkParticipants(question, args, ctx) {
  if (participants(question, args, ctx)) return true;
}

function checkPeriod(period, weeks) {
  check(period?.expected_weeks === 4 && period.first_week === weeks[0] && period.last_week === weeks[3]);
}

function promotion(plan, args, picks, auth) {
  if (auth?.weeks) check(Array.isArray(plan.weekly_edition.weeks) &&
    equal(auth.weeks, plan.weekly_edition.weeks.slice(-4)));
  if (args.promotion_selection) {
    // The returned candidates and exclusions must exhaust an independent list.
    // This set never authorizes an offer in another request.
    const { brand, objective } = args.promotion_selection;
    const { members, candidate_skus, excluded_skus } = plan;
    const roster = new Map(auth.roster.map(row => [row.sku, row.model]));
    check(plan.brand === brand && plan.objective === objective && Array.isArray(members) &&
      Array.isArray(candidate_skus) && Array.isArray(excluded_skus) &&
      members.length === roster.size && members.every(m => m.role === "own" && m.brand === brand &&
        text(m.model) && roster.get(m.sku) === m.model) &&
      sameSet(members.map(m => m.sku), [...candidate_skus, ...excluded_skus]));
    return;
  }
  const weeks = plan.portfolio_windows?.current;
  fourWeeks(weeks);
  check(Array.isArray(plan.weekly_edition.weeks) && equal(weeks, plan.weekly_edition.weeks.slice(-4)));
  const expected = brief(args.promotion_brief);
  check(equal(brief(plan.brief), expected) && Array.isArray(plan.items) && plan.items.length === expected.items.length);
  for (const [i, item] of plan.items.entries()) {
    const row = expected.items[i], base = item?.baseline;
    check(equal(offer(item?.offer), row) && item.portfolio_sku?.sku === row.sku &&
      base?.question_id === "PS-01" && base.channel === args.channel && base.version === plan.version &&
      equal(base.scope, plan.scope) && equal(base.weekly_edition, plan.weekly_edition) &&
      item.model === base.product?.model && base.competitor == null);
    product(picks.get(row.sku), base.product);
    if (base.baseline == null) check(row.sibling === null && plan.status === "partial");
    else checkPeriod(base.baseline, weeks);
    if (base.observed_trend != null) check(equal(base.observed_trend.current, base.baseline));
    if (row.sibling === null) check(base.sibling == null && base.sibling_baseline == null);
    else {
      product(picks.get(row.sibling), base.sibling);
      checkPeriod(base.sibling_baseline, weeks);
    }
  }
}

// Proposed sibling reports carry {version, weekly_version, channel}.
// pricing_review.items echoes PriceItem plus before_cny and after_cny.
// coverage_review.actions[].removed echoes [{sku, brand, model, role}] together
// for each removal, with the ProductRole.role from portfolio_plan.roles.
function reviewHeader(review, report, weekly) {
  check(review.version === report.version && review.weekly_version === weekly && review.channel === report.channel);
}

function pricing(ladder, review, args, picks) {
  check((ladder.compare_channel ?? null) === (args.compare_channel ?? null) &&
    (ladder.brand ?? null) === (args.brand ?? null) && text(ladder.week) &&
    (!args.week || args.week.replace(/^20(?=\d\dW)/u, "") === ladder.week.replace(/^20(?=\d\dW)/u, "")));
  for (const [sku, pick] of picks) {
    check(Object.hasOwn(ladder.members, sku));
    const member = ladder.members[sku];
    product(pick, member);
    check(member.role === "own" && member.in_brand_scope === true);
    for (const [txn, channel] of [[member.transaction, args.channel], [member.compare_transaction, args.compare_channel]]) {
      if (txn != null) check(channel && txn.sku === sku && txn.week === ladder.week && txn.channel === channel);
    }
  }
  if (review) reviewHeader(review, ladder, ladder.weekly_edition.version);
  if (!args.pricing_trial) return check(review?.items == null || (Array.isArray(review.items) && !review.items.length));
  const { items } = args.pricing_trial;
  check(review && (review.compare_channel ?? null) === (args.compare_channel ?? null) &&
    Array.isArray(review.items) && sameSet(items.map(row => row.sku), review.items.map(row => row.sku)));
  for (const { before_cny, after_cny, ...echo } of review.items) {
    const requested = items.find(row => row.sku === echo.sku);
    check(equal(echo, requested) && cents(before_cny, true) === cents(requested.basis_cny, true));
    const after = cents(after_cny, true);
    // For discount terms this checks the echo and amount shape only. The
    // study must independently verify the resulting price before presentation.
    if ("candidate_cny" in requested) check(after === cents(requested.candidate_cny, true));
  }
}

// BA-04 orders contributions by change, PI-03 enumerates members. Join by
// SKU and compare both originals in full, even when nobody was named.
function portfolioRoles(plan, args) {
  const { channels, members } = plan.business;
  check(Array.isArray(channels) && channels.length === 1);
  const [ledger] = channels;
  check(ledger?.channel === args.channel && ledger.own?.channel === args.channel &&
    ledger.market?.channel === args.channel && Array.isArray(ledger.products) &&
    Array.isArray(members) && Array.isArray(plan.roles) &&
    members.length === ledger.products.length && members.length === plan.roles.length);
  const identities = new Map(members.map(row => [row?.sku, row]));
  const contributions = new Map(ledger.products.map(row => [row?.sku, row]));
  check(identities.size === members.length && contributions.size === members.length);
  const roles = new Map();
  for (const row of plan.roles) {
    const sku = row?.identity?.sku;
    const member = identities.get(sku), contribution = contributions.get(sku);
    check(text(sku) && !roles.has(sku) && member && contribution && text(member.model) &&
      equal(row.identity, member) && equal(row.contribution, contribution) &&
      row.market_position?.sku === sku && row.market_position.model === member.model &&
      row.market_position.role === "own" && (!args.brand || member.brand === args.brand) &&
      (!args.market || (member.market === args.market && row.market_position.market === args.market)) &&
      ["core_sales_candidate", "upgrade_candidate", "coverage_candidate", "verify"].includes(row.role));
    const first = contribution.first_positive;
    if (first != null) check(first.sku === sku && first.channel === args.channel);
    roles.set(sku, row);
  }
  return roles;
}

function portfolio(plan, review, args, picks, auth) {
  const base = plan.business;
  check(base.question_id === "BA-04" && base.version === plan.version && equal(base.scope, plan.scope) &&
    (base.brand ?? null) === (args.brand ?? null) && base.selection &&
    (base.selection.market ?? null) === (args.market ?? null) && Array.isArray(base.windows?.current) &&
    text(plan.layout_week) && plan.layout_week === base.windows.current.at(-1));
  const roles = portfolioRoles(plan, args);
  for (const [sku, pick] of picks) product(pick, roles.get(sku)?.identity);
  const removal = args.portfolio_trial?.remove_skus ?? auth?.remove_skus;
  if (review) {
    reviewHeader(review, plan, base.weekly_edition.version);
    if (!args.portfolio_trial) {
      check(review.remove_skus == null && Array.isArray(review.actions) &&
        review.actions.every(row => row.removed == null || (Array.isArray(row.removed) && row.removed.length <= 1)));
    }
  }
  if (!removal) return;
  // Even a perfectly consistent plan can omit an alternative. Compare it
  // against the independently read BA-04 roster, not just the named rows.
  check(equal(base.selection, { market: args.market ?? null, fields: [], operation: "intersection", coverage: "all" }) &&
    equal(base.windows, auth.windows) && roles.size === auth.roster.length &&
    auth.roster.every(key => matchesMemberKey(key, roles.get(key.sku)?.identity)));
  check(Array.isArray(review?.actions));
  if (args.portfolio_trial) {
    check(sameSet(removal, review.remove_skus) && review.actions.length === 1 &&
      Array.isArray(review.actions[0].removed) && sameSet(removal, review.actions[0].removed.map(m => m.sku)));
  } else {
    check(review.actions.every(row => row.removed?.length === 1) &&
      sameSet([...roles.keys()], review.actions.map(row => row.removed[0].sku)));
  }
  for (const action of review.actions) {
    for (const member of action.removed) {
      const role = roles.get(member.sku);
      product(role?.identity, member);
      check(member.role === role.role);
    }
  }
}

// Run with the original structuredContent after verifyStudy, before present.
// Branch on the request, never on a label, summary, or nested upstream study.
export function verifyParticipants(task, data) {
  const { question, args, models, tool } = task;
  const ctx = task.study?.ctx;
  if (!Object.hasOwn(views, question)) {
    participants(question, args, ctx);
    check(!("promotion_selection" in data) && !("promotion_review" in data) &&
      !("pricing_review" in data) && !("coverage_review" in data));
    return;
  }
  check(tool === "get_market_size" && equal(models, ctx?.models) && (!ctx?.args || equal(args, ctx.args)));
  let picks;
  try {
    picks = participants(question, args, ctx);
  } catch {
    throw Error("inconsistent study participants");
  }
  const wrapper = args.promotion_selection ? "promotion_selection" : views[question];
  const report = data[wrapper], auth = ctx.participants;
  check([...Object.values(views), "promotion_selection"].every(key => key === wrapper || !(key in data)) &&
    (question === "PS-03" || !("pricing_review" in data)) && (question === "PI-03" || !("coverage_review" in data)) &&
    (!("promotion_review" in data) || question === "PS-02" && !!args.promotion_brief &&
      data.promotion_review?.method_version === "1.0" && data.promotion_review.version === report?.version &&
      data.promotion_review.channel === args.channel &&
      data.promotion_review.weekly_version === report?.weekly_edition?.version &&
      Array.isArray(data.promotion_review.items) && data.promotion_review.items.every(row => row?.sku) &&
      equal(data.promotion_review.items.map(row => [row.sku, row.sibling ?? null]),
        args.promotion_brief.items.map(row => [row.sku, row.sibling ?? null]))));
  const weekly = (question === "PI-03" ? report?.business : report)?.weekly_edition?.version;
  check(report?.question_id === question && text(data.version) && report.version === data.version &&
    (!args.version || args.version === data.version) && report.channel === args.channel &&
    report.scope?.category_code === (args.category_code ?? ctx.category) && text(weekly) &&
    data.provenance?.weekly_version === weekly && data.provenance.snapshot_id === report.scope.snapshot);
  if (auth) check(equal(auth.scope, report.scope) && auth.version === data.version && auth.weekly_version === weekly);
  if (question === "PS-02") promotion(report, args, picks, auth);
  if (question === "PS-03") pricing(report, data.pricing_review, args, picks);
  if (question === "PI-03") portfolio(report, data.coverage_review, args, picks, auth);
  return new Map([...picks.values()].map(p => [p.model, p.brand + " " + p.model]));
}
