import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";

import { Clarify } from "./study-kit.mjs";
import { checkParticipants, verifyParticipants } from "./study-participants.mjs";

// Synthetic identities, never an MCP lookup or a business result.
const category = "REFRIGERATOR", channel = "专业电商", compare_channel = "平台电商";
const scope = { instance: "inventory", source_id: "input", project_id: "p", category_code: category,
  snapshot: "snapshot", fact_manifest_hash: "manifest" };
const version = "catalog", weekly_version = "ledger", week = "26W50";
const current = ["26W47", "26W48", "26W49", week];
const edition = { version, scope, weekly_edition: { version: weekly_version, weeks: ["26W46", ...current] } };
const brand = "甲牌";
const a = { sku: "code/A", brand, model: "XA-305Z(E)" };
const b = { sku: "code/B", brand, model: "XB-400X" };
const c = { sku: "code/C", brand, model: "XC-455Q" };
const pick = row => ({ ...row, role: "own", requested: row.model });
const header = { version, weekly_version, channel };

function fixture(question, input, members, reports, local = {}) {
  const args = { channel, ...input };
  const models = members.map(p => p.requested);
  const channels = args.compare_channel ? [channel, compare_channel] : [channel];
  const ctx = { models, category, channels, question, args };
  if (members.length || args.promotion_selection) ctx.participants = {
    question, scope, version, weekly_version, request: structuredClone(args), members, ...local,
  };
  const task = { question, models, tool: "get_market_size", args, study: { ctx } };
  const data = { version, provenance: { snapshot_id: scope.snapshot, weekly_version }, ...reports };
  // Detach all nested records so a single changed receipt field never mutates
  // the request or a second occurrence of the same product.
  return { task: structuredClone(task), data: JSON.parse(JSON.stringify(data)) };
}

function request({ task }) {
  return checkParticipants(task.question, task.args, task.study.ctx);
}

function accepts(f, products) {
  const original = structuredClone(f);
  assert.equal(request(f), true);
  const expected = new Map(products.map(p => [p.model, p.brand + " " + p.model]));
  assert.deepEqual(verifyParticipants(f.task, f.data), expected);
  assert.deepEqual(f, original);
}

const inconsistent = error => error.constructor === Error && error.message === "inconsistent study participants";

function rejects(f, ...changes) {
  for (const change of changes) {
    const { task, data } = structuredClone(f);
    change(data, task);
    assert.throws(() => verifyParticipants(task, data), inconsistent, change.toString());
  }
}

// Also change the preselected request for invalid shape cases: malformed input
// must fail even if faithfully copied. Stale approval is tested separately.
function rejectsInput(expected, f, ...changes) {
  for (const change of changes) {
    const copy = structuredClone(f);
    const { args, study: { ctx } } = copy.task;
    change(args, ctx);
    if (ctx.participants) ctx.participants.request = structuredClone(args);
    assert.throws(() => request(copy), expected, change.toString());
  }
}

const invalid = rejectsInput.bind(null, inconsistent);
const clarifies = rejectsInput.bind(null, Clarify);

test("ordinary top-level model and comparison paths stay with the original validator", () => {
  for (const [question, args] of [["PS-01", { view: "price_adjustment", own: a.model, sibling: b.model, lookup: "model" }],
    ["MR-04", { view: "size" }], ["BA-04", { view: "portfolio" }]]) {
    assert.equal(checkParticipants(question, args, {}), undefined);
    assert.equal(verifyParticipants({ question, args }, {}), undefined);
    assert.throws(() => checkParticipants(question, { ...args, portfolio_trial: {} }, {}), inconsistent);
    assert.throws(() => checkParticipants(question, { view: "pricing_ladder" }, {}), inconsistent);
    assert.throws(() => verifyParticipants({ question, args }, { promotion_selection: {} }), inconsistent);
  }
});

