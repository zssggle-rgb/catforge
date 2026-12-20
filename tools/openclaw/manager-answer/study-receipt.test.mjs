import test from "node:test";
import assert from "node:assert/strict";

import { managerCard } from "../feishu-expert/card.mjs";
import { renderAnswer } from "./contract.mjs";
import { studyCatalog } from "./study.mjs";
import { acceptStudy } from "./study-receipt.mjs";
import { checkNamedBrands } from "./study-kit.mjs";

const category = "REFRIGERATOR";
const version = "frozen";
const scope = { instance: "private-instance", project_id: "p", source_id: "src",
  category_code: category, snapshot: "snap", fact_manifest_hash: "manifest" };
const product = { model: "AB-301X", brand: "品牌甲" };
const peer = { model: "CD-301Z", brand: "品牌乙" };
const channel = "平台电商";

function task(question, args = {}, present, models = []) {
  const { tool, skill } = studyCatalog[question];
  args = { category_code: category, ...args };
  const prompt = "核对当前范围";
  const ctx = { question, category, prompt, args, models };
  const adapter = { present: present ?? ((data, context) => {
    assert.equal(context, ctx);
    return { subjects: [], primary: data.report.findings.slice(0, 1), optional: data.report.findings.slice(1) };
  }) };
  return { question, args, prompt, tool, skill, models, id: "one", study: { ctx, adapter } };
}

// Same serialization as brief.Writer, including a literal zero and an escaped
// JSON pointer. No production data, evidence excerpt or host access is needed.
function receipt(extra = {}) {
  const findings = ["在观察范围内。", "交集为零。"].map((detail, i) => ({
    label: i ? "交集" : "覆盖", detail, confidence: i ? "observed" : "coverage",
    evidence_refs: ["E" + (i + 1)], internal: "private-field",
  }));
  return {
    schema_version: "1.2", analysis_id: "original", generation: "rules", version, reply: null,
    report: { title: "测试研究", context: "按授权名单统计。", findings, focus: "核对口径。" },
    summary: "当前观察结果。", gaps: ["缺周待核。"], raw: [{ "A/B~": 0 }],
    provenance: { snapshot_id: scope.snapshot, weekly_version: null,
      evidence: findings.map((row, i) => ({ evidence_id: row.evidence_refs[0], excerpt: row.detail,
        field_path: i ? "/raw/0/A~1B~0" : "/raw", source: "private-source" })) },
    follow_ups: ["覆盖？", "交集？", "复查？"].map(question => ({ question, answer: "沿用原版。",
      evidence_refs: ["E2"], raw_row_id: "private-row" })), ...extra,
  };
}

const map = () => receipt({ market_map: { question_id: "MR-03", scope: { ...scope }, version } });

// Exercise the common receipt boundary with an independent selection. These
// fixtures do not enable an unimplemented MCP request or create permission.
const weekly_version = "ledger";
function specialized(row) {
  const result = receipt(row);
  result.provenance.weekly_version = weekly_version;
  return result;
}

function pin(query, members) {
  query.study.ctx.participants = structuredClone({
    question: query.question, request: query.args, version, weekly_version, scope, members,
  });
}

test("a promotion shortlist is a different receipt from the confirmed offers", () => {
  const selection = { brand: product.brand, objective: "volume" };
  const query = task("PS-02", {channel, view: "promotion_plan", promotion_selection: selection});
  pin(query, []);
  const weeks = ["26W47", "26W48", "26W49", "26W50"];
  query.study.ctx.participants.roster = [{...product, sku: "A"}];
  query.study.ctx.participants.weeks = [...weeks];
  const report = { question_id: "PS-02", channel, version, scope, weekly_edition: {version: weekly_version, weeks},
    ...selection, candidate_skus: ["A"], excluded_skus: [], members: [{...product, sku: "A", role: "own"}] };
  const data = specialized({promotion_selection: report});
  assert.deepEqual(acceptStudy(query, data).subjects, []);
  assert.throws(() => acceptStudy(query, specialized({promotion_plan: report})), /inconsistent/);
  assert.throws(() => acceptStudy(query, {...data, promotion_plan: {}}), /inconsistent/);
  assert.throws(() => acceptStudy(task("MR-03"), {...map(), promotion_selection: {}}), /inconsistent/);
  query.args.promotion_selection.brand = "别牌";
  report.brand = "别牌";
  report.members[0].brand = "别牌";
  assert.throws(() => acceptStudy(query, data), /inconsistent/);
});

