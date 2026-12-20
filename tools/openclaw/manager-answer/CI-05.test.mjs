import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";

import study from "./studies/CI-05.mjs";
import { Clarify } from "./task.mjs";

const model = "XX-372A(S)";
const category = "REFRIGERATOR";
const ctx = { prompt: "小美372为什么入选？", models: ["小美372"], category };
const args = study.args(ctx);
const present = (data, prompt = ctx.prompt, request = args) => study.present(data, { prompt, args: request });

test("recognize purchase motives without taking other studies", () => {
  for (const prompt of ["顾客为什么会把容声505列入备选？", "小美372为啥不买", "购买理由有哪些",
    "买这款图啥", "消费者自己提到了什么购买理由", "什么差异可能左右最终选择", "这款入选门槛是什么",
    "什么情况会放弃", "有没有买家原话", "买家选择记录", "凭啥买它",
    "为什么选小美372而不是小冰？", "为什么最终选择小美372？",
    "用户放弃容声505的原因是什么？", "买美菱502的人看中它什么？"]) {
    assert.equal(study.match({ ...ctx, prompt }), 2, prompt);
  }
  assert.equal(study.match({ ...ctx, prompt: "客户看上它哪一点" }), 1);
  for (const prompt of ["哪些对手也是备选", "小厨房家庭适合买吗", "它有哪些备选竞品", "这款有啥卖点",
    "卖点怎么讲能让人下单", "小美372有啥不足", "买家用完怎么评价", "销量为什么降了", "为什么买的人少了", "谁进了竞品榜",
    "买美菱502的人是什么画像？", "用户放弃容声505的原因是什么，帮我写文案", "买美菱502的人使用后评价怎样？"]) {
    assert.equal(study.match({ ...ctx, prompt }), 0, prompt);
  }
  assert.equal(study.match({ models: [model, "AA-420"], prompt: "这两款消费者为什么选它" }), 0);
});

test("use the full profile only, request clarification before dropping an explicit constraint", () => {
  assert.deepEqual(args, { sku: "小美372", category_code: category, lookup: "model", profile_type: "purchase_decision" });
  assert.equal(Object.hasOwn(study.args({ ...ctx, category: undefined }), "category_code"), false);
  for (const change of [{ models: [] }, { models: ["a", "b"] }, { channels: ["平台电商", "专业电商"] },
    { channel: "专业电商" }, { dates: ["近四周"] }, { dimension: { axis: "宽" } }, { prompt: "预算3000元" },
    { prompt: "不看嵌入" }, { prompt: "为什么放弃小美372", models: ["放弃小美372"] },
    { prompt: "消费者不需要安装，为什么会买" }, { prompt: "上半年有买家原话吗" },
    { prompt: "三季度的具名取舍" }, { prompt: "近半年的购买理由" }]) {
    assert.throws(() => study.args({ ...ctx, ...change }), Clarify);
  }
});

// Independent synthetic Writer fixture. pytest also feeds the SDK output from a real in-memory session.
function sign(data) {
  const { version, scope, summary, status, purchase_decision, report, follow_ups, provenance } = data;
  const body = ["suggestions-v1", "PurchaseDecisionData", { version, scope, summary, status, purchase_decision },
    { sku: "a", category_code: category, displayed_summary: null, profile_type: "purchase_decision" },
    report, follow_ups, provenance.evidence];
  const json = JSON.stringify(body, (_, value) => value && typeof value === "object" && !Array.isArray(value)
    ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a < b ? -1 : 1)) : value);
  data.analysis_id = createHash("sha256").update(json).digest("hex");
  return data;
}

