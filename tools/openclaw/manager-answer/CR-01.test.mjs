import test from "node:test";
import assert from "node:assert/strict";
import adapter from "./studies/CR-01.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const route = prompt => plan(prompt, () => assert.fail(prompt));
const original = "美菱冰箱在哪些价带和战场重点布局？";
const args = { category_code: "REFRIGERATOR", view: "competitor_profile", brand: "美菱", weeks: 1 };

test("CR-01 binds brand, observation window and exact market without guessing a price tier", async () => {
  const ctx = { prompt: "美菱冰箱产品布局如何", category: "REFRIGERATOR", models: [] };
  assert.equal(adapter.match(ctx), 2);
  assert.deepEqual(adapter.args(ctx), args);
  for (const prompt of [original, "美菱冰箱主要铺在哪一档？", "冰箱，美菱主要在哪些价格带布局？",
    "美菱冰箱去掉主力款后，价带和战场布局还成立吗？", "竞争品牌美菱冰箱争取哪些人群、主打哪些价值？重点放在哪些系列和价格带？"]) {
    const result = await route(prompt);
    assert.equal(result.question, "CR-01", prompt);
    assert.equal(result.tool, "get_market_size");
    assert.deepEqual(result.args, args);
  }
  assert.deepEqual((await route("美的洗衣机主要铺在哪些价位")).args, { ...args, category_code: "WASHER", brand: "美的" });
  assert.deepEqual((await route("美菱多门冰箱在平台电商最近四周重点布局哪些战场")).args,
    { ...args, weeks: 4, channel: "平台电商", market: "多门冰箱" });
  assert.deepEqual((await route("专业电商，美菱冰箱市场为「厨房」，截至26W02，价带布局如何？")).args,
    { ...args, market: "厨房", week: "26W02", channel: "专业电商" });
});

test("ambiguous brand, extra restrictions or unsupported fields stop before any read", async () => {
  for (const prefix of ["今年以来", "自营店", "东北", "西南", "部分", "在售的", "这两款", "仅考虑", "我的那台", "两款", "同门"]) {
    assert.throws(() => adapter.args({prompt: prefix + original, models: [], category: "REFRIGERATOR"}), Clarify);
  }
  for (const prompt of ["对手主要铺在哪一档", "冰箱在哪些价带和战场重点布局", "美菱和容声冰箱在哪些价带布局",
    "美菱冰箱重点布局哪些价位，只看高端", "美菱冰箱重点布局哪些战场，限 M4-01", "广东美菱冰箱重点布局哪些战场",
    "美菱冰箱最近十四周重点布局哪些价位", "美菱冰箱26W55的战场布局", "美菱冰箱专业电商和平台电商的价带布局",
    "美菱冰箱市场「甲」市场「乙」的战场布局", "美菱冰箱和洗衣机的价带布局", "美菱冰箱价位布局只算3000元以下"]) {
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      classify: () => assert.fail(prompt), read: () => assert.fail(prompt), pick: () => assert.fail(prompt),
    }), Clarify, prompt);
  }
});

test("leave adjacent and quoted questions with their studies", () => {
  for (const channel of ["专业电商", "平台电商", ""]) {
    for (const brand of ["美的", "上菱", "TCL"]) for (const prefix of [brand + "冰箱", "冰箱，" + brand + "的"]) {
      const prompt = channel + prefix + "产品布局如何";
      const ctx = { prompt, models: [], category: "REFRIGERATOR", channel, channels: channel ? [channel] : [] };
      assert.equal(adapter.match(ctx), 2, prompt);
      assert.deepEqual(adapter.args(ctx), { ...args, brand, ...(channel && { channel }) });
    }
    for (const prompt of ["冰箱产品布局如何", "冰箱的产品布局怎么样", "冰箱我方产品布局如何",
      "多门冰箱产品布局如何", "冰箱市场为「战场产品布局」的机型", "冰箱有哪些战场"]) {
      assert.equal(adapter.match({ prompt: channel + prompt, models: [] }), 0, prompt);
    }
  }
  for (const prompt of ["美菱冰箱份额第一吗", "美菱冰箱近期上新与价位布局变化", "美菱冰箱主要服务谁",
    "美菱冰箱反复提供的核心产品价值", "美菱冰箱哪个战场有优势", "全品类冰箱战场竞争强度",
    "冰箱市场为「对手的价带布局」的份额", "哪些价值需求我方没有覆盖", "竞争对手近期策略变化",
    "美菱冰箱价格体系有没有倒挂", "我品最近哪些价位布局重叠"]) {
    assert.equal(adapter.match({ prompt, models: [] }), 0, prompt);
  }
  assert.equal(adapter.match({ prompt: original, models: ["X1"] }), 0);
  assert.throws(() => adapter.verify({ question_id: "CR-02" }, { args }));
});
