import assert from "node:assert/strict";
import test from "node:test";

import study from "./studies/CI-01.mjs";
import { Clarify } from "./task.mjs";

const context = (prompt, fields) => ({prompt, category: "REFRIGERATOR", dates: [], models: [], channels: [], ...fields});
const args = study.args(context("容声冰箱重点面向哪些家庭？"));

test("CI-01 binds a registered brand, including colloquial requests and category-first wording", () => {
  for (const [prompt, brand] of [
    ["容声冰箱重点面向哪些家庭？", "容声"],
    ["请帮我看看，海尔的冰箱是给谁用的？", "海尔"],
    ["美的冰箱在服务哪类人？", "美的"],
    ["冰箱这块，美菱瞄准谁？", "美菱"],
    ["说说卡萨帝冰箱的目标客群", "卡萨帝"],
    ["容声冰箱的人群画像，大家有什么共同需求？", "容声"],
  ]) {
    assert.equal(study.match(context(prompt)), 2, prompt);
    assert.deepEqual(study.args(context(prompt)), {category_code: "REFRIGERATOR", brand,
      profile_type: "consumer_audience", limit: 5});
  }
  assert.equal(study.args(context("海信电视适合谁？", {category: "TV"})).category_code, "TV");
});

test("CI-01 leaves single products, buyer research, market maps, campaigns and rival strategy alone", () => {
  for (const prompt of ["这款冰箱适合谁", "美菱冰箱主要布局在哪些价带、面向谁？",
    "海尔冰箱用户怎么评价品牌？", "容声冰箱实际购买者有哪些人群？", "哪些冰箱需求组合已形成规模，谁在满足它们？",
    "面向哪些家庭做容声冰箱的宣传方案", "容声冰箱主打哪些产品价值", "冰箱哪些价值战场竞争最集中？",
    "容声冰箱给哪些人做促销方案？", "冰箱里哪类人群有哪些需求，关联多大市场？"]) {
    assert.equal(study.match(context(prompt)), 0, prompt);
  }
  assert.equal(study.match(context("容声505面向谁", {models: ["容声505"]})), 0);
});

test("CI-01 never drops requested restrictions or guesses a brand", () => {
  for (const prompt of ["冰箱主要面向谁", "我们冰箱适合谁", "海尔和美菱冰箱的目标人群", "美的冰箱和空调面向哪些家庭",
    "容声冰箱线上用户画像", "海尔冰箱只看高端系列，卖给谁", "容声冰箱3000元以内主要面向谁", "容声冰箱主要面向哪些家庭，海尔呢"]) {
    assert.throws(() => study.args(context(prompt)), Clarify, prompt);
  }
  for (const fields of [{category: undefined}, {channels: ["平台电商", "专业电商"]}, {dates: ["最近四周"]},
    {dimension: {axis: "宽"}}, {models: ["容声505"]}]) {
    assert.throws(() => study.args(context("容声冰箱面向谁", fields)), Clarify);
  }
});

function receipt() {
  const product = {brand: "容声", model: "型号甲", sku: "A"};
  const group = {audience: {code: "H", name: "家庭"}, skus: ["A"], cases: [
    {sku: "A", audience: {local: "L", tags: [{code: "H"}]}, question_node: "q", factor: "用电", tasks: []},
  ]};
  const signal = {code: "H", name: "家庭", sku: "A", model: "型号甲", coverage: 1, breadth: "single",
    question_node: "q", factor: "用电", local_audience: "L", task: null};
  const page = {brand: "容声", question_id: "CI-01", method_version: "1.0", source_methods: {"CI-04": "1.0"},
    basis: "authorized_category_models", scope: {category_code: "REFRIGERATOR", snapshot: "s"},
    buyer_profile_status: "unavailable", version: "v", offset: 0, next_offset: null, total_skus: 1, members: {A: {product}},
    audiences: [group], no_common_audience_skus: [], no_question_skus: []};
  return {version: "v", brand_audience: page, audience_focus: {method_version: "1.1", groups: [signal], overlap_skus: []},
    report: {findings: [{label: "资料覆盖", detail: "覆盖", evidence_refs: ["a"]},
      {label: "家庭", detail: "单款线索", evidence_refs: ["b"]}]},
    provenance: {snapshot_id: "s", evidence: [{evidence_id: "a", field_path: "/brand_audience", excerpt: "覆盖"},
      {evidence_id: "b", field_path: "/audience_focus/groups/0", excerpt: "单款线索"}]}};
}

test("CI-01 selects original findings only and accepts validated legacy receipts", () => {
  const data = receipt();
  const selected = study.present(data, {args});
  assert.equal(selected.primary[0], data.report.findings[0]);
  assert.equal(selected.primary[1], data.report.findings[1]);
  assert.deepEqual(selected.subjects, []);
  delete data.audience_focus;
  data.provenance.evidence[0].field_path = "/brand_audience/no_common_audience_skus";
  data.provenance.evidence[1].field_path = "/brand_audience/audiences/0";
  assert.equal(study.present(data, {args}).primary[1], data.report.findings[1]);
});

test("CI-01 can summarize an unclassified range without inventing an audience", () => {
  const data = receipt();
  Object.assign(data.brand_audience, {no_common_audience_skus: ["A"], no_question_skus: ["A"], audiences: []});
  data.audience_focus.groups = [];
  data.report.findings.pop();
  const result = study.present(data, {args});
  assert.deepEqual(result.primary, data.report.findings);
  assert.match(result.actions[0], /未归类/);
});

test("CI-01 rejects swapped objects, incomplete totals, unsupported examples and misdirected citations", () => {
  for (const corrupt of [
    d => d.brand_audience.brand = "海尔", d => d.brand_audience.scope.category_code = "TV",
    d => d.brand_audience.version = "old", d => d.brand_audience.offset = 5, d => d.brand_audience.total_skus = 9,
    d => d.brand_audience.no_common_audience_skus.push("A"), d => d.brand_audience.audiences[0].skus.push("A"),
    d => d.audience_focus.groups[0].model = "错款", d => d.audience_focus.groups[0].question_node = "q2",
    d => d.audience_focus.groups[0].task = "跨题任务", d => d.audience_focus.groups[0].coverage = 9,
    d => d.audience_focus.overlap_skus.push("A"), d => d.provenance.evidence[1].field_path = "/brand_audience",
    d => d.report.findings[1].detail = "替换内容", d => d.report.findings[1].evidence_refs = ["a"],
  ]) {
    const data = receipt();
    corrupt(data);
    assert.throws(() => study.present(data, {args}), /回执/, String(corrupt));
  }
});