test("only the confirmed promotion branch can present the selected model and sibling", () => {
  const members = [product, peer].map((p, i) => ({ ...p, sku: ["A", "B"][i], role: "own", requested: p.model }));
  const subjects = members.map(p => p.model);
  const offer = {sku: "A", sibling: "B"};
  const promotion_brief = {items: [offer]};
  const query = task("PS-02", {channel, view: "promotion_plan", promotion_brief},
    d => ({subjects, primary: d.report.findings}), subjects);
  pin(query, members);
  const weeks = ["26W47", "26W48", "26W49", "26W50"];
  const period = {expected_weeks: 4, first_week: weeks[0], last_week: weeks.at(-1)};
  const common = {version, scope, channel, weekly_edition: {version: weekly_version, weeks}};
  const baseline = {...common, question_id: "PS-01", product: members[0], sibling: members[1],
    baseline: period, sibling_baseline: period};
  const plan = { ...common, question_id: "PS-02", brief: promotion_brief, portfolio_windows: {current: weeks},
    items: [{offer, model: product.model, portfolio_sku: {sku: "A"}, baseline}] };
  const data = specialized({promotion_plan: structuredClone(plan)});
  assert.deepEqual(acceptStudy(query, data).subjects, subjects);
  assert.throws(() => acceptStudy(query, {...data, promotion_selection: {}}), /inconsistent/);
  data.promotion_plan.items[0].baseline.sibling.sku = "C";
  assert.throws(() => acceptStudy(query, data), /inconsistent/);
});

test("a named ladder binds the independently selected SKU and original brand before presentation", () => {
  const member = { ...product, sku: "A", role: "own", in_brand_scope: true };
  let presentations = 0;
  const query = task("PS-03", {channel, view: "pricing_ladder"}, d => {
    presentations++;
    return {subjects: [product.model], primary: d.report.findings};
  }, [product.model]);
  query.prompt = "品牌甲 AB-301X 的价格体系";
  pin(query, [{...product, sku: "A", role: "own", requested: product.model}]);
  const data = specialized({ pricing_ladder: { question_id: "PS-03", scope, version,
    channel, week: "26W50", weekly_edition: {version: weekly_version}, members: {A: member} } });
  assert.deepEqual(acceptStudy(query, data).subjects, [product.model]);
  member.sku = "B";
  assert.throws(() => acceptStudy(query, data), /inconsistent/);
  member.sku = "A";
  query.prompt = "品牌乙，型号是 AB-301X";
  assert.throws(() => acceptStudy(query, data), /品牌与完整型号/);
  delete query.study.ctx.participants;
  assert.throws(() => acceptStudy(query, data), /inconsistent/);
  assert.equal(presentations, 1);
});

test("a portfolio receipt cannot pass common checks using another channel's members", () => {
  const query = task("PI-03", { channel, view: "portfolio_plan", weeks: 4 });
  const business = { question_id: "BA-04", scope, version, selection: {}, weekly_edition: {version: weekly_version},
    windows: { current: ["26W47", "26W48", "26W49", "26W50"] }, members: [],
    channels: [{ channel, own: {channel}, market: {channel}, products: [] }] };
  const data = specialized({ portfolio_plan: { question_id: "PI-03", channel, layout_week: "26W50",
    version, scope, business, roles: [] } });
  assert.deepEqual(acceptStudy(query, data).subjects, []);
  business.channels[0].own.channel = "专业电商";
  assert.throws(() => acceptStudy(query, data), /inconsistent/);
});