function selection() {
  const promotion_selection = { brand, objective: "volume" };
  return fixture("PS-02", { view: "promotion_plan", promotion_selection }, [], {
    promotion_selection: { ...edition, channel, question_id: "PS-02", ...promotion_selection,
      members: [a, b].map(pick), candidate_skus: [a.sku], excluded_skus: [b.sku] },
  }, { roster: [a, b], weeks: current });
}

test("proposed PS-02 selection needs authorized scope, no names, matched brand and partition", () => {
  const f = selection();
  accepts(f, []);
  invalid(f, x => x.promotion_brief = { items: [] }, x => x.brand = brand, x => x.promotion_selection.sku = a.sku);
  clarifies(f, x => delete x.promotion_selection.objective, (x, ctx) => ctx.models.push(a.model),
    (x, ctx) => delete ctx.participants);
  rejects(f, d => d.promotion_plan = {}, d => d.promotion_review = {},
    d => { d.promotion_selection.members.pop(); d.promotion_selection.excluded_skus = []; },
    d => { d.promotion_selection.members = []; d.promotion_selection.candidate_skus = []; d.promotion_selection.excluded_skus = []; },
    d => d.promotion_selection.members[0].model = c.model,
    d => d.promotion_selection.weekly_edition.weeks.pop(),
    (d, t) => delete t.study.ctx.participants.roster,
    d => d.promotion_selection.brand = "乙牌", d => d.promotion_selection.objective = "traffic",
    d => d.promotion_selection.excluded_skus = [a.sku], d => d.promotion_selection.members[0].role = "competitor",
    d => d.promotion_selection.weekly_edition.version = "other", d => d.promotion_selection.channel = compare_channel,
    d => d.promotion_selection.scope.project_id = "other",
    d => { d.promotion_plan = d.promotion_selection; delete d.promotion_selection; });
});

function promotion(sibling = true, weeks = current) {
  const items = [
    { sku: a.sku, sibling: b.sku, regular_hand_price_cny: "200.00", can_stack: false,
      discounts: [{ mechanism: "shop_coupon", amount_cny: 10, seller_cny: 0, condition: "单件" }] },
    { sku: b.sku, sibling: c.sku },
  ];
  if (!sibling) delete items[1].sibling;
  const promotion_brief = { objective: "inventory", seller_budget_cny: "0", items };
  const period = { first_week: weeks[0], last_week: weeks.at(-1), expected_weeks: 4, units: null, revenue: null };
  const common = { ...edition, weekly_edition: { version: weekly_version, weeks: ["25W45", ...weeks] } };
  const rows = items.map((offer, i) => ({
    offer, model: [a, b][i].model, portfolio_sku: { sku: offer.sku },
    baseline: { ...common, channel, question_id: "PS-01", product: [a, b][i], competitor: null,
      baseline: period, observed_trend: { current: period }, sibling: offer.sibling ? [b, c][i] : null,
      sibling_baseline: offer.sibling ? period : null },
  }));
  return fixture("PS-02", { view: "promotion_plan", promotion_brief },
    [{ ...pick(a), requested: "甲牌305升" }, pick(b), ...(sibling ? [pick(c)] : [])], {
      promotion_plan: { ...common, question_id: "PS-02", channel, brief: promotion_brief, items: rows,
        portfolio_windows: { current: weeks, previous: [] } },
    });
}

