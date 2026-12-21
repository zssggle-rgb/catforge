import test from "node:test";
import assert from "node:assert/strict";

import study from "./studies/PR-03.mjs";
import { weekStart } from "./studies/PR-03-verify.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const modules = new Map([["PR-03", study]]);
const route = s => plan(s, () => assert.fail("missed " + s), undefined, modules);
const original = "冰箱产品现在主要在提供哪些价值？每种价值对应多大生意？";
const defaults = { category_code: "REFRIGERATOR", rank_by: "revenue", weeks: 1, view: "solutions" };

test("the original and category-level variants select the real value map", async () => {
  for (const s of [original, "看看冰箱产品价值地图", "冰箱同一种价值有哪些技术和产品方案？各方案覆盖哪些机型、价位和成交规模？",
    "冰箱的共同卖点对应多少成交额", "冰箱产品价值地图，分渠道看销售额和销量",
    "冰箱各个价值卖了多少钱？", "冰箱产品到底在卖什么价值？对应多大生意？",
    "冰箱各产品价值的同款变化，是否受缺报影响", "冰箱产品价值地图，哪些机型成交额最高？",
    "冰箱产品价值地图，哪些价值覆盖的机型销售额最高？"]) {
    const task = await route(s);
    assert.equal(task.question, "PR-03");
    assert.equal(task.tool, "get_product_value_map");
    assert.deepEqual(task.args, defaults);
  }
  for (const s of ["冰箱哪些价值覆盖机型数最多？", "冰箱产品价值地图，哪些价值覆盖机型最多？",
    "冰箱产品价值地图，哪个覆盖的机型最多？", "冰箱哪些价值覆盖了更多机型？",
    "冰箱产品价值地图，按供给广度排，分别看看销量和销额"]) {
    assert.deepEqual((await route(s)).args, { ...defaults, rank_by: "members" }, s);
  }
  assert.deepEqual((await route("冰箱近4周价值覆盖的生意有多大？")).args, { ...defaults, weeks: 4 });
  for (const s of ["冰箱产品价值地图看近四周，按销量排", "冰箱近4周哪些价值覆盖的机型销量最高？",
    "冰箱近四周价值地图按销量排，列出成交额", "冰箱近4周哪些价值卖了多少台？"]) {
    assert.deepEqual((await route(s)).args, { ...defaults, rank_by: "units", weeks: 4 }, s);
  }
  assert.deepEqual((await route("冰箱产品价值地图近四周对比前四周看销量变化")).args,
    { ...defaults, rank_by: "units", weeks: 4 });
  assert.deepEqual((await route("冰箱产品价值地图26W04对比26W02")).args,
    { ...defaults, week: "26W04", compare_week: "26W02" });
  assert.equal(weekStart("26W01"), weekStart("2026W01"));
  assert.equal(weekStart("26W01") - weekStart("25W52"), 604800000);
  assert.ok(Number.isNaN(weekStart("25W53")));
});

test("do not rank observed totals as growth or change", async () => {
  for (const s of ["哪些价值销量增长最多", "销售额增量最高的是哪项", "按销额增长率排序",
    "销量增速排名", "哪些价值的成交额涨得最快", "销量跌幅最大的价值", "哪个变化最大",
    "增幅前五", "按增长量从高到低", "哪些价值新增销量最多", "净增台数第一"]) {
    let calls = 0;
    await assert.rejects(dispatch("冰箱产品价值地图，近4周" + s + "？", new AbortController().signal, {
      modules, read: () => { calls++; },
    }), /本期销额、销量或覆盖款数.*增长/, s);
    assert.equal(calls, 0);
  }
});

test("pin names and codes without guessing synonyms or ignoring an added filter", async () => {
  assert.deepEqual((await route("冰箱价值「分区与灵活收纳」有哪些产品方案？能查哪些机型在用？")).args,
    { ...defaults, value_title: "分区与灵活收纳" });
  assert.deepEqual((await route("冰箱价值编码VALUE1查机型原文")).args,
    { ...defaults, view: "members", value_code: "VALUE1" });
  assert.deepEqual((await route("冰箱价值编码VALUE2和价值编码VALUE1重叠多少？")).args,
    { ...defaults, compare_codes: ["VALUE2", "VALUE1"] });
  for (const extra of ["只看海尔", "不含美的", "不要专业电商", "平台电商", "两渠道合计", "三千元以上",
    "限多门冰箱", "上个月", "近14周", "最近四周对比前三周", "26W04对比26W05", "26W04至26W06",
    "26W54", "价值编码VALUE1和价值编码VALUE1交集", "价值「甲」价值「乙」", "第2页", "只看保鲜"]) {
    let calls = 0;
    await assert.rejects(dispatch(original + extra, new AbortController().signal, {
      modules, read: () => { calls++; },
    }), Clarify, extra);
    assert.equal(calls, 0);
  }
  await assert.rejects(route("产品价值地图"), /品类/);
});

test("a quoted market is a name, and a quoted value is a selector", async () => {
  for (const label of ["产品价值地图", "价值地图", "产品价值", "通用卖点", "共同卖点", "价值图谱", "产品方案"]) {
    for (const marker of ["", "是", "为", "：", ": "]) {
      const prompt = "冰箱市场" + marker + "「" + label + "」的成交规模";
      assert.equal(study.match({ prompt, models: [] }), 0, prompt);
    }
  }
  for (const prompt of ['冰箱基础市场: "价值地图" 销售额', "冰箱基础市场为“产品价值”的成交规模",
    '冰箱细分市场 "通用卖点" 销量', "冰箱细分市场：“共同卖点”的规模"]) {
    assert.equal(study.match({ prompt, models: [] }), 0, prompt);
  }
  for (const marker of ["", "是", "为", "：", ": "]) {
    assert.deepEqual((await route("冰箱价值" + marker + "「分区收纳」的成交规模")).args,
      { ...defaults, value_title: "分区收纳" });
  }
  assert.deepEqual((await route("冰箱产品价值地图")).args, defaults);
  await assert.rejects(route("冰箱市场「甲」的产品价值地图"), /完整品类/);
  await assert.rejects(route("冰箱市场：「甲」的产品价值地图"), /完整品类/);
});

test("leave adjacent buyer, single product, market and layout questions alone", () => {
  for (const prompt of ["哪些人在买冰箱？谁在买", "冰箱消费者需求地图及对应市场空间", "冰箱价值战场有哪些",
    "冰箱产品价值有哪些我方空缺", "冰箱各品牌的市场份额", "冰箱品牌产品价值画像", "冰箱各市场竞争压力",
    "冰箱价值布局有什么薄弱点"]) assert.equal(study.match({ prompt, models: [] }), 0, prompt);
  assert.equal(study.match({ prompt: "容声505产品价值是什么？", models: ["容声505"] }), 0);
});
