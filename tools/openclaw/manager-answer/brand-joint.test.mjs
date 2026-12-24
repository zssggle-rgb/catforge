import assert from "node:assert/strict";
import test from "node:test";

import { createHandler } from "../feishu-expert/index.mjs";
import { Clarify, plan } from "./task.mjs";

const original = "在冰箱品类，容声主要服务哪些人，哪些价值有产品和成交支撑，与主要对手相比，哪些市场值得关注？";
const route = text => plan(text, () => assert.fail("unexpected classifier"));
const focus = { category_code: "REFRIGERATOR", profile_type: "consumer_audience", brand: "容声",
  limit: 5, joint: true, weeks: 1 };

test("brand joint question retains the sole focus, optional peer, channel and actual business window", async () => {
  for (const [prompt, extra] of [
    [original, {}],
    [original.replace("与主要对手相比，", ""), {}],
    [original.replace("主要对手", "美菱"), {compare_brand: "美菱"}],
    [original.replace("主要对手", "主要对手美菱"), {compare_brand: "美菱"}],
    [original.replace("主要对手", "竞品海尔").replaceAll("，", ""), {compare_brand: "海尔"}],
    ["近四周，专业电商的容声冰箱有哪些价值有成交支持？主要服务谁？", {channel: "专业电商", weeks: 4}],
    ["与美菱相比，只看专业电商，容声冰箱哪些价值有产品和成交支撑？", {compare_brand: "美菱", channel: "专业电商"}],
    ["容声冰箱主要服务谁、哪些产品价值有成交，和美菱相比哪些市场要看？", {compare_brand: "美菱"}],
    ["容声冰箱哪些价值有产品和成交支撑？", {}],
    ["在冰箱品类，容声哪些市场值得关注，哪些价值有产品和成交支撑，主要服务哪些人？", {}],
    ["与美菱相比，容声冰箱哪些市场值得关注，主要服务谁，哪些价值有产品和成交支撑？", {compare_brand: "美菱"}],
    ["近四周只看专业电商，" + original, {weeks: 4, channel: "专业电商"}],
    ["26W08对比26W04，" + original, {week: "26W08", compare_week: "26W04"}],
    ["市场为「多门冰箱」，" + original.replace("容声", "美的"), {brand: "美的", market: "多门冰箱"}],
    ["市场为「平台电商专属冰箱」，只看专业电商，" + original, {market: "平台电商专属冰箱", channel: "专业电商"}],
  ]) {
    const task = await route(prompt);
    assert.equal(task.tool, "get_brand_profile");
    assert.equal(task.question, "CI-01");
    assert.equal(task.prompt, prompt);
    assert.deepEqual(task.args, {...focus, ...extra}, prompt);
    assert.equal(task.additional, undefined);
  }
});

test("joint question never drops unparsed conditions or merges brands", async () => {
  for (const prompt of [
    ...["只看专业电商旗舰店", "只看平台电商4000元以上", "上周", "同档", "实际买家", "不看平台电商",
      "只看专业电商和平台电商", "只看", "市场为「平台电商」，只看专业电商", "排除三门冰箱", "市场为「甲」，市场为「乙」", "近十四周",
      "与海尔相比", "主要对手的策略变化", "近两周近四周", "不含线下", "2026年"].map(s => s + "，" + original),
    ...["容声", "美菱和海尔", "美菱、海尔", "美菱专业电商"].map(s => original.replace("主要对手", s)),
    ...["容声和海尔", "容声、美菱", "各品牌", "容声高端款", ""].map(s => original.replace("容声", s)),
  ]) await assert.rejects(route(prompt), Clarify, prompt);
});

test("native questions and SKU joint analysis keep their existing role and tool", async () => {
  for (const [prompt, id] of [
    ["容声冰箱主要服务哪些人？", "CI-01"], ["容声冰箱反复提供的核心产品价值是什么？", "PR-01"],
    ["冰箱哪些价值有产品和成交支撑？", "PR-03"], ["容声冰箱市场地位如何？", "MR-01"],
    ["美菱冰箱在哪些价带和战场重点布局？", "CR-01"], ["美菱冰箱近期的产品和价格策略变了吗？", "CR-02"],
    ["冰箱容声505在专业电商的市场位置是上升还是下降？为什么会下单？", "MR-05"],
  ]) {
    const task = await route(prompt);
    assert.equal(task.question, id, prompt);
    assert.equal(task.args.joint, undefined);
    if (id === "MR-05") assert.deepEqual(task.study.sequence, ["MR-05", "CI-05"]);
  }
});

test("a delivered card can receive a peer and change channels in the same conversation only", async () => {
  const calls = [], cards = [], notices = [];
  let id = 0, version = "v1";
  const handle = createHandler({ agentId: "expert" }, {
    async ask(_, prompt) {
      const task = await route(prompt);
      calls.push(task.args);
      return {question: task.question, report: "合成", action: "核对", text: "合成\n\n核对",
        source: "mock", version, models: [], followUps: []};
    },
    async send(_, message, card) { cards.push(card); return message + "_sent"; },
  });
  const ask = (text, extra) => handle({ sendPolicy: "allow", ctx: { Provider: "feishu", ChatType: "direct",
    SenderId: "reader", To: "chat", SessionKey: "agent:expert:feishu:s", MessageSid: "om_" + ++id,
    CommandBody: text, ...extra } }, { cfg: { channels: { feishu: {} } }, recordProcessed() {}, markIdle() {},
    dispatcher: { sendFinalReply: msg => notices.push(msg.text) } });
  const base = {...focus, weeks: 4, channel: "平台电商", market: "多门冰箱"};
  await ask("近四周，只看平台电商，市场为「多门冰箱」，" + original);
  await ask("对手是美菱", {SenderId: "other"});
  await ask("对手是美菱", {ReplyToId: "om_other"});
  assert.equal(calls.length, 1);
  await ask("对手是美菱");
  await ask("只看专业电商");
  await ask("对手换成海尔");
  version = "v2";
  await ask("对手是美菱");
  assert.deepEqual(calls, [base, {...base, compare_brand: "美菱"},
    ...["美菱", "海尔", "美菱"].map(compare_brand => ({...base, channel: "专业电商", compare_brand}))]);
  assert.equal(cards.length, 4);
  assert.equal(notices.length, 2);
});