test("#249 PS-02 binds each offer, PS-01 and BA-04 row, including a participant reused as a sibling", () => {
  const f = promotion();
  f.task.args.category_code = category;
  f.task.args.version = version;
  const { brief, items } = f.data.promotion_plan;
  brief.duration_weeks = 1;
  brief.items[0].discounts[0].amount_cny = "10.00";
  Object.assign(items[1].offer, { can_stack: null, discounts: [], page_price_cny: null, regular_hand_price_cny: null });
  accepts(f, [a, b, c]);
  rejects(f, d => d.promotion_selection = {}, d => d.promotion_plan.items.pop(),
    d => d.promotion_plan.items[0].baseline.sibling = c, d => d.promotion_plan.items[0].baseline.product = b,
    d => d.promotion_plan.items[0].baseline.product.model = "XA-305Z",
    d => d.promotion_plan.items[1].baseline.sibling.brand = "乙牌",
    d => d.promotion_plan.items[0].baseline.channel = compare_channel,
    d => d.promotion_plan.items[1].baseline.weekly_edition.version = "stale",
    d => d.promotion_plan.items[0].portfolio_sku.sku = b.sku,
    d => d.promotion_plan.items[1].offer.sibling = a.sku, d => d.promotion_plan.brief.seller_budget_cny = null,
    d => d.promotion_plan.items[0].offer.can_stack = null,
    d => d.promotion_plan.items[0].offer.discounts[0].seller_cny = null,
    d => d.promotion_plan.brief.items[0].discounts[0].condition = "两件",
    d => d.promotion_plan.brief.items[0].discounts[0].amount_cny = "10.01",
    d => d.promotion_plan.scope.source_id = "other", (d, task) => task.tool = "get_product_value_map");
});

test("PS-02 requires the latest ordered four-week window, including a valid ISO year crossing", () => {
  accepts(promotion(true, ["26W52", "26W53", "27W01", "27W02"]), [a, b, c]);
  for (const weeks of [["25W52", "25W53", "26W01", "26W02"], ["26W46", "26W48", "26W49", "26W50"]]) {
    const { task, data } = promotion(true, weeks);
    assert.throws(() => verifyParticipants(task, data), inconsistent);
  }
  rejects(promotion(), d => d.promotion_plan.portfolio_windows.current.reverse(),
    d => d.promotion_plan.portfolio_windows.current.splice(1, 1),
    d => d.promotion_plan.portfolio_windows.current[2] = "26W48",
    d => d.promotion_plan.weekly_edition.weeks.push("26W51"),
    d => d.promotion_plan.items[0].baseline.baseline.last_week = "26W49",
    d => d.promotion_plan.items[0].baseline.observed_trend.current.first_week = "26W46",
    d => d.promotion_plan.items[0].baseline.sibling_baseline.first_week = "26W46",
    d => d.promotion_plan.items[1].baseline.baseline.expected_weeks = 3,
    d => d.promotion_plan.items[0].baseline.sibling_baseline = null,
    d => d.promotion_plan.items[1].baseline.baseline = null);
});

test("PS-02 partial plan may lack a standalone baseline. Unbound supplemental reports are not consumed", () => {
  const f = promotion(false);
  f.data.promotion_plan.status = "partial";
  f.data.promotion_plan.items[1].baseline.baseline = null;
  f.data.promotion_plan.items[1].baseline.observed_trend = null;
  accepts(f, [a, b]);
  rejects(f, d => d.promotion_plan.items[1].baseline.sibling_baseline = d.promotion_plan.items[0].baseline.baseline,
    d => d.promotion_review = { version: "other", channel: compare_channel, items: [] });
});

test("request binding rejects forged consent, changed pairs, missing names, aliases with suffix and invalid offers", () => {
  const f = promotion();
  const changed = structuredClone(f);
  changed.task.args.promotion_brief.items[0].sibling = c.sku;
  assert.throws(() => request(changed), inconsistent);
  delete changed.task.study.ctx.participants;
  assert.throws(() => request(changed), Clarify);
  clarifies(f, (x, ctx) => ctx.models.pop(), (x, ctx) => ctx.participants.members[0].role = "competitor",
    (x, ctx) => ctx.participants.members[0].requested = ctx.models[0] = "甲牌305（E）");
  invalid(f, x => x.own = a.model, x => delete x.promotion_brief, x => x.view = "pricing_ladder",
    (x, ctx) => ctx.tool = "other",
    x => x.promotion_brief.items[0].sibling = a.sku, x => x.promotion_brief.items[1].sku = a.sku,
    x => x.promotion_brief.items[0].sku = a.model, x => x.promotion_brief.items[0].sibling = "other",
    x => x.promotion_brief.items[0].can_stack = 0, x => x.promotion_brief.items[0].discounts[0].seller_cny = 11,
    x => x.promotion_brief.duration_weeks = 5, x => x.promotion_brief.seller_budget_cny = "0.005");
});