function sample({ buyer = false, empty = false, second = false, outcomes } = {}) {
  const scope = { project_id: "p", instance: "i", category_code: category, source_id: "s", snapshot: "snap",
    fact_manifest_hash: "a".repeat(64) };
  const summary = buyer ? "有已核原评和具名记录。" : "暂无购买理由原评和具名选择记录。";
  const data = { schema_version: "1.2", generation: "rules", version: "v", scope, summary,
    status: empty ? "unavailable" : "partial", gaps: ["同版范围有限"], follow_ups: [],
    provenance: { snapshot_id: "snap", evidence: [] },
    report: { title: buyer ? "购买决策" : model + " · 暂未取得买家原话", context: "仅限同版。",
      focus: "建议核实选择方向。", findings: [] } };
  function cite(excerpt, path, source) {
    const id = "E" + (data.provenance.evidence.length + 1);
    data.provenance.evidence.push({ evidence_id: id, excerpt, source, field_path: "/purchase_decision/" + path });
    return id;
  }
  function add(label, detail, path, source, confidence = "observed") {
    const refs = [cite(detail, path, source)];
    data.report.findings.push({ label, detail, confidence, evidence_refs: refs });
    return refs;
  }
  const point = { code: "p", name: "双系统", node: "P" };
  const response = { point, quotes: [{ evidence_id: "source", excerpt: "双系统" }] };
  const factors = [];
  function factor(stage, role, label, name, task, scene) {
    const i = factors.length;
    const need = { node: "n" + i, number: "q" + i, role, factor: name, tasks: [{ name: task }],
      scenes: [{ name: scene }], audiences: [], criteria: [{ position: 1, code: "C1", node: "C" + i,
        standard: name, local_audiences: {}, responses: i === 2 ? [response] : [] }] };
    factors.push({ stage, confidence: "conditional", need });
    const path = "factors/" + i;
    const refs = add(label + " · " + name, task, path, "同题选购 · " + need.number, "conditional");
    refs.push(cite(name, path + "/need/criteria/0", "本款选择标准"));
    if (i === 2) refs.push(cite("双系统", path + "/need/criteria/0/responses/0/quotes/0", "同题厂家引文"));
    add("选购判断", model + " · " + name, path + "/need", "选购角色 · " + need.number, "conditional");
  }
  const points = {};
  if (!empty) {
    factor("shortlist", "核心选购因素", "可能影响入选", "安装", "嵌入橱柜", "小户型");
    factor("compare", "重点比较因素", "值得比较", "净化", "除菌", "在意串味");
    factor("compare", "重点比较因素", "值得比较", "串味", "双系统", "在意串味");
    factor("other", "配套因素", "其他选购关注", "耗电", "控制电费", "日常");
    points.p = { ...point, quotes: structuredClone(response.quotes), specifications: [] };
  }
  const product = { node: "sku", sku: "a", brand: "小美", model };
  const reasons = [], choices = [], participants = {};
  const period = { start: "2026-01-01", end: "2026-12-31" };
  if (buyer) {
    const source = { sku: "a", phase: "reason", event: "evt", day: "2026-02-01", source: "fixture",
      topic: "安装", stance: "counter", evidence_id: "r", confidence: "verified", quote: "不能装", excerpt: "🧊不能装", offset: 1 };
    reasons.push({ sku: "a", phase: "reason", topic: "安装", denominator: 1, topic_known: 1, support: 0,
      unknown: 0, mixed: 0, counter: 1, sources: [source] });
    add("消费者自述购买理由", "安装 r 不能装", "direct/reasons/0", "购买理由去重事件")
      .push(cite(source.quote, "direct/reasons/0/sources/0", "已核购买原话"));
    participants.a = { ...product, role: "own" };
    participants.b = { node: "competitor", sku: "b", brand: "小冰", model: "AB-100", role: "competitor" };
    if (second) participants.c = { ...participants.b, node: "other", sku: "c", model: "AB-200" };
    for (const chosen of outcomes ?? Object.keys(participants)) {
      const competitor = chosen === "a" ? "b" : chosen;
      const choice_quote = "选" + participants[chosen].model;
      const quote = model + " 与 " + participants[competitor].model + " 对照，" + choice_quote;
      choices.push({ own: "a", competitor, quote, choice_quote, chosen, evidence_id: chosen,
        day: "2026-05-01", event: "evt" + chosen, source: "fixture" });
      const refs = add("具名选择记录", (chosen === "a" ? "选择本款" : "选择记录中的另一款") + quote,
        "direct/choices/" + (choices.length - 1), "同次比较的选择原句");
      for (const key of ["a", competitor]) refs.push(cite(participants[key].model, "direct/participants/" + key, "授权型号"));
    }
  } else if (!empty) {
    add("直接证据覆盖", summary, "direct", "授权原评及选择记录覆盖", "coverage");
  }
  if (!empty) for (const path of ["direct/reasons", "direct/choices", "direct"]) {
    const question = path + "?";
    data.follow_ups.push({ question, answer: summary, evidence_refs: [cite(summary, path, question)] });
  }
  data.purchase_decision = { question_id: "CI-05", method_version: "1.0", source_methods: { "CI-04": "1.0", "PR-05": "1.0" },
    version: "v", scope: { ...scope }, status: data.status, product, points, factors,
    direct: { reasons, choices, participants, directions: [], review_window: period, selection_window: period },
    gaps: [...data.gaps] };
  return sign(data);
}

