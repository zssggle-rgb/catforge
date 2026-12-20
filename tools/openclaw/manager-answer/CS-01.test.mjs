import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import study from "./studies/CS-01.mjs";
import { Clarify } from "./task.mjs";

const ctx = (prompt, overrides = {}) => ({ prompt, models: ["样牌500"], ...overrides });

test("CS-01 recognises priority changes without taking profile, campaign or comparison questions", () => {
  for (const prompt of ["面对小厨房家庭，样牌500哪个卖点应放在首位？", "样牌500卖点怎么排，哪些该弱化？",
    "样牌500先打哪个卖点", "样牌500现在最该讲什么", "样牌500咱们先说啥？",
    "样牌500首屏留什么", "样牌500哪个卖点打头？", "样牌500怕串味的人先讲啥"]) {
    assert.ok(study.match(ctx(prompt)) > 0, prompt);
  }
  for (const prompt of ["样牌500主打什么", "样牌500有啥卖点", "样牌500宣传能否兑现", "谁适合买样牌500",
    "样牌500优势和短板", "样牌500宣传方案先讲什么", "写个样牌500脚本，先讲什么", "卖点调整后销量涨了吗",
    "样牌500下一代要突出哪些卖点", "样牌500为什么会进入备选", "样牌500在投的卖点怎么排的？",
    "样牌500做个短视频口播，先说啥", "样牌500宣传计划怎么先讲卖点"]) {
    assert.equal(study.match(ctx(prompt)), 0, prompt);
  }
  assert.equal(study.match(ctx("两款卖点怎么排", { models: ["A", "B"] })), 0);
  for (const prompt of ["开会先讲什么？", "我的演讲标题写什么？", "汇报优先说啥？"])
    assert.equal(study.match(ctx(prompt, { models: [] })), 0);
  assert.equal(study.match(ctx("这款先讲什么？", { models: [] })), 2);
  assert.equal(study.match(ctx("卖点怎么排？", { models: [] })), 2);
});

test("CS-01 distinguishes changing a proposition from describing it, pricing or measuring effects", () => {
  for (const model of ["美菱502", "BCD-502EXAMPLE(E)"]) {
    const request = question => ctx(model + question, { models: [model] });
    for (const prompt of ["主卖点怎么调？", "主卖点该怎么调？", "主卖点要不要换？", "主卖点怎么调整？",
      "核心卖点应该如何优化", "主卖点需不需要换个说法", "主卖点换不换？", "卖点排序咋调？",
      "主卖点到底要不要改", "该不该换主卖点", "要不要换主卖点", "主卖点是否需要调整"]) {
      const input = request(prompt);
      assert.equal(study.match(input), 2, input.prompt);
      assert.equal(study.args(input).sku, model);
    }
    for (const prompt of ["主卖点是什么？", "这款的主卖点有哪些", "现在主打什么", "怎么调价",
      "主卖点没变，价格怎么调？", "主卖点怎么调价？", "主卖点调整后效果怎么样？", "主卖点换了有用吗",
      "主卖点调完销量提升了多少？", "主卖点换过以后转化怎么样", "宣传方案里主卖点怎么调？",
      "主卖点换了，怎么做传播方案？"]) assert.equal(study.match(request(prompt)), 0, prompt);
    assert.throws(() => study.args(request("不需要制冰，主卖点要不要换？")), Clarify);
    assert.deepEqual(study.args(request("只看串味，主卖点要不要换？")).message_focus.topics, ["串味"]);
  }
});

test("CS-01 clarifies exclusions before lookup and preserves affirmative needs", () => {
  for (const condition of ["不需要制冰", "家里不囤货", "家里没有老人", "家里没老人", "不用讲串味",
    "先别讲嵌入", "小厨房但不考虑嵌入", "只关注容量，制冰就算了", "老人除外", "家里并不常囤菜"]) {
    const prompt = "样牌500，" + condition + "，卖点怎么排？";
    assert.equal(study.match(ctx(prompt)), 2);
    assert.throws(() => study.args(ctx(prompt)), Clarify, prompt);
  }
  for (const [condition, topic] of [["担心串味", "串味"], ["不想串味", "串味"], ["厨房不大", "小厨房"],
    ["厨房空间不大", "小厨房"], ["家里囤货", "囤货"], ["担心不同食材串味", "串味"], ["三侧无缝真平嵌", "嵌入"]]) {
    assert.deepEqual(study.args(ctx("样牌500，" + condition + "，首屏先讲什么？")).message_focus.topics, [topic]);
  }
});