test("a receipt agreeing with a changed request cannot supersede the independent selection", () => {
  const f = promotion();
  rejects(f, (d, task) => {
    task.args.promotion_brief.items[0].sibling = c.sku;
    d.promotion_plan.brief.items[0].sibling = c.sku;
    d.promotion_plan.items[0].offer.sibling = c.sku;
    d.promotion_plan.items[0].baseline.sibling = c;
  }, (d, task) => {
    d.version = task.args.version = "new";
    d.promotion_plan.version = "new";
    for (const item of d.promotion_plan.items) item.baseline.version = "new";
  }, (d, task) => delete task.study.ctx.participants);
  invalid(f, x => x.market = "细分", x => x.week = week, x => x.weeks = 2, x => x.offset = 1);
});

function prices() {
  return [a, b].map((p, i) => ({ ...p, role: i ? "upper" : "lower", channel, basis_cny: "120.00",
    source: { kind: "hypothesis" }, valid_from: "2026-12-21", valid_until: "2026-12-28",
    can_stack: null, candidate_cny: "100.00" }));
}

function ladder(items, named = [a, b]) {
  const members = Object.fromEntries([a, b].map(p => [p.sku, { ...pick(p), in_brand_scope: true,
    transaction: { sku: p.sku, week, channel }, compare_transaction: { sku: p.sku, week, channel: compare_channel } }]));
  const args = { view: "pricing_ladder", brand, compare_channel, weeks: 1 };
  const data = { pricing_ladder: { ...edition, question_id: "PS-03", channel, compare_channel, brand, week, members } };
  if (items) {
    args.pricing_trial = { items };
    data.pricing_review = { ...header, compare_channel, items: items.map(item => ({
      ...item, before_cny: item.basis_cny, after_cny: item.candidate_cny ?? "108.00",
    })) };
  }
  return fixture("PS-03", args, named.map(pick), data);
}

test("#249 PS-03 observation binds only named members and preserves channel direction", () => {
  accepts(ladder(undefined, []), []);
  const f = ladder();
  accepts(f, [a, b]);
  clarifies(f, x => x.compare_channel = channel);
  invalid(f, x => x.weeks = 4, x => x.portfolio_trial = {});
  rejects(f, d => d.pricing_ladder.members[a.sku].in_brand_scope = false,
    d => d.pricing_ladder.members[b.sku].role = "competitor", d => d.pricing_ladder.members[a.sku].sku = b.sku,
    d => d.pricing_ladder.members[a.sku].compare_transaction.channel = channel,
    d => d.pricing_ladder.compare_channel = channel, d => d.pricing_review = ladder(prices()).data.pricing_review);
});

test("proposed PS-03 paired trial matches roles by identity even for equal prices and reordered echoes", () => {
  const f = ladder(prices());
  f.data.pricing_review.items.reverse();
  accepts(f, [a, b]);
  invalid(f, x => x.pricing_trial.items[1].role = "lower", x => x.pricing_trial.items[0].sku = b.sku,
    x => x.pricing_trial.items[0].model = b.model, x => x.pricing_trial.items[0].discounts = [],
    x => x.pricing_trial.items[0].source = { kind: "PS-02", analysis_id: "unverified" },
    x => x.pricing_trial.items[0].valid_until = "2026-02-30", x => x.pricing_trial.items[0].channel = compare_channel);
  rejects(f, d => delete d.pricing_review, d => d.pricing_review.items.pop(),
    d => d.pricing_review.compare_channel = channel, d => d.pricing_review.weekly_version = "stale",
    d => d.pricing_review.items[0].after_cny = "99.99", d => d.pricing_review.items[1].model = b.model,
    d => { d.pricing_review.items[0].role = "lower"; d.pricing_review.items[1].role = "upper"; });
});

