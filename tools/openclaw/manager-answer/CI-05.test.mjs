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
    "买这款图啥", "消费者自己提到了什么购买理由", "什么差异可能左右最终选择", "这款入选门槛是什么"]) {
    assert.equal(study.match({ ...ctx, prompt }), 2, prompt);
  }
  assert.equal(study.match({ ...ctx, prompt: "客户看上它哪一点" }), 1);
  for (const prompt of ["哪些对手也是备选", "小厨房家庭适合买吗", "它有哪些备选竞品", "这款有啥卖点",
    "卖点怎么讲能让人下单", "小美372有啥不足", "买家用完怎么评价", "销量为什么降了", "为什么买的人少了", "谁进了竞品榜"]) {
    assert.equal(study.match({ ...ctx, prompt }), 0, prompt);
  }
  assert.equal(study.match({ models: [model, "AA-420"], prompt: "这两款消费者为什么选它" }), 0);
});

test("use the full profile only, request clarification before dropping an explicit constraint", () => {
  assert.deepEqual(args, { sku: "小美372", category_code: category, lookup: "model", profile_type: "purchase_decision" });
  assert.equal(Object.hasOwn(study.args({ ...ctx, category: undefined }), "category_code"), false);
  for (const change of [{ models: [] }, { models: ["a", "b"] }, { channels: ["平台电商", "专业电商"] },
    { channel: "专业电商" }, { dates: ["近四周"] }, { dimension: { axis: "宽" } }, { prompt: "预算3000元" },
    { prompt: "不看嵌入" }]) {
    assert.throws(() => study.args({ ...ctx, ...change }), Clarify);
  }
});

function sample({ buyer = false, empty = false } = {}) {
  const scope = { project_id: "p", instance: "i", category_code: category, source_id: "s", snapshot: "snap",
    fact_manifest_hash: "a".repeat(64) };
  const data = { version: "v", scope, status: empty ? "unavailable" : "partial", gaps: [],
    provenance: { snapshot_id: "snap", evidence: [] },
    report: { title: "本款购买决策", focus: "建议核实选择方向。", findings: [] } };
  function add(label, detail, path, confidence = "observed") {
    const ref = "E" + data.provenance.evidence.length;
    data.provenance.evidence.push({ evidence_id: ref, excerpt: detail, field_path: "/purchase_decision/" + path });
    data.report.findings.unshift({ label, detail, confidence, evidence_refs: [ref] });
  }
  const point = { code: "p", name: "双系统", node: "P" };
  const response = { point, quotes: [{ evidence_id: "source", excerpt: "双系统" }] };
  const factors = [];
  function factor(stage, role, label, name, task, scene) {
    const i = factors.length;
    const need = { node: "n" + i, number: "q" + i, role, factor: name, tasks: [{ name: task }],
      scenes: [{ name: scene }], audiences: [], criteria: [{ standard: name, responses: i === 2 ? [response] : [] }] };
    factors.push({ stage, confidence: "conditional", need });
    add(label + " · " + name, task, "factors/" + i, "conditional");
  }
  if (!empty) {
    factor("shortlist", "核心选购因素", "可能影响入选", "安装", "嵌入橱柜", "小户型");
    factor("compare", "重点比较因素", "值得比较", "净化", "除菌", "在意串味");
    factor("compare", "重点比较因素", "值得比较", "串味", "独立循环", "在意串味");
    factor("other", "配套因素", "其他选购关注", "耗电", "控制电费", "日常");
  }
  const reasons = [], choices = [];
  if (buyer) {
    const source = { sku: "a", phase: "reason", topic: "安装", stance: "counter", evidence_id: "r",
      confidence: "verified", quote: "不能装", excerpt: "🧊不能装", offset: 1 };
    reasons.push({ sku: "a", phase: "reason", topic: "安装", topic_known: 1, counter: 1, sources: [source] });
    add("消费者自述购买理由", source.topic + source.quote, "direct/reasons/0");
    for (const chosen of ["a", "b"]) {
      const quote = "选" + chosen;
      choices.push({ own: "a", competitor: "b", quote, choice_quote: quote, chosen, evidence_id: chosen });
      add("具名选择记录", (chosen === "a" ? "选择本款" : "选择记录中的另一款") + quote,
        "direct/choices/" + (choices.length - 1));
    }
  } else if (!empty) {
    add("实际购买动机待核", "缺少原评与具名记录", "direct", "coverage");
  }
  data.purchase_decision = { question_id: "CI-05", method_version: "1.0", source_methods: { "CI-04": "1.0", "PR-05": "1.0" },
    version: "v", scope: { ...scope }, status: data.status, product: { node: "sku", sku: "a", brand: "小美", model },
    factors, points: { p: { ...point } }, direct: { reasons, choices }, gaps: [] };
  return data;
}

test("prioritize the same task over shared scene, retain stage and original findings", () => {
  const data = sample();
  const [missing, other, smell, clean, gate] = data.report.findings;
  const result = present(data);
  assert.deepEqual(result.subjects, [model]);
  assert.deepEqual(result.primary, [gate, clean]);
  assert.deepEqual(result.optional, [smell, other]);
  assert.equal(present(data, "怕串味为什么买").primary[0], smell);
  assert.equal(present(data, "小厨房为什么买").primary[0], gate);
  assert.equal(present(data, "怕电费高，会为什么买").primary[0], other);
  assert.equal(present(data, "除菌", { ...args, sku: "小美 xx-372a（s）" }).primary[0], clean);
  assert.throws(() => present(data, "要制冰，为什么会买"), Clarify);
  assert.throws(() => present(data, "必须省电又要嵌入，为什么买"), Clarify);
  assert.deepEqual(present(data, "实际下单原因是什么").primary, [missing]);
  assert.deepEqual(present(sample({ empty: true })).primary, []);
});

test("buyer evidence remains separate, including selection of the alternative", () => {
  const data = sample({ buyer: true });
  const [declined, accepted, review] = data.report.findings;
  const { primary, optional } = present(data, "消费者原话提到为什么放弃了吗");
  assert.deepEqual(primary, [declined, review]);
  assert.deepEqual(optional, [accepted]);
  assert.equal(present(data, "购买理由").primary[2], review);
  assert.deepEqual(present(data, "关于安装的买家原话").primary, [review]);
  assert.throws(() => present(data, "关于省电的买家原话"), Clarify);
  assert.throws(() => present(data, "老年人为什么会买"), Clarify);
});

test("reject mismatched scope, factor, identity, citation and unverified buyer evidence", () => {
  for (const sku of ["小美37", "小美3720", "小王372", "XX-372A", "XX-372A(X)"]) {
    assert.throws(() => present(sample(), ctx.prompt, { ...args, sku }), /回执/);
  }
  for (const corrupt of [
    d => { d.scope.project_id = "wrong"; }, d => { d.version = "different"; },
    d => { d.source_methods["CI-04"] = "2"; }, d => { d.status = "unavailable"; },
    d => { d.factors[1].stage = "shortlist"; }, d => { d.points.p.node = "other"; },
    d => { d.direct.reasons[0].sources[0].confidence = "uncertain"; },
    d => { d.direct.reasons[0].sources[0].offset = 2; },
    d => { d.direct.choices[0].chosen = "other"; },
    d => { d.direct.choices[0].chosen = "b"; },
    (_, data) => { data.report.findings[0].detail = "捏造引文"; },
    (_, data) => { data.provenance.evidence[0].field_path = "/purchase_decision/factors/1"; },
  ]) {
    const data = sample({ buyer: true });
    corrupt(data.purchase_decision, data);
    assert.throws(() => present(data), /回执/);
  }
});