test("prioritize same task over shared scene and exclusions, retain stage and original findings", () => {
  const data = sample();
  const [gate, clean, smell, other, missing] = data.report.findings.filter(f => f.label !== "选购判断");
  const result = present(data);
  assert.deepEqual(result.subjects, [model]);
  assert.equal(result.headline, model + " · 安装");
  assert.deepEqual(result.primary, [gate, clean]);
  assert.deepEqual(result.optional, [smell, other]);
  assert.equal(present(data, "怕串味为什么买").primary[0], smell);
  assert.equal(present(data, "小厨房为什么买").primary[0], gate);
  assert.equal(present(data, "怕电费高，会为什么买").primary[0], other);
  assert.equal(present(data, "不关心串味，只看净味").primary[0], clean);
  assert.equal(present(data, "哪些是入选和放弃条件？").primary[0], gate);
  for (const prompt of ["为什么会放弃小美372？", "为什么放弃小美 XX-372A（S）？"]) {
    assert.equal(present(data, prompt).primary[0], gate);
  }
  assert.equal(present(data, "除菌", { ...args, sku: "小美 xx-372a（s）" }).primary[0], clean);
  assert.throws(() => present(data, "要制冰，为什么会买"), Clarify);
  assert.throws(() => present(data, "必须省电又要嵌入，为什么买"), Clarify);
  for (const prompt of ["实际下单原因是什么", "有没有买家原话", "只看入选的消费者原话", "买家入选原话有吗"]) {
    const result = present(data, prompt);
    assert.deepEqual(result.primary, [missing]);
    assert.deepEqual(result.optional, []);
    assert.equal(result.headline, data.report.title);
  }
  assert.deepEqual(present(sample({ empty: true })).primary, []);
});

test("buyer records respect competitor, contrary choice and intent", () => {
  const data = sample({ buyer: true });
  const [review, accepted, declined] = data.report.findings.slice(-3);
  const { primary, optional } = present(data, "消费者原话提到为什么放弃了吗");
  assert.deepEqual(primary, [declined]);
  assert.deepEqual(optional, []);
  assert.equal(present(data, "购买理由").primary[2], review);
  assert.deepEqual(present(data, "关于安装的买家原话").primary, [review]);
  assert.deepEqual(present(data, "与小冰相比，买家原话").primary, [declined]);
  assert.deepEqual(present(data, "为什么买小美372而不是小冰冰箱？").primary, [accepted]);
  assert.deepEqual(present(data, "为什么选小美372而没选小冰？").primary, [accepted]);
  assert.deepEqual(present(data, "为什么选小美372，没选小冰？").primary, [accepted]);
  assert.deepEqual(present(data, "为什么放弃小美372而选择小冰？").primary, [declined]);
  assert.throws(() => present(data, "为什么放弃小美372而选择别家？"), Clarify);
  assert.throws(() => present(data, "为什么选小美372，没选小冰，也没选其他牌？"), Clarify);
  assert.throws(() => present(data, "为什么选小美372，没选另一家冰箱？"), Clarify);
  assert.throws(() => present(data, "为什么买小美372而不是别家冰箱？"), Clarify);
  assert.throws(() => present(data, "与大冰相比，买家原话"), Clarify);
  assert.throws(() => present(data, "关于省电的买家原话"), Clarify);
  assert.throws(() => present(data, "买家的支付意愿"), Clarify);
  assert.throws(() => present(data, "老年人为什么会买"), Clarify);
});

