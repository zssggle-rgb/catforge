import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { plan, Clarify } from "./task.mjs";
import { dispatch, dispatchConfirmedPortfolio, dispatchConfirmedPricing, dispatchConfirmedPromotion } from "./dispatch.mjs";
import { captureReceipt } from "./follow-binding.mjs";
import { portfolioTicket, pricingTicket, promotionTicket } from "./confirmed-pricing.mjs";
import { verifyParticipants } from "./study-participants.mjs";

const signal = new AbortController().signal;
const prompt = "甲牌冰箱专业电商 XA-305Z(E) 和 XB-400X 活动后价序会倒挂吗";
const category_code = "REFRIGERATOR", version = "v1", weekly_version = "w1", channel = "专业电商";
const scope = { category_code, snapshot: "ice", project_id: "cat", source_id: "facts",
  instance: "development", fact_manifest_hash: "edition" };
const members = ["XA-305Z(E)", "XB-400X"].map((model, i) =>
  ({ model, sku: "sku-" + i, market: "多门冰箱", brand: "甲牌" }));

function confirmation() {
  const items = members.map(({ sku, model, brand }, i) => ({ sku, model, brand, channel,
    role: i ? "upper" : "lower", basis_cny: i ? "150.00" : "120.00", source: { kind: "hypothesis" },
    valid_from: "2026-12-21", valid_until: "2026-12-28", can_stack: null, candidate_cny: "105.00" }));
  return { question: "PS-03", prompt, scope: { ...scope }, weekly_version,
    request: { category_code, version, view: "pricing_ladder", channel, brand: "甲牌", weeks: 1,
      pricing_trial: { items } } };
}

// Synthetic portfolio with no observations. Exercise the full
// BA-04 verifier including its page/roster identities, not a mock verifier.
function hash(value) {
  const sorted = (_, v) => v && typeof v === "object" && !Array.isArray(v) ?
    Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v;
  return createHash("sha256").update(JSON.stringify(value, sorted)).digest("hex");
}

function portfolio(current = ["26W50"], rows = members) {
  const totals = expected_cells => ({ expected_cells, observed_cells: 0, observed_skus: 0,
    units_cells: 0, revenue_cells: 0, units: null, revenue: null });
  const sum = { channel, current: totals(rows.length * current.length), previous: totals(0),
    evidence_sha256: hash([]), growth: { matched_skus: 0 } };
  const products = rows.map(({ sku }) => ({ sku, evidence_ids: [] }));
  const page = { channel, own: sum, market: sum, product_count: rows.length, products, next_offset: null, band_changes: null,
    previous_units_share_pct: null, previous_revenue_share_pct: null, current_units_share_pct: null, current_revenue_share_pct: null,
    order: products.map(p => ({ sku: p.sku, product_sha256: hash(p), evidence_sha256: hash([]),
      first_positive_week: null, first_positive_evidence_id: null, units_delta: null, revenue_delta: null })),
    reporting_groups: ["matched", "current_only", "previous_only", "incomplete", "unseen"].map(status => ({
      status, skus: status === "unseen" ? rows.map(m => m.sku) : [], previous: totals(0),
      current: totals(status === "unseen" ? rows.length * current.length : 0), evidence_sha256: hash([]) })),
    drivers: ["units", "units", "revenue", "revenue"].map((metric, i) => ({ metric, channel,
      direction: i % 2 ? "up" : "down", matched_skus: 0, net: null, gross: null, leaders: [], participants: 0 })) };
  const labels = ["名册", ...["增减与覆盖", "销量减量", "销量增量", "销额减量", "销额增量", "上线和首见",
    "系列", "成交价档"].map(s => channel + s)];
  const evidence = labels.map((excerpt, i) => ({ excerpt, evidence_id: "E" + (i + 1),
    field_path: !i ? "/roster" : "/channels/0" + (i === 1 || i === 8 ? "" : i < 6 ? "/drivers/" + (i - 2) : "/groups"),
    source: !i ? "授权本品与事实主品牌交集" : i === 1 ? "同渠道本品与市场周成交 " + hash([]) :
      i < 6 ? "齐报本品同向贡献" : "同一可比组分维度对账" }));
  const report = { findings: evidence.map(e => ({ label: e.excerpt, detail: e.excerpt, evidence_refs: [e.evidence_id] })) };
  const selection = { market: null, fields: [], operation: "intersection", coverage: "all" };
  const coverage = { members: rows.length };
  const payload = { scope, version, question_id: "BA-04", method_version: "1.1", selection, brand: null,
    portfolio_focus: "overview", limitations: [], limit: 5, offset: 0, windows: { current, previous: [] },
    weekly_edition: { version: weekly_version, weeks: current }, market_members_sha256: hash(rows),
    portfolio_coverage: coverage, market_coverage: coverage, category_coverage: coverage,
    members: rows, channels: [page], roster: rows.map(m => ({ ...m, member_sha256: hash(m) })) };
  const query = { ...selection, week: null, weeks: current.length, compare_week: null, channel, category_code, dimension: "market",
    offset: 0, limit: 5, view: "portfolio", brand: null, portfolio_focus: "overview", displayed_summary: null };
  const follow_ups = [{}, {}, {}];
  return structuredClone({ ...payload, schema_version: "1.2", generation: "rules", gaps: [], report, follow_ups,
    provenance: { evidence, weekly_version, snapshot_id: scope.snapshot },
    analysis_id: hash(["suggestions-v1", "ContributionData", payload, query, report, follow_ups, evidence]) });
}

