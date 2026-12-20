import assert from "node:assert/strict";
import test from "node:test";

import study from "./studies/CS-01.mjs";
import { Clarify } from "./task.mjs";

const ctx = (prompt, overrides = {}) => ({ prompt, models: ["样牌500"], ...overrides });

test("CS-01 recognises priority changes without taking profile, campaign or comparison questions", () => {
  for (const prompt of ["面对小厨房家庭，样牌500哪个卖点应放在首位？", "样牌500卖点怎么排，哪些该弱化？",
    "样牌500先打哪个卖点", "样牌500现在最该讲什么", "样牌500咱们先说啥？"]) {
    assert.ok(study.match(ctx(prompt)) > 0, prompt);
  }
  for (const prompt of ["样牌500主打什么", "样牌500有啥卖点", "样牌500宣传能否兑现", "谁适合买样牌500",
    "样牌500优势和短板", "样牌500宣传方案先讲什么", "写个样牌500脚本，先讲什么", "卖点调整后销量涨了吗",
    "样牌500下一代要突出哪些卖点", "样牌500为什么会进入备选"]) {
    assert.equal(study.match(ctx(prompt)), 0, prompt);
  }
  assert.equal(study.match(ctx("两款卖点怎么排", { models: ["A", "B"] })), 0);
});

test("CS-01 keeps joint conditions, model suffixes and explicit choices", () => {
  assert.deepEqual(study.args(ctx("面对小厨房家庭，样牌500哪个卖点应放在首位？")), {
    sku: "样牌500", lookup: "model", profile_type: "message_strategy", message_focus: { topics: ["小厨房"], audience: null },
  });
  assert.deepEqual(study.args(ctx("BCD-500Q12 面向爱囤菜的老人，怕串味，先说啥？", {
    models: ["BCD-500Q12"], category: "REFRIGERATOR",
  })), { sku: "BCD-500Q12", lookup: "model", profile_type: "message_strategy", category_code: "REFRIGERATOR",
    message_focus: { topics: ["囤货", "串味"], audience: "老人" } });
  assert.equal(study.args(ctx("样牌500选购问题q2先打哪个卖点")).focus_need, "Q2");
  for (const input of [{ models: [] }, { models: ["A", "B"] }, { channels: ["平台电商"] },
    { dates: ["近四周"] }, { dimension: { value: "0" } }]) {
    assert.throws(() => study.args(ctx("样牌500哪个卖点放在首位", input)), Clarify);
  }
  for (const prompt of ["面向露营家庭，卖点怎么排", "除了小厨房，先讲什么", "Q1和Q3哪项先讲", "柜宽80cm先讲什么",
    "针对母婴和老人分别讲啥", "只讲杀菌，卖点怎么排"]) assert.throws(() => study.args(ctx(prompt)), Clarify);
});

const request = study.args(ctx("样牌500的卖点怎么排？"));
function receipt() {
  const scope = { category_code: "REFRIGERATOR", project_id: "example", snapshot: "snap" };
  const route = { need_number: "Q1", concern: "宽度", local_audiences: { A: "小户型家庭" }, audiences: [],
    scenes: [{ name: "橱柜预留" }], benefits: [{ point_codes: ["S1"], benefit: "便于嵌入" }], prerequisites: ["量尺寸"] };
  const sources = {}, findings = [], evidence = [];
  const messages = ["首位候选", "辅助", "弱化", "暂缓"].map((label, i) => {
    const name = ["嵌入", "小占地", "合作背书", "净味率"][i];
    const detail = name + "，原句" + i + "。小户型家庭，橱柜预留。量尺寸，便于嵌入。";
    sources[i] = { evidence_id: String(i), kind: "selling_point", value: "原句" + i };
    evidence.push({ evidence_id: "E" + i, field_path: "/strategy/messages/" + i, excerpt: detail });
    findings.push({ label: label + " · " + name, detail, evidence_refs: ["E" + i] });
    return { action: ["lead", "support", "deemphasize", "hold"][i], order: i + 1, proposed_angle: "便于嵌入",
      routes: i === 2 ? [] : [structuredClone(route)], confidence: i === 3 ? "pending" : "limited",
      point: { code: "S" + (i + 1), name, node: "node" + i, quotes: [{ evidence_id: String(i), excerpt: "原句" + i }],
        evidence_scope: i === 3 ? "check_parameters" : "manufacturer_only" } };
  });
  evidence.push({ evidence_id: "summary", field_path: "/summary", excerpt: "建议先讲宽度。" });
  return { version: "v1", scope, status: "draft", summary: "建议先讲宽度。", report: { findings },
    provenance: { evidence, snapshot_id: "snap" },
    strategy: { version: "v1", scope: { ...scope }, status: "draft", review_status: "pending", question_id: "CS-01",
      method_version: "1.1", product: { model: "BCD-500X", brand: "样牌" }, focus_need: null,
      message_focus: { topics: [], audience: null }, messages, sources, unmapped_originals: [] } };
}

test("CS-01 returns original findings only, retaining a hold ahead of lower-priority material", () => {
  const data = receipt(), out = study.present(data, { args: request });
  assert.deepEqual(out.subjects, ["BCD-500X"]);
  assert.equal(out.primary.length, 4);
  [0, 1, 3, 2].forEach((index, i) => assert.equal(out.primary[i], data.report.findings[index]));
  assert.ok(out.actions.every(a => a.startsWith("建议")));
  const s = data.strategy;
  data.status = s.status = "unavailable";
  data.summary = "暂不推荐首位卖点";
  data.report.findings = s.messages = [];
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
  ]) {
    const d = receipt();
    mutate(d);
    assert.throws(() => study.present(d, { args: request }), /回执/);
  }
});