test("a valid pointer to the wrong market is rejected before presentation", () => {
  const data = map();
  data.market_map.markets = [{ name: "甲", count: 3 }, { name: "乙", count: 3 }];
  data.report.findings[0].label = "甲";
  const item = data.provenance.evidence[0];
  item.field_path = "/market_map/markets/0";
  let calls = 0;
  const request = task("MR-03");
  request.study.adapter.verify = (d, ctx) => {
    assert.equal(ctx.question, "MR-03");
    const key = d.provenance.evidence[0].field_path.split("/").at(-1);
    return d.market_map.markets[key].name === d.report.findings[0].label;
  };
  request.study.adapter.present = d => {
    calls++;
    return { subjects: [], primary: d.report.findings };
  };
  acceptStudy(request, data);
  item.field_path = "/market_map/markets/1";
  assert.throws(() => acceptStudy(request, data), /inconsistent/);
  request.study.adapter.verify = async () => true;
  assert.throws(() => acceptStudy(request, data), /inconsistent/);
  request.study.adapter.verify = async () => { throw Error("invalid asynchronous verifier"); };
  assert.throws(() => acceptStudy(request, data), /inconsistent/);
  assert.equal(calls, 1);
});

test("bind context once, expose only original fields and exact PICK choices in the card", () => {
  const data = map();
  const bound = acceptStudy(task("MR-03"), data);
  assert.equal(bound.source, data.analysis_id);
  assert.equal(bound.version, version);
  assert.equal(bound.focus, data.report.focus);
  assert.equal(bound.options[0].confidence, "observed");
  assert.deepEqual(bound.sections[0].evidence_refs, ["E1"]);
  assert.equal(bound.report, renderAnswer(bound, "伪造报告").report);
  assert.doesNotMatch(JSON.stringify(bound), /private-|field_path/);
  const selected = renderAnswer(bound, "PICK 1 1 3");
  assert.ok(selected.exact);
  assert.deepEqual(selected.followUps[0], { question: "复查？", answer: "沿用原版。" });
  assert.equal(selected.action, data.report.focus);
  const card = JSON.stringify(managerCard(selected));
  for (const phrase of [data.summary, data.report.context, ...data.gaps, ...data.report.findings.map(x => x.detail)])
    assert.ok(card.includes(phrase));
  assert.doesNotMatch(card, /private-|evidence_refs|field_path|E1|E2/);
  assert.doesNotMatch(renderAnswer(bound, "PICK 1 1 3\n另作承诺").text, /交集为零|另作承诺/);
});

test("disambiguate both unnumbered market-size views and reject wrong brand, channel or week", () => {
  const windows = { current: ["26W02"], previous: ["26W01"] };
  const common = { scope, channels: [{ channel }], windows };
  const size = receipt({ ...common, dimension: "market", coverage: {} });
  const portfolio = receipt({ ...common, members: [], portfolio_coverage: {}, market_coverage: {} });
  const sizeTask = task("MR-04", { channel, weeks: 1, week: "2026W02", compare_week: "26W01" });
  const portfolioTask = task("BA-04", { view: "portfolio", channel });
  assert.equal(acceptStudy(sizeTask, size).question, "MR-04");
  assert.equal(acceptStudy(portfolioTask, portfolio).question, "BA-04");
  assert.throws(() => acceptStudy(sizeTask, portfolio));
  assert.throws(() => acceptStudy(portfolioTask, size));
  for (const args of [{ view: "portfolio" }, { brand: "品牌甲" }, { channel: "专业电商" },
    { weeks: 2 }, { week: "26W03" }, { compare_week: "26W02" }])
    assert.throws(() => acceptStudy(task("MR-04", args), size));
  const brand = receipt({ question_id: "MR-02", brand_position: {
    question_id: "MR-01", scope, version, brand_name: "品牌甲", windows } });
  assert.equal(acceptStudy(task("MR-02", { brand: "品牌甲" }), brand).question, "MR-02");
  assert.throws(() => acceptStudy(task("MR-02", { brand: "品牌乙" }), brand));
});

