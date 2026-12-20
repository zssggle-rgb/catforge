import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { plan, Clarify } from "./task.mjs";
import { dispatch, dispatchConfirmedPricing } from "./dispatch.mjs";
import { captureReceipt } from "./follow-binding.mjs";
import { pricingTicket } from "./confirmed-pricing.mjs";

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

// Synthetic single-week portfolio with no observations. Exercise the full
// BA-04 verifier including its page/roster identities, not a mock verifier.
function hash(value) {
  const sorted = (_, v) => v && typeof v === "object" && !Array.isArray(v) ?
    Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v;
  return createHash("sha256").update(JSON.stringify(value, sorted)).digest("hex");
}

function portfolio() {
  const totals = expected_cells => ({ expected_cells, observed_cells: 0, observed_skus: 0,
    units_cells: 0, revenue_cells: 0, units: null, revenue: null });
  const sum = { channel, current: totals(2), previous: totals(0), evidence_sha256: hash([]), growth: { matched_skus: 0 } };
  const products = members.map(({ sku }) => ({ sku, evidence_ids: [] }));
  const page = { channel, own: sum, market: sum, product_count: 2, products, next_offset: null, band_changes: null,
    previous_units_share_pct: null, previous_revenue_share_pct: null, current_units_share_pct: null, current_revenue_share_pct: null,
    order: products.map(p => ({ sku: p.sku, product_sha256: hash(p), evidence_sha256: hash([]),
      first_positive_week: null, first_positive_evidence_id: null, units_delta: null, revenue_delta: null })),
    reporting_groups: ["matched", "current_only", "previous_only", "incomplete", "unseen"].map(status => ({
      status, skus: status === "unseen" ? members.map(m => m.sku) : [], previous: totals(0),
      current: totals(status === "unseen" ? 2 : 0), evidence_sha256: hash([]) })),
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
  const coverage = { members: 2 };
  const payload = { scope, version, question_id: "BA-04", method_version: "1.1", selection, brand: null,
    portfolio_focus: "overview", limitations: [], limit: 5, offset: 0, windows: { current: ["26W50"], previous: [] },
    weekly_edition: { version: weekly_version, weeks: ["26W50"] }, market_members_sha256: hash(members),
    portfolio_coverage: coverage, market_coverage: coverage, category_coverage: coverage,
    members, channels: [page], roster: members.map(m => ({ ...m, member_sha256: hash(m) })) };
  const query = { ...selection, week: null, weeks: 1, compare_week: null, channel, category_code, dimension: "market",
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
  await assert.rejects(issue(confirmation(), portfolio), Clarify);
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