const restrictedBuyers = ["只看大冰的具名选择记录", "和大冰比，买家原话", "买家原话只看对手大冰",
  "买家原话只看竞品大冰", "只看大冰的买家原话", "买家原话只看对手：大冰",
  "大冰的具名选择记录", "和对手大冰比，买家原话", "对照大冰，顾客的原话呢？"];
const restrictedNeeds = ["只看底部散热，顾客为什么会买？", "只看安装和底部散热，顾客为什么会买？",
  "消费者不需要安装，为什么会买？", "上半年有买家原话吗", "只看底部散热的买家原话",
  "不想安装，为什么入选？", "并不打算安装，为什么入选？", "顾客在乎底部散热，为什么会买？",
  "买家为什么为了底部散热下单？",
  ...["仅关注", "只重视", "只在乎", "仅掂量", "只细究"].map(s => "顾客" + s + "底部散热，为什么买？")];

const directed = [
  ["顾客没选小冰的原话", "顾客放弃小冰的原因是什么？", "买家选择本款的原话",
    "顾客没有选择小冰的原话", "买家选中这款的原话", "顾客放弃小冰而选了本款的原话"],
  ["用户放弃小美372的原因是什么？", "顾客选择小冰的原话", "买家没选本款的原话",
    "买家选择另一款的原话", "顾客舍弃本款的原话", "顾客改选小冰的原话"],
];

test("bind the object of choosing or rejecting before selecting any buyer record", () => {
  const data = sample({ buyer: true });
  directed.forEach((prompts, i) => {
    const expected = data.report.findings.at(-2 + i);
    for (const prompt of prompts) {
      const result = present(data, prompt);
      assert.deepEqual(result.primary, [expected], prompt);
      assert.deepEqual(result.optional, [], prompt);
    }
  });
  for (const prompt of ["买家没选大冰的原话", "买家放弃本款又选择本款的原话", "顾客与小冰相比，选它的原话"]) {
    assert.throws(() => present(data, prompt), Clarify, prompt);
  }
  assert.throws(() => present(sample({ buyer: true, outcomes: ["a"] }), "顾客选择小冰的原话"), Clarify);
  assert.throws(() => present(sample({ buyer: true, outcomes: ["b"] }), "顾客没选小冰的原话"), Clarify);
  assert.throws(() => present(sample({ buyer: true, outcomes: ["b"] }), "买家选择本款的原话"), Clarify);
});

test("a buyer or rejection motive needs evidence of that direction, never a shortlist hypothesis", () => {
  const buying = "买小美372的人看中它什么？", abandoning = "用户放弃小美372的原因是什么？";
  for (const prompt of [buying, abandoning]) {
    const result = present(sample(), prompt);
    assert.deepEqual(result.primary.map(x => x.confidence), ["coverage"]);
    assert.deepEqual(result.optional, []);
  }
  const data = sample({ buyer: true });
  const [review, accepted, declined] = data.report.findings.slice(-3);
  assert.deepEqual(present(data, buying).primary, [review, accepted]);
  assert.deepEqual(present(data, abandoning).primary, [declined]);
  assert.deepEqual(present(data, abandoning).optional, []);
  assert.deepEqual(present(data, buying).optional, []);
});

