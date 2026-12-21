import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import { hasStudyIntent } from "./study.mjs";

const route = text => plan(text, () => assert.fail("unexpected classifier"));
const query = { category_code: "REFRIGERATOR", view: "environment", weeks: 4 };
const original = "最近四周冰箱市场、需求和竞争发生了什么变化？";

test("BA-03 handles the original, expanded and conversational requests with one environment query", async () => {
  for (const prompt of [original, "冰箱增长往哪走，谁吃到，我们跟上没？", "冰箱经营环境变了没？",
    "冰箱市场增长转向哪些细分市场和价值战场？哪些需求关联产品在扩大，哪些对手受益，我方是否跟上？",
    "冰箱市场、需求、竞争有啥变化？", "冰箱近4周对比前4周，按渠道看看市场、需求和竞争有什么变化？"]) {
    assert.ok(hasStudyIntent(prompt), prompt);
    const task = await route(prompt);
    assert.equal(task.question, "BA-03", prompt);
    assert.equal(task.tool, "get_market_size");
    assert.deepEqual(task.args, query);
  }
});

test("BA-03 binds market, battlefield, channel, and two ordered windows", async () => {
  const byField = await route("冰箱市场「厨房」战场 M1 最近两周，专业电商市场、需求和竞争怎么变了？");
  assert.deepEqual(byField.args, { ...query, market: "厨房", fields: ["M1"], channel: "专业电商", weeks: 2 });
  const weeks = await route("冰箱26W08对比26W04市场、需求和竞争发生了什么变化？");
  assert.deepEqual(weeks.args, { ...query, week: "26W08", compare_week: "26W04", weeks: 1 });
  const door = await route("只看多门冰箱平台电商，近四周市场、需求和竞争怎么变了？");
  assert.deepEqual(door.args, { ...query, market: "多门冰箱", channel: "平台电商" });
  assert.deepEqual((await route("洗衣机大盘、需求和竞争都怎么了？")).args, { ...query, category_code: "WASHER" });
});

test("BA-03 keeps unsupported filters out of a broader ledger", async () => {
  let calls = 0;
  const signal = new AbortController().signal;
  for (const prefix of ["海尔", "华东地区", "专业电商城南分店", "平台电商中价位", "3000元以上",
    "三千至四千元", "两渠道合计", "专业电商和平台电商", "门店", "上月", "M1",
    "市场「厨房」M1 M2", "市场「大厨房」市场「客厅」", "近十四周", "前两周",
    "最近四周对比前三周", "近四周 26W08 对比 26W06", "26W00", "26W50 对比 26W51"]) {
    const text = "冰箱" + prefix + "市场、需求和竞争发生了什么变化？";
    await assert.rejects(dispatch(text, signal, { read: () => { calls++; } }), Clarify, text);
  }
  await assert.rejects(route("市场、需求和竞争有什么变化？"), Clarify);
  assert.equal(calls, 0);
});

test("single-domain questions stay with their original studies", async () => {
  for (const [prompt, id] of [
    ["最近四周冰箱平台电商的规模和份额怎样变了？", "MR-04"],
    ["哪些冰箱需求组合已形成规模，谁在满足它们？", "CI-03"],
    ["冰箱哪些价值战场竞争最集中，哪些最分散？", "CR-03"],
    ["容声505销量下降，应该先查市场还是先查自己？", "BA-06"],
  ]) assert.equal((await route(prompt)).question, id);
});

test("BA-03 requires each 只看 clause to resolve to an explicit query constraint", async () => {
  let calls = 0;
  const signal = new AbortController().signal;
  for (const scope of ["本品", "竞品", "我方", "同款", "末周", "本期", "需求", "销额", "份额",
    "多门冰箱的本品", "市场「厨房」竞品", "市场「厨房」，只看我品", "平台电商的末周", "我方专业电商"]) {
    const text = original + "只看" + scope;
    await assert.rejects(dispatch(text, signal, { read: () => { calls++; } }), Clarify, text);
  }
  assert.equal(calls, 0);
  for (const [scope, filter] of [
    ["多门冰箱平台电商", { market: "多门冰箱", channel: "平台电商" }],
    ["基础市场「厨房」", { market: "厨房" }],
    ["市场「厨房」战场M1", { market: "厨房", fields: ["M1"] }],
  ]) assert.deepEqual((await route(original + "只看" + scope)).args, { ...query, ...filter });
  assert.deepEqual((await route("只看近两周，冰箱增长往哪走，谁吃到，我们跟上没？")).args, { ...query, weeks: 2 });
});