test("price terms retain denomination, funding condition, verified period and source", () => {
  const items = prices();
  for (const [i, item] of items.entries()) {
    delete item.candidate_cny;
    item.discounts = [{ kind: i ? "discount" : "reduction", value: i ? "0.9" : "0.1", condition: "已核单券" }];
    item.source = { kind: "PS-02", analysis_id: "source", sku: item.sku, ...header,
      weeks: ["26W47", "26W48", "26W49", week] };
  }
  const f = ladder(items);
  accepts(f, [a, b]);
  invalid(f, x => x.pricing_trial.items[0].source.weekly_version = "old",
    x => x.pricing_trial.items[0].source.weeks[0] = "2026W50",
    x => x.pricing_trial.items[0].discounts.push({ kind: "amount", value: "5", condition: "另券" }),
    x => x.pricing_trial.items[0].source.sku = b.sku, x => x.pricing_trial.items[0].discounts[0].value = "90%");
  rejects(f, d => d.pricing_review.items[1].source.analysis_id = "other",
    d => d.pricing_review.items[0].discounts[0].condition = "满额",
    d => d.pricing_review.items[0].discounts = items[1].discounts);
});

function portfolio(named = [], remove = false) {
  const args = { view: "portfolio_plan", weeks: 4 };
  const products = [a, b, c].map(({ sku }, i) => ({ sku, current: { units: String(i) },
    evidence_ids: ["e" + i], first_positive: i ? { sku, channel, week } : null }));
  const roles = [a, b, c].map((identity, i) => ({ identity, role: "verify",
    market_position: { sku: identity.sku, model: identity.model, role: "own" }, contribution: products[i] }));
  const selection = { market: null, fields: [], operation: "intersection", coverage: "all" };
  const business = { ...edition, question_id: "BA-04", selection, members: [a, b, c],
    windows: { current, previous: [] }, channels: [{ channel, own: { channel }, market: { channel }, products }] };
  const data = { portfolio_plan: { question_id: "PI-03", version, scope, channel, business, layout_week: week, roles } };
  const local = {};
  if (remove) {
    const skus = named.map(p => p.sku);
    const action = rows => ({ removed: rows.map(p => ({ ...p, role: "verify" })) });
    local.roster = [a, b, c].map(row => ({ ...row, member_sha256: createHash("sha256")
      .update(JSON.stringify(row, Object.keys(row).sort())).digest("hex") }));
    local.weeks = current;
    local.windows = business.windows;
    data.coverage_review = { ...header, actions: [] };
    if (named.length === 1) {
      local.remove_skus = skus;
      data.coverage_review.actions = [action([c]), action([a]), action([b])];
    } else {
      args.portfolio_trial = { remove_skus: skus };
      data.coverage_review.actions = [action(named)];
      data.coverage_review.remove_skus = skus;
    }
  }
  return fixture("PI-03", args, named.map(pick), data, local);
}

test("PI-03 checks the whole BA-04 channel ledger even without named products and regardless of row order", () => {
  for (const f of [portfolio(), portfolio([a]), portfolio([a, b], true)]) {
    const channels = d => d.portfolio_plan.business.channels;
    const products = d => channels(d)[0].products;
    products(f.data).reverse();
    accepts(f, f.task.study.ctx.participants?.members ?? []);
    rejects(f, d => channels(d)[0].channel = compare_channel, d => channels(d).pop(),
      d => channels(d).push(channels(d)[0]), d => delete d.portfolio_plan.business.channels,
      d => channels(d)[0].own.channel = compare_channel, d => channels(d)[0].market.channel = compare_channel,
      d => products(d).pop(), d => products(d).push(products(d)[0]),
      d => products(d)[1].current.units = "100", d => d.portfolio_plan.roles[0].contribution.evidence_ids = [],
      d => {
        const [first, second] = products(d);
        [first.sku, second.sku] = [second.sku, first.sku];
      }, d => {
        products(d)[1].first_positive.channel = compare_channel;
        d.portfolio_plan.roles[1].contribution.first_positive.channel = compare_channel;
      }, d => d.portfolio_plan.roles.pop(), d => d.portfolio_plan.business.members.pop());
  }
});