function adapter(ctx) {
  const { version, ...args } = ctx.participants.request;
  assert.ok(Object.isFrozen(ctx.participants.request.pricing_trial.items[0]));
  return structuredClone(args);
}
const modules = (args = adapter) => new Map([["PS-03", { match: () => 2, args }]]);
const read = (tool, args) => captureReceipt(tool, args, portfolio());
const issue = (input = confirmation(), reader = read) => pricingTicket(prompt, signal, reader, input);
const use = (ticket, studies = modules(), text = prompt) => plan(text, assert.fail, undefined, studies, ticket);

test("trusted selection pins the original conditions and is consumed once", async () => {
  const input = confirmation(), pending = issue(input);
  input.request.pricing_trial.items[0].candidate_cny = "1.00";
  const ticket = await pending;
  await assert.rejects(use(structuredClone(ticket)), Clarify);
  const task = await use(ticket);
  assert.deepEqual(task.args, confirmation().request);
  assert.deepEqual(task.study.ctx.participants.members.map(m => m.sku), ["sku-0", "sku-1"]);
  await assert.rejects(use(ticket), Clarify);
  await assert.rejects(use(await issue(), modules(), prompt + "改券"), Clarify);
  await assert.rejects(use(confirmation()), Clarify);
  await assert.rejects(use(await issue(), new Map()), Clarify);
  await assert.rejects(use(await issue(), new Map([...modules(), ["BA-04", { match: () => 2 }]])), Clarify);
});

test("independent roster must match the scope, version, full models, role and query", async () => {
  for (const change of [x => x.scope.snapshot = "old", x => x.weekly_version = "old",
    x => x.request.version = "old", x => x.request.channel = "平台电商", x => x.request.offset = 1,
    x => x.request.pricing_trial.items.pop(), x => x.request.weeks = 2,
    x => x.request.pricing_trial.items[0].sku = "sku-1", x => x.request.pricing_trial.items[0].brand = "乙牌",
    x => x.request.pricing_trial.items[0].model = "XA-305Z", x => x.request.pricing_trial.items[0].source.kind = "PS-02"]) {
    const input = confirmation();
    change(input);
    await assert.rejects(issue(input));
  }
  await assert.rejects(issue(confirmation(), () => portfolio()), Clarify);
  await assert.rejects(issue(confirmation(), (tool, args) => read(tool, { ...args, brand: "甲牌" })));
  await assert.rejects(issue(confirmation(), (tool, args) => {
    const data = read(tool, args);
    data.roster.reverse();
    return data;
  }));
  await assert.rejects(issue(confirmation(), (tool, args) => {
    const data = portfolio();
    data.roster.pop();
    return captureReceipt(tool, args, data);
  }));
});

test("only internal confirmed dispatch can forward the checked trial, never chat or a modified adapter", async () => {
  const calls = [];
  const ops = { read(tool, args) {
    calls.push(args);
    if (args.view === "portfolio") return read(tool, args);
    throw Error("end of transport probe");
  }, modules: modules(), pick: assert.fail, classify: assert.fail };
  await assert.rejects(dispatchConfirmedPricing(prompt, signal, ops, confirmation()), /end of transport probe/);
  assert.deepEqual(calls, [{ category_code, version, view: "portfolio", portfolio_focus: "overview", weeks: 1, channel },
    confirmation().request]);
  calls.length = 0;
  ops.modules = modules(() => {
    const { version, ...args } = confirmation().request;
    return args;
  });
  await assert.rejects(dispatch(prompt, signal, { ...ops, participants: confirmation() }), Clarify);
  assert.equal(calls.length, 0);
  ops.modules = modules(ctx => {
    const args = adapter(ctx);
    args.pricing_trial.items[1].candidate_cny = "10.00";
    return args;
  });
  await assert.rejects(dispatchConfirmedPricing(prompt, signal, ops, confirmation()), /inconsistent study participants/);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].view, "portfolio");
});

