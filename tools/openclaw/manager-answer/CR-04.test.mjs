import assert from "node:assert/strict";
import test from "node:test";
import adapter from "./studies/CR-04.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const route = prompt => plan(prompt, () => assert.fail(prompt));
const original = "我们在哪些冰箱战场更有优势，弱点在哪？";
const args = { category_code: "REFRIGERATOR", view: "battlefield_strength", weeks: 1, limit: 15 };

test("CR-04 preserves the authorized field, the observation period and the channel", async () => {
  for (const prompt of [original, "冰箱，同一战场哪个价位我们吃亏", "冰箱的价值战场优势和短板",
    "冰箱战场有哪些竞争优势与薄弱点", "冰箱哪些位置缺少有力产品",
    "冰箱按价带对照双方", "冰箱我们在哪些价位有优势",
    "冰箱在哪些价值、价位和产品组合上，我方或对手有明显优势？哪些位置缺少有力产品？"]) {
    const t = await route(prompt);
    assert.equal(t.question, "CR-04", prompt);
    assert.equal(t.tool, "get_product_value_map");
    assert.deepEqual(t.args, args);
  }
  for (const channel of ["平台电商", "专业电商"]) {
    for (const name of ["多门冰箱", "冰箱市场为「多门冰箱」"]) {
      const result = await route(channel + "，" + name + "战场M4-01我们有哪些优势和弱点，截至26W50近四周");
      assert.deepEqual(result.args, { ...args, channel, market: "多门冰箱", field: "M4-01", week: "26W50", weeks: 4 });
    }
  }
  assert.deepEqual((await route("我们在哪些洗衣机战场更有优势")).args, { ...args, category_code: "WASHER" });
  assert.deepEqual((await route("我们在哪些空调战场有优势")).args, { ...args, category_code: "AC" });
  assert.deepEqual((await route("冰箱市场为「竞争格局」的战场M1我们有哪些优势？")).args,
    { ...args, market: "竞争格局", field: "M1" });
  assert.deepEqual((await route("冰箱市场为「高档位」的战场我品有哪些优势")).args, { ...args, market: "高档位" });
});

test("CR-04 rejects a selected price tier before reading or selecting", async () => {
  let reads = 0;
  for (const tier of ["高价位", "低价位", "中价位", "高价带", "低价带", "高档", "低档", "最高价位",
    "最低价位", "低价格段", "低价段", "高价段", "最低档", "高档位", "低档位", "中档位", "中价格带",
    "中高档", "低的价格带", "最 低 档", "价位最高", "价带最低"]) {
    const prompt = "冰箱" + tier + "战场我们有哪些优势？";
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => { reads++; }, classify: () => assert.fail(prompt), pick: () => assert.fail(prompt),
    }), Clarify, prompt);
  }
  assert.equal(reads, 0);
});

test("do not treat a single rival, a subset, a named band or a missing market as our whole portfolio", async () => {
  for (const prompt of ["同一战场哪个价位我们吃亏", "美菱冰箱哪个战场有优势", "冰箱哪些战场我们有优势，仅看高端",
    "冰箱市场为「甲」和市场为「乙」的战场我们有哪些优势", "冰箱战场M4-01我们有优势吗",
    "最近十四周冰箱战场有哪些优势", "冰箱战场26W55我们有哪些优势", "冰箱战场只看3000元以下我们有优势吗",
    "冰箱战场我们在哪些价带有优势，排除多门冰箱", "我们在平台电商和专业电商的冰箱战场有哪些优势",
    "我们在海南冰箱战场有哪些优势", "冰箱战场我们有哪些优势，合计渠道", "冰箱战场双十一我们有优势吗"]) {
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => assert.fail(prompt), classify: () => assert.fail(prompt), pick: () => assert.fail(prompt),
    }), Clarify, prompt);
  }
  assert.throws(() => adapter.verify({ question_id: "PR-03" }, { args }));
});

test("CR-04 leaves competition, single products, brand positioning and market names alone", async () => {
  for (const [p, q] of [["冰箱战场谁领先", "CR-03"], ["冰箱战场竞争强度如何？", "CR-03"],
    ["美菱冰箱在哪些价带和战场重点布局？", "CR-01"], ["冰箱有哪些战场", "MR-03"],
    ["冰箱市场为「战场有优势」有哪些战场", "MR-03"], ["平台电商冰箱产品布局如何", "PR-04"]]) {
    assert.equal((await route(p)).question, q, p);
  }
  for (const p of ["这款冰箱同档有什么优势", "冰箱品牌的核心价值是什么", "哪个品牌在冰箱市场最有优势",
    "海尔冰箱市场地位如何", "冰箱市场为「我们的战场短板」的销量", "冰箱战场的竞争格局强弱",
    "容声冰箱和对手在同档产品上有什么优势和短板？", "容声冰箱同档产品有什么优势和短板",
    "平台电商，容声冰箱和海尔冰箱同价位产品上有什么优势和短板", "专业电商容声冰箱同档机身宽度有优势吗"]) {
    assert.equal(adapter.match({ prompt: p, models: [] }), 0, p);
  }
  assert.equal(adapter.match({ prompt: original, models: ["BCD-123"] }), 0);
  for (const term of ["同一价位", "同价带", "同价格带", "同一价带", "同一个价位", "同价位", "同一价格带", "同一档", "同档"]) {
    const prompt = "专业电商容声冰箱和美菱冰箱在" + term + "产品上有什么优势和短板？";
    assert.equal(adapter.match({ prompt, models: [] }), 0, prompt);
  }
});

test("CR-04 keeps the scope when both structure and strength words appear", () => {
  const ctx = { category: "REFRIGERATOR", models: [] };
  for (const prompt of ["冰箱哪些战场我们强，哪些战场我们弱？", "冰箱战场强弱如何", "我们在同档冰箱上有什么优势"]) {
    assert.equal(adapter.match({ ...ctx, prompt }), 2);
    assert.deepEqual(adapter.args({ ...ctx, prompt }), args);
  }
  const prompt = "平台电商，最近四周多门冰箱战场M4-01我品在哪个价位更占优";
  assert.deepEqual(adapter.args({ ...ctx, prompt, channel: "平台电商", channels: ["平台电商"] }),
    { ...args, weeks: 4, channel: "平台电商", market: "多门冰箱", field: "M4-01" });
});