test("do not substitute another buyer, task or interval when a filter cannot be bound", () => {
  const data = sample({ buyer: true });
  const declined = data.report.findings.at(-1);
  for (const prompt of restrictedBuyers) {
    assert.throws(() => present(data, prompt), Clarify, prompt);
    assert.deepEqual(present(data, prompt.replace("大冰", "小冰")).primary, [declined], prompt);
  }
  for (const prompt of restrictedNeeds) assert.throws(() => present(data, prompt), Clarify, prompt);
  assert.throws(() => present(sample({ buyer: true, second: true }), "只看小冰的具名选择记录"), Clarify);
  assert.throws(() => present(data, "不需要安装，只看安装的买家原话"), Clarify);
  assert.throws(() => present(data, "不需要安装，只看买家原话"), Clarify);
  assert.throws(() => present(data, "买家原话只看对手"), Clarify);
  assert.deepEqual(present(data, "和小冰比，只看小冰的具名选择记录").primary, [declined]);
  assert.equal(present(data, "不需要安装，只看串味，为什么会买").primary[0].detail, "双系统");
  assert.equal(present(data, "只看安装和嵌入，顾客为什么会买").primary[0].detail, "嵌入橱柜");
  for (const verb of ["仅关注", "只重视", "只在乎"]) {
    const result = present(data, "顾客" + verb + "串味，为什么会买");
    assert.deepEqual(result.primary.map(x => x.detail), ["双系统"]);
  }
  assert.equal(present(data, "只看安装的买家原话").primary[0].label, "消费者自述购买理由");
  assert.equal(present(data, "只看具名选择记录").primary[0], declined);
});

test("reject mismatches including re-signed invalid business records", () => {
  for (const field of ["directions", "participants", "reasons", "choices"]) {
    const legacy = sample();
    delete legacy.purchase_decision.direct[field];
    assert.throws(() => study.verify(sign(legacy), { args }),
      err => err instanceof Clarify && /旧版|不完整/.test(err.message), field);
  }
  for (const sku of ["小美37", "小美3720", "小王372", "XX-372A", "XX-372A(X)"]) {
    assert.throws(() => present(sample(), ctx.prompt, { ...args, sku }), /回执/);
  }
  for (const corrupt of [
    d => { d.scope.project_id = "wrong"; }, d => { d.version = "different"; },
    d => { d.source_methods["CI-04"] = "2"; }, d => { d.status = "unavailable"; },
    d => { d.factors[1].stage = "shortlist"; }, d => { d.points.p.node = "other"; },
    d => { d.points.p.quotes[0].evidence_id = "other"; },
    d => { d.direct.reasons[0].sources[0].confidence = "uncertain"; },
    d => { d.direct.reasons[0].sources[0].day = "2025-12-31"; },
    d => { d.direct.reasons[0].sources[0].offset = 2; },
    d => { d.direct.reasons[0].denominator = 2; },
    d => { d.direct.reasons[0].counter = 2; },
    d => { d.direct.choices[0].chosen = "other"; },
    d => { d.direct.choices[0].chosen = "b"; },
    d => { d.direct.choices[0].reason = "省电"; },
    d => { d.direct.choices[0].event = d.direct.choices[1].event; },
    d => { d.direct.participants.b.model = "AB-10"; },
    (_, data) => { data.report.findings[0].detail = "捏造引文"; },
    (_, data) => { data.provenance.evidence[0].field_path = "/purchase_decision/factors/1"; },
    (_, data) => { data.follow_ups[0].evidence_refs = data.follow_ups[1].evidence_refs; },
  ]) {
    const data = sample({ buyer: true });
    corrupt(data.purchase_decision, data);
    assert.throws(() => study.verify(sign(data), { args }), /回执/);
  }
});

test("rebuild Writer analysis from original response, including question order, not only reachable pointers", () => {
  for (const corrupt of [
    data => { data.follow_ups[0].answer = "新答案"; },
    data => { data.follow_ups.reverse(); },
    data => { data.analysis_id = "another"; },
    data => { data.report.focus = "新建议"; },
    data => { data.purchase_decision.factors[1].need.tasks[0].name = "串味"; },
    data => { data.provenance.evidence[0].excerpt = data.report.findings[0].detail = "新条件"; },
  ]) {
    const data = sample();
    assert.equal(study.verify(data, { args }), true);
    corrupt(data);
    assert.throws(() => present(data), /回执/);
  }
});

