import assert from "node:assert/strict";
import test from "node:test";

import { plan, Clarify } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const question = "在冰箱市场，哪些人群和场景对应的需求有成交规模？哪些已有我品，哪些被对手占据？";
const base = {category_code: "REFRIGERATOR", view: "demand_coverage", weeks: 1, limit: 5};
const classify = () => assert.fail("category coverage must not rely on the classifier");

test("CI-03 answers the joint question, including the opening sentence and explicit channel", async () => {
  for (const [prompt, extra] of [
    [question, {}], [question.split("？")[0], {}], ["专业电商" + question, {channel: "专业电商"}],
    ["只看专业电商，" + question, {channel: "专业电商"}], [question + "只看平台电商", {channel: "平台电商"}],
    ["平台电商冰箱哪些客群和场景的需求已有成交，哪些有我品覆盖，哪些只有对手？", {channel: "平台电商"}],
    ["冰箱哪些客群在哪些场景的需求有成交，谁在回应？", {}],
    ["在冰箱市场，哪些客群、哪些场景的需求有生意？哪些只有竞品？", {}],
    ["冰箱哪些客群和场景的需求成交额最大？我们有没有产品回应？", {}],
    ["冰箱按渠道分列哪些人群和场景的需求有成交规模，哪些只有对手？", {}],
    ["近四周，" + question, {weeks: 4}], ["冰箱26W50哪些客群场景需求有规模？", {week: "26W50"}],
  ]) {
    const result = await plan(prompt, classify);
    assert.equal(result.question, "CI-03", prompt);
    assert.equal(result.tool, "get_consumer_map");
    assert.deepEqual(result.args, {...base, ...extra}, prompt);
    assert.equal(result.additional, undefined);
  }
});

test("joint scope does not widen restricted questions or replace neighboring studies", async () => {
  for (const prefix of ["只看容声", "海尔", "只看三门", "高端", "排除专业电商", "专业电商和平台电商合计",
    "只看专业电商和平台电商", "只看专业电商小家庭", "只看专业电商仅限三口之家", "只看专业电商高价档",
    "只看专业电商旗舰店", "只看专业电商剔除促销款", "只看专业电商只看某品牌", "只看专业电商2000元以下",
    "只看专业电商大客户", "只看专业电商大品牌", "只看专业电商家庭用户", "只看专业电商客户",
    "只看专业电商产品", "只看专业电商本品", "只看专业电商竞品", "本品机型", "只看专业电商高销量",
    "只看专业电商家庭", "只看专业电商重点人群", "只看专业电商高端产品", "只看专业电商大容量",
    "对比两渠道", "只看专业电商华东区", "只看专业电商专柜", "专业电商各渠道", "近十四周", "本月", "去年"]) {
    let calls = 0;
    await assert.rejects(dispatch(prefix + question, new AbortController().signal, {
      classify, read: () => {calls++;},
    }), Clarify, prefix);
    assert.equal(calls, 0, prefix);
  }
  for (const [prompt, id, view] of [
    ["冰箱市场：「人群和场景」的成交规模是多少？", "MR-04", "size"],
    ["哪些冰箱需求组合已形成规模，谁在满足它们？", "CI-03", "demand"],
    ["冰箱哪些场景有成交规模？", "CI-03", "demand"],
    ["冰箱专业电商有哪些价值需求我们没有合适的产品覆盖？", "PR-04", "layout"],
  ]) {
    const result = await plan(prompt, classify);
    assert.equal(result.question, id);
    assert.equal(result.args.view, view);
  }
  await assert.rejects(plan("冰箱有哪些价值需求我们没有合适的产品覆盖？", classify),
    e => e instanceof Clarify && e.question === "PR-04");
});

test("a rejected rival filter cannot turn into a category-wide inquiry", async () => {
  const rival = "冰箱哪些人群和场景的需求有成交规模，哪些只有对手？";
  for (const prompt of ["只看海尔" + rival, "只看专业电商年轻家庭" + rival, rival + "只看对开门",
    rival + "对手指美菱", rival + "再按客群排名", rival + "其中专业电商和平台电商合计"]) {
    let calls = 0;
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      classify, read: () => {calls++;},
    }), Clarify, prompt);
    assert.equal(calls, 0);
  }
});