test("#249 PI-03 ordinary roles stay readable. Single removal requires the selected row in coverage_review", () => {
  accepts(portfolio(), []);
  accepts(portfolio([a]), [a]);
  const f = portfolio([a], true);
  assert.equal("portfolio_trial" in f.task.args, false);
  accepts(f, [a]);
  invalid(f, (x, ctx) => ctx.participants.remove_skus = [b.sku],
    x => x.portfolio_trial = { remove_skus: [a.sku] });
  rejects(f, d => delete d.coverage_review, d => d.coverage_review.actions.pop(),
    d => d.coverage_review.actions[1].removed[0].role = "upgrade_candidate",
    d => d.portfolio_plan.roles[0].market_position.role = "competitor",
    d => d.portfolio_plan.roles[0].identity.brand = "乙牌", d => d.portfolio_plan.business.members.shift(),
    d => d.portfolio_plan.business.weekly_edition.version = "old", d => d.portfolio_plan.roles.push(d.portfolio_plan.roles[0]));
});

test("proposed PI-03 joint removal requires a single simultaneous action with the same exact set", () => {
  const f = portfolio([a, b], true);
  f.data.coverage_review.remove_skus.reverse();
  accepts(f, [a, b]);
  rejects(portfolio([a, b]), d => d.coverage_review = { ...header, actions: f.data.coverage_review.actions });
  invalid(f, x => x.portfolio_trial.remove_skus.push(a.sku), x => x.portfolio_trial.remove_skus.pop(),
    x => x.portfolio_trial.remove_skus[1] = c.sku, (x, ctx) => ctx.participants.remove_skus = [a.sku]);
  rejects(f, d => d.coverage_review.remove_skus.pop(), d => d.coverage_review.actions[0].removed[1].model = c.model,
    d => d.coverage_review.version = "other", d => d.coverage_review.channel = compare_channel,
    d => d.coverage_review.actions = d.coverage_review.actions[0].removed.map(row => ({ removed: [row] })),
    d => d.coverage_review.actions.push({ removed: [{ ...c, role: "verify" }] }),
    d => d.coverage_review.actions[0].removed.push({ ...c, role: "verify" }));
});

test("PI-03 a consistent subset cannot hide the third alternative or move the baseline", () => {
  for (const named of [[a], [a, b]]) {
    const f = portfolio(named, true);
    rejects(f, d => {
      const { roles, business } = d.portfolio_plan;
      roles.pop();
      business.members.pop();
      business.channels[0].products.pop();
      if (named.length === 1) d.coverage_review.actions.shift();
    }, d => {
      const { roles, business } = d.portfolio_plan;
      roles[2].identity.series = business.members[2].series = "另一系列";
    }, d => d.portfolio_plan.business.selection.fields.push("M1"),
    d => d.portfolio_plan.business.windows.previous.push("26W46"),
    d => d.portfolio_plan.business.windows.current[0] = "26W46",
    (_d, task) => delete task.study.ctx.participants.roster);
  }
  rejects(portfolio([a], true), d => d.coverage_review.actions[0].removed[0].brand = "乙牌",
    d => d.coverage_review.actions[0].removed[0].role = "coverage_candidate",
    d => d.coverage_review.actions[0] = d.coverage_review.actions[2]);
});