test("a late adapter edit cannot change terms between planning and transport", async () => {
  const task = await use(await issue(), modules(ctx => {
    const args = adapter(ctx);
    queueMicrotask(() => { args.pricing_trial.items[0].candidate_cny = "0.01"; });
    return args;
  }));
  assert.deepEqual(task.args, confirmation().request);
});

test("aborted confirmation does not read or forward participants", async () => {
  const stop = new AbortController();
  stop.abort();
  await assert.rejects(dispatchConfirmedPricing(prompt, stop.signal, { read: assert.fail }, confirmation()),
    { name: "AbortError" });
});

const weeks = ["26W47", "26W48", "26W49", "26W50"];
const promotionPrompt = "甲牌冰箱专业电商做促销，目标冲量，选哪几款？";
const offerPrompt = "甲牌冰箱专业电商 XY-900Z、XA-305Z(E) 参加，XB-400X 作对照，试算两周促销";
const offerRows = [...members, { sku: "sku-2", brand: "甲牌", model: "XY-900Z" }];
const shortlist = () => ({ question: "PS-02", prompt: promotionPrompt, scope, weekly_version,
  request: { category_code, view: "promotion_plan", channel, version, weeks: 4,
    promotion_selection: { brand: "甲牌", objective: "volume" } } });
function offers() {
  const { promotion_selection, ...request } = shortlist().request;
  const items = ["sku-0", "sku-2"].map(sku => ({ sku, sibling: "sku-1", can_stack: false,
    regular_hand_price_cny: "3000", discounts: [{ mechanism: "shop_coupon", amount_cny: "80", seller_cny: "0" }] }));
  return { ...shortlist(), prompt: offerPrompt, request: { ...request,
    promotion_brief: { items, seller_budget_cny: "0", duration_weeks: 2, objective: "volume" } } };
}
const promoModules = (change = () => {}) => new Map([["PS-02", { match: () => 2, args(ctx) {
  const { version, ...request } = structuredClone(ctx.participants.request);
  change(request);
  return request;
} }]]);
const rosterReader = rows => (tool, args) => captureReceipt(tool, args, portfolio(weeks, rows));

const lineup = [...members, { ...members[0], sku: "third", model: "CC-901" },
  { ...members[0], sku: "brand", model: "DD-902", brand: "乙牌" },
  { ...members[0], sku: "market", model: "EE-903", market: "单门冰箱" }];
const lineupQuery = { category_code, view: "portfolio_plan", weeks: 4, channel, brand: "甲牌", market: "多门冰箱" };
function withdrawal(joint = false) {
  const action = joint ? "一起撤下甲牌 XA-305Z(E) 和 XB-400X" : "撤下 XA-305Z(E)";
  const input = { prompt: "甲牌多门冰箱专业电商，" + action + "，会丢掉哪些覆盖？",
    question: "PI-03", scope: { ...scope }, weekly_version, request: { ...lineupQuery, version } };
  if (joint) input.request.portfolio_trial = { remove_skus: ["sku-1", "sku-0"] };
  else input.remove_skus = ["sku-0"];
  return input;
}
const lineupModules = joint => new Map([["PI-03", { match: () => 2, args() {
  return { ...lineupQuery, ...(joint && { portfolio_trial: { remove_skus: ["sku-1", "sku-0"] } }) };
} }]]);
const authorizeLineup = (input, rows = lineup) => portfolioTicket(input.prompt, signal, rosterReader(rows), input);

test("only independent confirmation may select a single row or request one joint recomputation", async () => {
  for (const joint of [false, true]) {
    const input = withdrawal(joint), calls = [];
    const ops = { modules: lineupModules(joint), pick: assert.fail, classify: assert.fail, read(tool, args) {
      calls.push(args);
      if (args.view === "portfolio") return rosterReader(lineup)(tool, args);
      throw Error("reached confirmed PI-03");
    } };
    await assert.rejects(dispatch(input.prompt, signal, ops));
    await assert.rejects(dispatchConfirmedPortfolio(input.prompt, signal, ops, undefined), Clarify);
    assert.deepEqual(calls, []);
    await assert.rejects(dispatchConfirmedPortfolio(input.prompt, signal, ops, input), /reached confirmed PI-03/);
    assert.deepEqual(calls, [{ category_code, version, channel, view: "portfolio", portfolio_focus: "overview", weeks: 4 },
      input.request]);
    const pending = authorizeLineup(input);
    (input.remove_skus ?? input.request.portfolio_trial.remove_skus)[0] = "third";
    const ticket = await pending;
    const task = await use(ticket, ops.modules, input.prompt);
    const auth = task.study.ctx.participants;
    assert.deepEqual(auth.members.map(m => m.sku), joint ? ["sku-0", "sku-1"] : ["sku-0"]);
    assert.deepEqual(auth.roster.map(m => m.sku), ["sku-0", "sku-1", "third"]);
    assert.deepEqual(auth.windows, { current: weeks, previous: [] });
    assert.deepEqual(auth.remove_skus, joint ? undefined : ["sku-0"]);
    assert.ok(Object.isFrozen(auth.roster[2]) && Object.isFrozen(auth.windows.current));
    await assert.rejects(use(ticket, ops.modules, input.prompt), Clarify);
    await assert.rejects(use(await authorizeLineup(withdrawal(joint)), lineupModules(!joint), input.prompt));
  }
});