test("route the original request, bind the card and reject unsupported PICK text", {
  skip: !existsSync(new URL("./study-receipt.mjs", import.meta.url)) && "requires the shared #252 entry",
}, async () => {
  const { plan } = await import("./task.mjs");
  const { dispatch } = await import("./dispatch.mjs");
  const { acceptStudy } = await import("./study-receipt.mjs");
  const { renderAnswer } = await import("./contract.mjs");
  const { managerCard } = await import("../feishu-expert/card.mjs");
  // Old profiles predate participant pointers. A new report with dangling
  // participant references must already fail the common pointer check.
  const legacy = sample();
  delete legacy.purchase_decision.direct.directions;
  delete legacy.purchase_decision.direct.participants;
  const prior = await plan("小美372有没有买家原话？");
  assert.throws(() => acceptStudy(prior, sign(legacy)), err => err instanceof Clarify && /旧版/.test(err.message));
  const dangling = sample({ buyer: true });
  delete dangling.purchase_decision.direct.participants;
  assert.throws(() => acceptStudy(prior, sign(dangling)), /inconsistent study receipt/);
  const original = await plan("顾客为什么会把容声505列入备选？");
  assert.equal(original.question, "CI-05");
  assert.equal(original.args.sku, "容声505");
  assert.equal((await plan("用户放弃容声505的原因是什么？")).args.sku, "容声505");
  assert.equal((await plan("买美菱502的人看中它什么？")).args.sku, "美菱502");
  assert.equal((await plan("小美372，用户放弃这款的原因是什么？")).question, "CI-05");
  for (const prompt of ["用户放弃小美372的原因是什么？", "买小美372的人看中它什么？"]) {
    const answer = await dispatch(prompt, new AbortController().signal, {
      modules: new Map([["CI-05", study]]), read: async () => sample(), pick: async () => "PICK 0 1 1",
    });
    assert.match(answer.report, /暂未取得买家原话/);
    assert.doesNotMatch(JSON.stringify(managerCard(answer)), /嵌入橱柜|除菌|双系统/);
  }
  const compared = acceptStudy(await plan("为什么选小美372而不是小冰？"), sample({ buyer: true }));
  assert.match(compared.report, /选择本款/);
  assert.doesNotMatch(compared.report, /选择记录中的另一款/);
  assert.doesNotMatch(compared.report, /不能装|嵌入橱柜/);
  const run = prompt => dispatch("小美372，" + prompt, new AbortController().signal, {
    modules: new Map([["CI-05", study]]), read: async () => sample({ buyer: true }), pick: async () => "PICK 0 1 1",
  });
  for (const prompt of [...restrictedBuyers, ...restrictedNeeds]) await assert.rejects(run(prompt), Clarify, prompt);
  for (const [index, prompts] of directed.entries()) {
    for (const prompt of prompts) {
      const answer = await run(prompt);
      const card = JSON.stringify(managerCard(answer));
      const chosen = [/选择本款/, /选择记录中的另一款/];
      assert.match(answer.report, chosen[index], prompt);
      assert.doesNotMatch(answer.report + card, chosen[1 - index], prompt);
      assert.doesNotMatch(answer.report + card, /不能装|嵌入橱柜/, prompt);
    }
  }
  for (const prompt of restrictedBuyers) {
    const result = await run(prompt.replace("大冰", "小冰"));
    assert.match(result.report, /AB-100/);
    assert.doesNotMatch(result.report, /不能装|嵌入橱柜/);
  }
  const data = sample();
  const inferred = acceptStudy(await plan("顾客为什么会把小美372列入备选？"), data);
  const answer = renderAnswer(inferred, "PICK 9 9 9");
  assert.equal(answer.actionSource, "default");
  assert.match(JSON.stringify(managerCard(answer)), /嵌入橱柜/);
  const only = acceptStudy(await plan("小美372有没有买家原话？"), data);
  const reply = renderAnswer(only, "PICK 0 1 2");
  assert.equal(reply.followUps[0].question, data.follow_ups[1].question);
  assert.doesNotMatch(JSON.stringify(managerCard(reply)), /嵌入橱柜|除菌|双系统/);
  assert.match(reply.report, /暂未取得买家原话/);
});