test("reject a stale or ambiguous topic, bad evidence, model-generated prose and invalid recommendations", () => {
  for (const mutate of [
    d => d.market_map.question_id = "MR-05", d => d.question_id = "MR-04",
    d => d.market_map.version = "old", d => d.market_map.scope.category_code = "TV",
    d => d.market_map.weekly_version = "new", d => d.provenance.snapshot_id = "other",
    d => d.scope = { ...scope, project_id: "other" }, d => d.generation = "client_ai",
    d => d.status = "choose_model", d => d.reply = {}, d => d.schema_version = "future",
    d => delete d.analysis_id, d => d.provenance.evidence.pop(), d => d.report.findings[0].detail = "翻倍",
    d => d.report.findings[1].evidence_refs = [], d => d.provenance.evidence[1].evidence_id = "E1",
    d => d.follow_ups[2].evidence_refs.push("unknown"), d => d.follow_ups.pop(),
    d => d.follow_ups[1].question = d.follow_ups[0].question, d => d.gaps = [null],
    d => d.gaps = ["超".repeat(7000)], d => d.summary = "",
    ...["raw", "/constructor", "/__proto__", "/raw/1", "/raw/length", "/raw/0/~2", "/reply"]
      .map(path => d => d.provenance.evidence[1].field_path = path),
  ]) {
    const data = map();
    mutate(data);
    assert.throws(() => acceptStudy(task("MR-03"), data), /inconsistent study receipt/);
  }
  for (const bad of [{ tool: "get_sku_profile" }, { skill: "unknown" }, { args: { version: "old" } }])
    assert.throws(() => acceptStudy({ ...task("MR-03"), ...bad }, map()));
});

test("the adapter cannot copy, duplicate, rewrite or substitute facts, headlines or promises", () => {
  for (const override of [
    row => ({ primary: [{ ...row }] }), row => ({ optional: [row] }), () => ({ headline: "额外事实" }),
    row => ({ primary: [Object.assign(row, { label: "换个说法" })] }),
    row => ({ primary: [Object.assign(row, { detail: "改为上升" })] }),
    ...["核实", "建议核实\n新增一段", "建议加价3元", "建议调价保证增量", "建议全渠道一定跟进"]
      .map(action => () => ({ actions: [action] })),
  ]) {
    const invalid = task("MR-03", {}, ({ report: { findings: [row] } }) =>
      ({ subjects: [], primary: [row], ...override(row) }));
    assert.throws(() => acceptStudy(invalid, map()));
  }
});

test("keep a paged directory distinct from the full scope and reject a mixed result on a shared tool", () => {
  const data = map();
  Object.assign(data.market_map, { offset: 0, next_offset: 10, selection: { channel } });
  const q = task("MR-03", { channel });
  assert.match(acceptStudy(q, data).report, /明细已分页/);
  assert.throws(() => acceptStudy(task("MR-03", { channel: "专业电商" }), data));
  assert.throws(() => acceptStudy(task("MR-03", { offset: 10 }), data));
  const layout = { question_id: "PR-04", scope, version, channel };
  const demand = { question_id: "CI-03", scope, version };
  const both = receipt({ product_layout: layout, consumer_map: demand });
  assert.throws(() => acceptStudy(task("PR-04", { channel }), both));
  assert.throws(() => acceptStudy(task("CI-03"), both));
});

test("single-product views keep graph identities, even if the summary has no model name", () => {
  for (const [question, key] of Object.entries({
    "PR-06": "benchmark", "CI-05": "purchase_decision", "CS-01": "strategy",
    "CS-02": "campaign", "CS-03": "content_script", "PS-01": "price_adjustment",
  })) {
    const item = { question_id: question, scope, version, [key === "benchmark" ? "market" : "product"]: product };
    const data = receipt({ [key]: item });
    const args = { [key === "price_adjustment" ? "own" : "sku"]: "品牌甲301" };
    const q = task(question, args, d => ({
      subjects: [product.model], primary: d.report.findings,
    }), ["品牌甲301"]);
    assert.match(acceptStudy(q, data).report, /品牌甲 AB-301X/);
    item.question_id = "PR-05";
    assert.throws(() => acceptStudy(q, data));
  }
});

test("distinguish unsupported claims from an actual empty result and retain every limitation", () => {
  const data = map();
  data.provenance.evidence = [];
  data.report.findings = [];
  data.follow_ups = [];
  data.summary = "当前证据不足。";
  const response = renderAnswer(acceptStudy(task("MR-03"), data), "PICK 0 1 0");
  assert.ok(response.exact);
  assert.deepEqual(response.followUps, []);
  assert.match(response.text, /暂无可核对的研究发现/);
  assert.match(response.text, /缺周待核/);
  assert.doesNotMatch(JSON.stringify(managerCard(response)), /你可能还想问/);
});

