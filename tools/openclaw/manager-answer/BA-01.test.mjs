import test from "node:test";
import assert from "node:assert/strict";
import { dispatch } from "./dispatch.mjs";
import { plan, Clarify } from "./task.mjs";
import { hasStudyIntent } from "./study.mjs";
const { default: study } = await import("./studies/BA-01.mjs");

const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));
const original = "容声冰箱增长靠大盘、份额还是产品结构？";
const base = { view: "brand_performance", brand: "容声", category_code: "REFRIGERATOR", weeks: 4 };

test("BA-01 preserves the requested brand and the four-week manager default", async () => {
  for (const prompt of [original, "容声冰箱增长靠什么？", "容声冰箱增长来源是什么？", "最近四周容声冰箱谁拖累了品牌？",
    "容声冰箱销额下滑，哪款拖累最多？", "容声冰箱均价上升靠结构还是同款价格？", "容声冰箱品牌经营表现如何？",
    "容声冰箱增长到底靠啥？", "谁拖累了容声冰箱？", "容声冰箱增长靠大盘还是抢了份额？"]) {
    assert.equal(hasStudyIntent(prompt), true, prompt);
    const task = await route(prompt);
    assert.equal(task.question, "BA-01", prompt);
    assert.equal(task.tool, "get_market_size");
    assert.deepEqual(task.args, base);
  }
  for (const brand of ["美的", "海尔", "西门子", "TCL"]) {
    assert.deepEqual((await route(brand + "冰箱增长靠什么？")).args, { ...base, brand });
    assert.deepEqual((await route("冰箱" + brand + "增长靠什么？")).args, { ...base, brand });
  }
});

test("BA-01 binds one channel, literal market name and complete periods", async () => {
  assert.deepEqual((await route("容声多门冰箱平台电商近两周对比前两周增长靠什么？")).args,
    { ...base, channel: "平台电商", market: "多门冰箱", weeks: 2 });
  assert.deepEqual((await route("容声冰箱市场「厨房」专业电商26W08对比26W04增长靠什么？")).args,
    { ...base, channel: "专业电商", market: "厨房", weeks: 1, week: "26W08", compare_week: "26W04" });
  assert.deepEqual((await route("海尔洗衣机增长靠什么？")).args, { ...base, brand: "海尔", category_code: "WASHER" });
  assert.deepEqual((await route("容声冰箱只看市场「厨房」，增长靠什么？")).args, { ...base, market: "厨房" });
  for (const prompt of ["容声冰箱销量、销额、均价和份额怎样变化？增长或下滑主要来自哪些品类、渠道、系列和产品？",
    "容声冰箱专业电商增长来自大盘还是份额？"]) {
    const channel = prompt.includes("专业电商") ? "专业电商" : undefined;
    const ctx = { prompt, channel, channels: channel ? [channel] : [], category: base.category_code, models: [] };
    assert.equal(study.match(ctx), 2);
    assert.deepEqual(study.args(ctx), { ...base, ...(channel && { channel }) });
  }
});

test("BA-01 unsupported scopes are never widened to a larger denominator", async () => {
  let calls = 0;
  const signal = new AbortController().signal;
  for (const prefix of ["冰箱", "品牌冰箱", "容声", "容声和海尔冰箱", "容声冰箱和洗衣机", "最近四周冰箱",
    "我家冰箱", "海尔冰箱东区", "华南容声冰箱", "容声冰箱仅看本期", "容声冰箱只看系列", "容声冰箱高价位",
    "容声冰箱市场「厨房」战场M1", "容声冰箱3000元以上", "容声冰箱专业电商城南仓", "容声冰箱专业电商城南站",
    "容声冰箱专业电商和平台电商", "容声冰箱渠道合计", "容声冰箱上月", "容声冰箱前四周",
    "容声冰箱近14周", "容声冰箱最近三周对比前两周", "容声冰箱最近四周26W08对比26W07", "容声冰箱26W55"]) {
    const text = prefix + "增长靠什么？";
    await assert.rejects(dispatch(text, signal, { read: () => { calls++; } }), Clarify, text);
  }
  assert.equal(calls, 0);
});

test("position, portfolio and single-product questions are not brand growth decompositions", async () => {
  for (const [prompt, id] of [
    ["容声冰箱市场地位如何？", "MR-01"], ["容声冰箱产品组合谁拖累？", "BA-04"],
    ["冰箱增长往哪走，谁吃到，我们跟上没？", "BA-03"],
    ["最近四周冰箱平台电商的规模和份额怎样变了？", "MR-04"],
    ["容声505销量下降，应该先查市场还是先查自己？", "BA-06"],
  ]) assert.equal((await route(prompt)).question, id);
  for (const prompt of ["容声冰箱经营风险和机会是什么？", "容声冰箱增长空间有多大？", "容声冰箱产品组合增长靠什么？"])
    assert.equal(study.match({ prompt, models: [] }), 0);
});

test("MR-02 screening stays separate from an explicit additional growth-source question", () => {
  const prefix = "近四周容声冰箱只看专业电商，";
  const ctx = { category: "REFRIGERATOR", channel: "专业电商", channels: ["专业电商"], models: [] };
  const actual = "增长来自哪里？";
  for (const question of ["哪些市场容量大、增长快，而品牌份额仍低？哪些市场已占优势但整体趋缓？",
    "增长潜力主要在哪些市场？", "潜在增长主要在哪些市场？", "增长机会在哪些市场？", "增长空间在哪些市场？"]) {
    assert.equal(study.match({ ...ctx, prompt: prefix + question }), 0, question);
    for (const prompt of [prefix + question + actual, prefix + actual + question]) {
      assert.equal(study.match({ ...ctx, prompt }), 2, prompt);
      assert.throws(() => study.args({ ...ctx, prompt }), Clarify, prompt);
    }
  }
});

test("BA-01 alone binds a complete named channel and rejects outlet qualifiers", () => {
  for (const channel of ["专业电商", "平台电商"]) {
    const ctx = { category: "REFRIGERATOR", channel, channels: [channel], models: [] };
    const read = qualifier => study.args({ ...ctx,
      prompt: "近四周容声冰箱只看" + channel + qualifier + "，增长靠大盘、份额还是产品结构？" });
    assert.deepEqual(read(""), { ...base, channel });
    for (const extra of ["城南店", "城南站", "城南仓", "华南地区", "中价位", "3000元以上", "高端系列", "的本品"])
      assert.throws(() => read(extra), Clarify, extra);
  }
});