test("the removal verb ends before each brand, even for a simultaneous trial", async () => {
  for (const verb of ["撤下", "撤掉", "停卖", "停售", "下架", "移除"]) {
    for (const together of ["", "一同", "一并", "联合", "一起", "同时"]) {
      const joint = !!together;
      const text = "甲牌多门冰箱专业电商，假设" + together + verb;
      const input = withdrawal(joint);
      input.prompt = text + "甲牌 XA-305Z(E)" + (joint ? " 和甲牌 XB-400X" : "") + "，会丢掉哪些覆盖？";
      const task = await use(await authorizeLineup(input), lineupModules(joint), input.prompt);
      assert.deepEqual(task.args, input.request);
      for (const model of task.models) {
        const prompt = input.prompt.replace("甲牌 " + model, "乙牌 " + model);
        await assert.rejects(authorizeLineup({ ...input, prompt }), Clarify, prompt);
      }
    }
  }
});

test("PI-03 rejects ambiguous models, changed filters, wrong editions and unconfirmed removal sets", async () => {
  for (const change of [x => x.question = "PS-02", x => x.request.brand = "乙牌", x => x.request.market = "其他",
    x => x.request.channel = "平台电商", x => x.weekly_version = "wrong", x => x.scope.snapshot = "old",
    x => x.request.version = "old", x => x.request.week = "26W50", x => x.request.weeks = 3,
    x => x.remove_skus = [], x => x.remove_skus = ["sku-1"], x => x.remove_skus.push("third"),
    x => x.prompt = x.prompt.replace("XA-305Z(E)", "XA-305Z"), x => x.prompt += "和 XB-400X",
    x => x.prompt = x.prompt.replace("撤下 ", "撤下乙牌 "), x => x.prompt += "和 XA-305Z(E)",
    x => x.roster = lineup, x => x.request.sku = "sku-0", x => x.request.view = "portfolio",
    x => x.prompt = x.prompt.replace("XA-305Z(E)", "XA-305Z(E)+"),
    x => x.prompt = x.prompt.replace("XA-305Z(E)", "甲牌305")]) {
    const input = withdrawal();
    change(input);
    await assert.rejects(authorizeLineup(input), change.toString());
  }
  for (const change of [x => x.remove_skus = ["sku-0"], x => x.request.portfolio_trial.extra = true,
    x => x.request.portfolio_trial.remove_skus.pop(), x => x.request.portfolio_trial.remove_skus[0] = "sku-0",
    x => x.request.portfolio_trial.remove_skus[0] = "third", x => x.request.portfolio_trial.remove_skus.push("third")]) {
    const input = withdrawal(true);
    change(input);
    await assert.rejects(authorizeLineup(input), change.toString());
  }
  for (const row of [{ ...lineup[3], model: members[0].model },
    { ...lineup[3], model: members[0].model, sku: "sku-0" },
    { ...lineup[4], model: members[0].model, sku: "sku-0" }]) {
    await assert.rejects(authorizeLineup(withdrawal(), row.sku === "sku-0" ? [row] : [...members, row]));
  }
  await assert.rejects(portfolioTicket(withdrawal().prompt + "？", signal, assert.fail, withdrawal()), Clarify);
  await assert.rejects(portfolioTicket(withdrawal().prompt, signal, read, withdrawal()));
});