test("CS-01 keeps joint conditions, model suffixes and explicit choices", () => {
  assert.deepEqual(study.args(ctx("面对小厨房家庭，样牌500哪个卖点应放在首位？")), {
    sku: "样牌500", lookup: "model", profile_type: "message_strategy",
    message_focus: { topics: ["小厨房"], terms: ["小厨房"], audience: null },
  });
  assert.deepEqual(study.args(ctx("BCD-500Q12 面向爱囤菜的老人，怕串味，先说啥？", {
    models: ["BCD-500Q12"], category: "REFRIGERATOR",
  })), { sku: "BCD-500Q12", lookup: "model", profile_type: "message_strategy", category_code: "REFRIGERATOR",
    message_focus: { topics: ["囤货", "串味"], terms: ["囤菜", "串味"], audience: "老人" } });
  assert.equal(study.args(ctx("样牌500选购问题q2先打哪个卖点")).focus_need, "Q2");
  for (const input of [{ models: [] }, { models: ["A", "B"] }, { channels: ["平台电商"] },
    { dates: ["近四周"] }, { dimension: { value: "0" } }]) {
    assert.throws(() => study.args(ctx("样牌500哪个卖点放在首位", input)), Clarify);
  }
  for (const prompt of ["面向露营家庭，卖点怎么排", "除了小厨房，先讲什么", "Q1和Q3哪项先讲", "柜宽80cm先讲什么",
    "针对母婴和老人分别讲啥", "只讲杀菌，卖点怎么排", "小厨房或串味先说啥", "小厨房和杀菌先讲什么",
    "别提串味，讲嵌入", "不关心囤货，先说啥", "小户型卖点怎么排", "Q3A先讲哪项", "只要Q0的卖点",
    "选购问题3先推什么", "Q1不要了，卖点怎么排", "样牌500（E）卖点怎么排", "样牌500-E哪个卖点先讲"])
    assert.throws(() => study.args(ctx(prompt)), Clarify, prompt);
  const locked = study.args(ctx("BCD-505Q50CZLBD（E）只看Ｑ３，关注串味，卖点怎么排？",
    { models: ["BCD-505Q50CZLBD(E)"] }));
  assert.equal(locked.focus_need, "Q3");
  assert.deepEqual(locked.message_focus.terms, ["串味"]);
});

const request = study.args(ctx("样牌500的卖点怎么排？"));
function receipt() {
  const scope = { category_code: "REFRIGERATOR", project_id: "example", snapshot: "snap" };
  const route = { need_number: "Q1", need_node: "n1", criterion_node: "c1", concern: "宽度",
    local_audiences: { A: "小户型家庭" }, audiences: [], scenes: [{ node: "kitchen", name: "橱柜预留" }],
    benefits: [{ point_codes: ["S1", "S2"], benefit: "便于嵌入" }], prerequisites: ["量尺寸"] };
  const sources = {}, findings = [], evidence = [];
  const messages = ["首位候选", "辅助", "弱化", "暂缓"].map((label, i) => {
    const name = ["嵌入", "小占地", "合作背书", "净味率"][i];
    const detail = name + "，原句" + i + "。小户型家庭，橱柜预留。量尺寸，便于嵌入。";
    sources[i] = { evidence_id: String(i), kind: "selling_point", value: "原句" + i };
    evidence.push({ evidence_id: "E" + (i + 1), field_path: "/strategy/messages/" + i, excerpt: detail });
    findings.push({ label: label + " · " + name, detail, confidence: "coverage", evidence_refs: ["E" + (i + 1)] });
    return { action: ["lead", "support", "deemphasize", "hold"][i], order: i + 1, proposed_angle: "便于嵌入",
      routes: i === 2 ? [] : [structuredClone(route)], confidence: i === 3 ? "pending" : "limited", reason: "量尺寸",
      point: { code: "S" + (i + 1), name, node: "node" + i, quotes: [{ evidence_id: String(i), excerpt: "原句" + i }],
        specifications: [], evidence_scope: i === 3 ? "check_parameters" : "manufacturer_only" } };
  });
  const summary = "建议先讲宽度。量尺寸 量尺寸";
  evidence.push({ evidence_id: "E5", field_path: "/summary", excerpt: summary });
  const gaps = ["正确复述人数除以有效答题人数，分母为零时不评价。"];
  evidence.push({ evidence_id: "E6", field_path: "/strategy/gaps/0", excerpt: gaps[0] });
  const follow_ups = [
    { question: "这款的首位卖点怎么选？", answer: summary, evidence_refs: ["E5", "E1"] },
    { question: "为什么不先讲另一项？", answer: "「小占地」量尺寸", evidence_refs: ["E1", "E2"] },
    { question: "怎么验证卖点调整？", answer: gaps[0], evidence_refs: ["E6"] },
  ];
  const product = { model: "BCD-500X", brand: "样牌", node: "p1", sku: "demo" };
  const message_focus = structuredClone(request.message_focus);
  const reviews = messages.map((m, i) => {
    const fields = { product_node: product.node, point_node: m.point.node,
      need_node: i === 2 ? null : "n1", criterion_node: i === 2 ? null : "c1",
      audience_ids: i === 2 ? [] : ["A"], scene_nodes: i === 2 ? [] : ["kitchen"],
      source_ids: [String(i)], limits: [], suggestion: i < 2 ? "量尺寸" : null };
    const input = ["v1", scope, product, null, message_focus, "selected", fields, m, [sources[i]], findings[i].detail];
    const serialized = JSON.stringify(input, (_, v) => v && typeof v === "object" && !Array.isArray(v)
      ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v);
    return { ...fields, binding: createHash("sha256").update(serialized).digest("hex") };
  });
  return { version: "v1", scope, status: "draft", analysis_id: "test-id", gaps, follow_ups, summary, report: { findings },
    provenance: { evidence, snapshot_id: "snap" },
    strategy: { version: "v1", scope: { ...scope }, status: "draft", review_status: "pending", question_id: "CS-01",
      method_version: "1.1", product, selection: "selected", reviews, focus_need: null,
      message_focus, messages, sources, gaps, unmapped_originals: [] } };
}