test("bind full product, alias, exact suffix and nested market scope without confusing the upstream study", () => {
  const data = receipt({ question_id: "MR-06", position: { scope, version, question_id: "MR-05", product,
    weekly_edition: { version: "weekly" }, retail: [{ channel }] } });
  data.provenance.weekly_version = "weekly";
  const single = (sku, model = product.model) => task("MR-06", { sku, channel }, d => ({
    subjects: [model], primary: d.report.findings, headline: d.report.title,
    actions: ["建议核实参照份额。", "建议核对渠道。"],
  }), [sku]);
  const bound = acceptStudy(single("品牌甲 301L"), data);
  assert.match(bound.report, /AB-301X/);
  assert.ok(bound.report.includes(data.summary));
  assert.equal(renderAnswer(bound, "PICK 0 2 2").action, "建议核对渠道。");
  assert.equal(acceptStudy(single(product.model), data).subjects[0], product.model);
  for (const value of ["品牌乙301", "品牌甲3010", "AB-301Y"]) assert.throws(() => acceptStudy(single(value), data));
  assert.throws(() => acceptStudy(single(product.model, "AB-301Y"), data));
  data.provenance.weekly_version = "stale";
  assert.throws(() => acceptStudy(single(product.model), data));
});

test("bind each brand to its complete model even when the request looks up the bare code", () => {
  const data = receipt({ question_id: "MR-05", scope, product });
  const from = prompt => {
    const q = task("MR-05", { sku: product.model }, d => ({
      subjects: [product.model], primary: d.report.findings,
    }), [product.model]);
    q.prompt = q.study.ctx.prompt = prompt;
    return acceptStudy(q, data);
  };
  for (const phrase of ["品牌甲 AB-301X", "查一下品牌甲ＡＢ－３０１Ｘ", "冰箱 AB-301X",
    "请分析 AB-301X", "上周 AB-301X", "专业电商 AB-301X", "顾客为什么选择 AB-301X",
    "我想知道 AB-301X", "想了解品牌甲 AB-301X", "品牌甲 型号 AB-301X", "品牌甲（AB-301X）",
    "冰箱品牌甲 AB-301X", "品牌甲，型号为 AB-301X", "品牌甲冰箱，型号是 AB-301X"]) {
    assert.equal(from(phrase).subjects[0], product.model);
  }
  for (const phrase of ["乙牌AB-301X", "请分析品牌乙 AB-301X", "品牌甲 AB-301X 与乙牌 AB-301X",
    "品牌乙冰箱 AB-301X", "别牌的 AB-301X", "OTHER AB-301X", "品牌乙：AB-301X", "品牌乙（AB-301X）",
    "品牌乙 型号 AB-301X", "品牌乙 型号：AB-301X", "品牌乙 冰箱 型号 AB-301X",
    "乙牌型号为 AB-301X", "乙牌 型号是 AB-301X", "乙牌，型号：AB-301X", "乙牌，型号 是：AB-301X",
    "乙牌（型号为 AB-301X）", "乙牌冰箱，款号为 AB-301X", "乙牌，机型是 AB-301X"]) {
    assert.throws(() => from(phrase), /品牌与完整型号/, phrase);
  }
  data.product = { model: product.model, brand: null };
  assert.throws(() => from("品牌甲 AB-301X"), /品牌与完整型号/);
  assert.equal(from("AB-301X").subjects[0], product.model);
});