test("promotion selection independently verifies every authorized brand member including exclusions", async () => {
  const rows = [...members, { sku: "z", model: "OTHER-200", brand: "乙牌" }];
  const ticket = await promotionTicket(promotionPrompt, signal, rosterReader(rows), shortlist());
  const task = await use(ticket, promoModules(), promotionPrompt);
  assert.deepEqual(task.models, []);
  assert.deepEqual(task.study.ctx.participants.members, []);
  assert.equal(task.study.ctx.participants.roster.length, 2);
  const data = { version, provenance: { snapshot_id: scope.snapshot, weekly_version },
    promotion_selection: { version, scope, channel, question_id: "PS-02", weekly_edition: { version: weekly_version, weeks },
      ...task.args.promotion_selection, members: members.toReversed().map(m => ({ ...m, role: "own" })),
      candidate_skus: ["sku-1"], excluded_skus: ["sku-0"] } };
  assert.equal(verifyParticipants(task, data).size, 0);
  data.promotion_selection.members.pop();
  data.promotion_selection.excluded_skus = [];
  assert.throws(() => verifyParticipants(task, data), /participants/);
  await assert.rejects(use(ticket, promoModules(), promotionPrompt), Clarify);
});

test("promotions bind separate four-week selection and offers, retaining shared controls and zero budgets", async () => {
  for (const input of [shortlist(), offers()]) {
    const calls = [];
    const ops = { modules: promoModules(), classify: assert.fail, pick: assert.fail, read(tool, args) {
      calls.push(args);
      if (args.view === "portfolio") return rosterReader(offerRows)(tool, args);
      throw Error("stop at planned query");
    } };
    await assert.rejects(dispatchConfirmedPromotion(input.prompt, signal, ops, input), /stop at planned query/);
    assert.deepEqual(calls, [{ category_code, version, channel, view: "portfolio", portfolio_focus: "overview", weeks: 4 },
      input.request]);
    await assert.rejects(dispatchConfirmedPricing(input.prompt, signal, ops, input), Clarify);
    assert.equal(calls.length, 2);
  }
});

test("a shortlist cannot be reused as an offer, widened, renamed, or passed across studies", async () => {
  for (const change of [f => f.request.weeks = 1, f => f.request.week = "26W50",
    f => f.request.promotion_selection.brand = "乙牌", f => f.request.promotion_selection.objective = "unknown",
    f => f.request.promotion_brief = offers().request.promotion_brief, f => f.prompt += " XA-305Z(E)",
    f => f.request.channel = "平台电商", f => f.request.market = "多门冰箱"]) {
    const input = shortlist();
    change(input);
    await assert.rejects(promotionTicket(input.prompt, signal, assert.fail, input), Clarify);
  }
  await assert.rejects(promotionTicket(promotionPrompt, signal, read, shortlist()));
  await assert.rejects(promotionTicket(promotionPrompt, signal, rosterReader([]), shortlist()), Clarify);
  const different = members.map(m => ({ ...m, brand: "乙牌" }));
  await assert.rejects(promotionTicket(promotionPrompt, signal, rosterReader(different), shortlist()), Clarify);
  const untrusted = new Map([["PS-02", { match: () => 2, args: () => ({
    channel, view: "promotion_plan", weeks: 4, promotion_selection: shortlist().request.promotion_selection,
  }) }]]);
  await assert.rejects(dispatch(promotionPrompt, signal, {
    modules: untrusted, read: assert.fail, classify: assert.fail, participants: shortlist(),
  }), /授权/);
  const token = await promotionTicket(promotionPrompt, signal, rosterReader(members), shortlist());
  await assert.rejects(use(token, modules(), promotionPrompt), Clarify);
  const rename = await promotionTicket(promotionPrompt, signal, rosterReader(members), shortlist());
  await assert.rejects(use(rename, promoModules(r => r.promotion_selection.brand = "乙牌"), promotionPrompt), /participants/);
  for (const change of [r => r.promotion_brief.duration_weeks = 4, r => delete r.promotion_brief.seller_budget_cny,
    r => r.promotion_brief.items[1].sibling = "sku-0", r => r.promotion_brief.items[0].discounts[0].seller_cny = "40"]) {
    const ticket = await promotionTicket(offerPrompt, signal, rosterReader(offerRows), offers());
    await assert.rejects(use(ticket, promoModules(change), offerPrompt), /participants/);
  }
});

test("named participant and control must both resolve uniquely from the independent portfolio", async () => {
  for (const rows of [members, [...offerRows, { ...members[0], sku: "duplicate" }],
    offerRows.map(row => row.sku === "sku-1" ? { ...row, model: "XB-400Y" } : row)]) {
    await assert.rejects(promotionTicket(offerPrompt, signal, rosterReader(rows), offers()), Clarify);
  }
  const input = offers();
  input.prompt = input.prompt.replace("XA-305Z(E)", "甲牌305");
  await assert.rejects(promotionTicket(input.prompt, signal, assert.fail, input), Clarify);
});