test("CS-01 returns original findings only, retaining a hold ahead of lower-priority material", () => {
  const data = receipt(), out = study.present(data, { args: request });
  assert.deepEqual(out.subjects, ["BCD-500X"]);
  assert.equal(out.primary.length, 4);
  assert.equal(study.verify(data, { args: request }), true);
  [0, 3, 1, 2].forEach((index, i) => assert.equal(out.primary[i], data.report.findings[index]));
  assert.ok(out.actions.every(a => a.startsWith("建议")));
  const s = data.strategy;
  data.status = s.status = "unavailable";
  data.summary = "在所选条件下暂不推荐首位卖点。无对应资料。";
  s.selection = "missing";
  data.gaps = s.gaps = ["无对应资料。"];
  data.report.findings = s.messages = s.reviews = data.follow_ups = data.provenance.evidence = [];
  assert.deepEqual(study.present(data, { args: request }).primary, []);
});

test("CS-01 rejects unrelated receipts, untraceable evidence and unsupported leads", () => {
  for (const mutate of [
    d => d.strategy.product.model = "BCD-5000X", d => d.strategy.product.brand = "别牌",
    d => d.strategy.version = "v2", d => d.strategy.scope.snapshot = "other", d => d.strategy.focus_need = "Q2",
    d => d.strategy.message_focus.topics.push("囤货"), d => d.strategy.sources[0].value = "无关文本",
    d => d.summary += "可以无条件安装", d => d.strategy.messages[0].routes[0].scenes[0].name = "另一个场景",
    d => d.strategy.messages[0].routes[0].scenes = [], d => d.strategy.messages[0].routes[0].benefits = [],
    d => d.strategy.messages[0].point.quotes = [], d => d.strategy.messages[0].point.evidence_scope = "check_parameters",
    d => d.report.findings[0].detail += "无条件适配", d => d.provenance.evidence[0].field_path = "/strategy/messages/1",
    d => d.strategy.messages[0].routes[0].criterion_node = "c2", d => d.strategy.reviews[0].scene_nodes = ["store"],
    d => d.strategy.messages[0].routes[0].need_node = "n2", d => d.strategy.reviews[0].suggestion = "绝对无缝",
    d => d.strategy.reviews.reverse(), d => d.strategy.messages[0].routes[0].upstream_support = "单位待核",
    d => d.report.findings[0].evidence_refs = ["E2"], d => d.strategy.sources[0].value = "原句0另有前提",
    d => d.report.findings[0].detail = d.provenance.evidence[0].excerpt = d.report.findings[0].detail + "无需留缝",
    d => d.follow_ups[1].answer = "改过之后销量就会上升", d => d.follow_ups[1].evidence_refs[1] = "E3",
    d => d.follow_ups.reverse(), d => d.follow_ups[2].question = "换一个问题",
  ]) {
    const d = receipt();
    mutate(d);
    assert.throws(() => study.present(d, { args: request }), /回执/);
  }
});

test("CS-01 binds the original goal, selected question and version even when the point is unchanged", () => {
  const good = receipt();
  for (const args of [{ ...request, version: "v2" }, { ...request, focus_need: "Q2" },
    { ...request, profile_type: "campaign_plan" }, { ...request, sku: "样牌500(E)" }])
    assert.throws(() => study.verify(good, { args }), /回执/);
  assert.throws(() => study.verify(good, ctx("样牌500 Q3 先讲什么？", { args: request })), /回执/);
  assert.throws(() => study.verify(good, ctx("样牌500只看串味，先讲什么？", { args: request })), /回执/);
});