test("comparison clauses bind the brand before and after selecting a model", () => {
  const products = new Map([["AB-301X", "品牌甲 AB-301X"], ["CD-402Y", "品牌乙 CD-402Y"]]);
  for (const phrase of ["参考品牌乙", "对标品牌乙", "参考款品牌乙", "对标款品牌乙", "对手品牌乙", "参照品牌乙",
    "以品牌乙", "拿品牌乙"]) {
    const prompt = "专业电商，" + phrase + "，型号为 CD-402Y 做对照，升级品牌甲 AB-301X";
    checkNamedBrands(prompt, products);
    for (const [from, to] of [["品牌乙", "品牌甲"], ["品牌甲", "品牌乙"]])
      assert.throws(() => checkNamedBrands(prompt.replace(from, to), products), /核对/, prompt);
  }
  for (const name of ["以品牌乙", "拿品牌乙", "甲以品牌乙"])
    assert.throws(() => checkNamedBrands(name + " CD-402Y 如何迭代？", products), /核对/);
  assert.throws(() => checkNamedBrands("以XY CD-402Y为对标，如何迭代？", products), /核对/);
  for (const prefix of ["我方", "本品", "现款", "改进", "改造", "我方的", "对手的", "我品的", "竞品的"]) {
    checkNamedBrands(prefix + "品牌甲 AB-301X", products);
    assert.throws(() => checkNamedBrands(prefix + "品牌乙 AB-301X", products), /核对/);
  }
});

test("sibling role words never replace explicit brand checks", () => {
  const products = new Map([["XY-505B", "样牌 XY-505B"], ["XY-600C", "样牌 XY-600C"]]);
  for (const role of ["同门", "同品牌款", "兄弟款"]) {
    const prompt = "冰箱样牌 XY-505B 专业电商降5%保销额，比较" + role;
    for (const label of ["", "样牌", " 样牌", "的样牌", "型号为样牌"]) {
      checkNamedBrands(prompt + label + " XY-600C", products);
      if (label) assert.throws(() => checkNamedBrands(prompt + label.replace("样牌", "错牌") + " XY-600C", products), /核对/);
    }
    assert.throws(() => checkNamedBrands(prompt + "样牌 XY-600C、错牌 XY-600C", products), /核对/);
    assert.throws(() => checkNamedBrands("甲" + role + "样牌 XY-600C", products), /核对/);
  }
});

test("full model comparisons bind both brands while preserving the connector", () => {
  const products = new Map([["AB-301X", "品牌甲 AB-301X"], ["CD-402Y", "品牌乙 CD-402Y"]]);
  for (const verb of ["放弃", "放弃了", "买了", "选择了", "选了"]) {
    checkNamedBrands("用户" + verb + "品牌甲 AB-301X 的原因是什么？", products);
    assert.throws(() => checkNamedBrands("用户" + verb + "品牌乙 AB-301X 的原因是什么？", products), /核对/);
  }
  for (const connector of ["vs.", "VS", "和", "对比"]) {
    checkNamedBrands("AB-301X " + connector + " CD-402Y", products);
    checkNamedBrands("品牌甲（AB-301X） " + connector + " 品牌乙：CD-402Y", products);
    assert.throws(() => checkNamedBrands("品牌甲 AB-301X " + connector + " 品牌甲：CD-402Y", products), /核对/);
  }
});

test("BA-06 compact evidence resolves against the brief. PI-02 keeps both roles and the comparison version", () => {
  const data = receipt({ scope, question_id: "BA-06", compact: true, manager_report: "本款需要先核实。",
    identity: product });
  data.provenance.evidence.forEach((row, i) => row.field_path = "/report/findings/" + i + "/detail");
  const diagnosis = task("BA-06", { own: product.model }, d => ({ subjects: [product.model],
    primary: d.report.findings, headline: d.manager_report }), [product.model]);
  assert.equal(acceptStudy(diagnosis, data).headline, data.manager_report);
  const pair = receipt({ scope, iteration_plan: { scope, version, question_id: "PI-02", comparison: {
    scope, version, question_id: "CR-06", own: { definition: { product } }, competitor: { definition: { product: peer } },
  } } });
  const two = task("PI-02", { own: product.model, competitor: peer.model }, d => ({
    subjects: [product.model, peer.model], primary: d.report.findings,
  }), [peer.model, product.model]);
  assert.equal(acceptStudy(two, pair).question, "PI-02");
  pair.iteration_plan.comparison.version = "old";
  assert.throws(() => acceptStudy(two, pair));
  pair.iteration_plan.comparison.version = version;
  pair.iteration_plan.comparison.own.definition.product = peer;
  assert.throws(() => acceptStudy(two, pair));
});
