import assert from "node:assert/strict";
import { test } from "node:test";
import { createHandler } from "./index.mjs";

function brief(models = [], question = "PR-05") {
  const report = "本轮结论。", action = "核对原始资料。";
  return { question, report, action, text: report + "\n\n" + action,
    models: [], binding: { models }, source: "fixture", version: "v1",
    followUps: [{ question: "看依据？", answer: "见原始资料。" }] };
}

// Stub the planner, worker and Feishu transport. No socket or model is used.
function session({ studyIntent = () => false, answer = () => brief() } = {}) {
  const prompts = [], cards = [], warnings = [];
  let n = 0;
  const handle = createHandler({ agentId: "expert" }, {
    studyIntent,
    ask: async (_, text, _signal, resume) => { prompts.push(text); return answer(text, resume); },
    bind: async () => ({ bound: true }),
    follow: async (_, _scope, _card, { number }) => brief().followUps[number - 1],
    send: async (_, id, card) => { cards.push(card); return id + "_reply"; },
  });
  const ask = (text, chat = "direct", policy = "allow") => handle({
    sendPolicy: policy,
    ctx: { Provider: "feishu", ChatType: chat, SenderId: "reader", To: "destination",
      SessionKey: "agent:expert:feishu:" + chat, CommandBody: text, MessageSid: "om_" + ++n },
  }, { cfg: { channels: { feishu: {} } }, recordProcessed() {}, markIdle() {},
    dispatcher: { sendFinalReply: p => warnings.push(p.text) } });
  return { ask, prompts, cards, warnings };
}

test("full models and aliases admit colloquial product and audience questions without selecting an expert", async () => {
  const s = session();
  const prompts = [
    "海尔 BCD-501WGHTDEDGDU1 如果写一页产品介绍，最站得住脚的特色是哪条？",
    "容声 SR-557D30SNLBD 更像是给什么样的住户准备的？",
    "甲牌 ＱＷ－３４５（Ａ） 这台最值得讲的亮点是什么？",
    "乙牌 456 是为哪类人准备的呢？",
  ];
  for (const [i, prompt] of prompts.entries())
    assert.equal((await s.ask(prompt, i % 2 ? "group" : "direct")).counts.final, 1);
  assert.deepEqual(s.prompts, prompts);
});

test("orders, greetings, plain digits and unrelated chat stay with the original bot even after an expert answer", async () => {
  const s = session();
  const ordinary = ["你好", "再见", "那明天开会吗？", "AB-602X 早上好", "AB-602X",
    "订单号 AB-602X 的价格错了吗？", "订单 503 需要换货", "产品介绍发到手机号 13800000000",
    "1000 元能买什么？", "今天 23 点有影响吗？", "你有什么特色？", "12 月天气如何？"];
  for (const prompt of ordinary) assert.equal(await s.ask(prompt), undefined, prompt);
  await s.ask("甲牌 AB-602X 的主打功能是什么？");
  for (const prompt of ordinary) assert.equal(await s.ask(prompt), undefined, prompt);
  assert.equal(s.prompts.length, 1);
});

test("a category or brand study is a fresh request even when the previous SKU is ambiguous", async () => {
  const first = "甲牌 502 的特色是什么？";
  const studies = new Map([["那冰箱有哪些价值战场？", "MR-03"],
    ["再看乙牌的品牌产品价值", "PR-01"], ["请画冰箱消费者洞察地图", "CI-03"]]);
  const s = session({ studyIntent: text => studies.has(text),
    answer: prompt => prompt === first ? { ...brief(["甲牌502"]), models: ["甲牌 AB-502X", "甲牌 AB-502Y"],
      requested: "甲牌502", field: "sku" } : brief([], studies.get(prompt)) });
  await s.ask(first);
  for (const prompt of studies.keys()) await s.ask(prompt);
  await s.ask("1");
  assert.deepEqual(s.prompts, [first, ...studies.keys()]);
  assert.deepEqual(s.warnings, []);
  assert.equal(s.cards.length, 5);
  assert.match(JSON.stringify(s.cards.at(-1)), /见原始资料/);
});

test("choosing an alias preserves the study question, selected model, channel and original constraint", async () => {
  const first = "甲牌 502 只看专业电商，处在哪个细分市场？";
  const selected = "甲牌 AB-502Y", resolved = first.replace("甲牌 502", selected);
  const calls = [];
  const s = session({ studyIntent: text => text.includes("细分市场"),
    answer: (text, resume) => {
      calls.push(resume);
      return text === first ? { ...brief([], "MR-05"), binding: { id: "study-1", models: ["甲牌502"] },
        models: ["甲牌 AB-502X", selected], requested: "甲牌502", field: "sku" }
        : { ...brief([], "MR-05"), binding: { id: "study-1", models: ["AB-502Y"] }, subjects: ["AB-502Y"] };
    } });
  await s.ask(first);
  await s.ask("2");
  await s.ask("1");
  assert.deepEqual(s.prompts, [first, resolved]);
  assert.deepEqual(calls, [undefined, { id: "study-1", question: "MR-05", version: "v1", models: ["AB-502Y"] }]);
  assert.deepEqual(s.warnings, []);
  assert.equal(s.cards.length, 3);
});

test("PI-02 can resolve one alias per side, with the same pair and version throughout", async () => {
  const prompt = "甲牌512 对照 乙牌526 怎么迭代？";
  const own = { ...brief([], "PI-02"), field: "own", requested: "甲牌512",
    binding: { id: "iteration", models: ["甲牌512", "乙牌526"] }, models: ["甲牌 AB-512A", "甲牌 AB-512B"] };
  const other = { ...brief([], "PI-02"), field: "competitor", requested: "乙牌526",
    binding: { id: "iteration", models: ["AB-512B", "乙牌526"] }, models: ["乙牌 XY-526X", "乙牌 XY-526Y"] };
  const final = { ...brief([], "PI-02"), subjects: ["AB-512B", "XY-526X"],
    binding: { id: "iteration", models: ["AB-512B", "XY-526X"] } };
  for (const [second, third, delivered] of [
    [other, final, 3],
    [other, { ...final, subjects: ["AB-512A", "XY-526X"] }, 2],
    [other, own, 2],
    [{ ...other, field: "own" }, final, 1],
    [{ ...other, version: "v2" }, final, 1],
    [{ ...other, requested: own.requested }, final, 1],
    [{ ...other, models: own.models }, final, 1],
    [{ ...other, binding: own.binding }, final, 1],
    [{ ...other, binding: { ...other.binding, id: "unrelated" } }, final, 1],
    [{ ...other, binding: { ...other.binding, models: ["乙牌526", "AB-512B"] } }, final, 1],
  ]) {
    const queue = [{ ...own }, { ...second }, { ...third }];
    const s = session({ studyIntent: () => true, answer: () => queue.shift() });
    await s.ask(prompt);
    await s.ask("2");
    if (s.cards.length === 2) await s.ask("1");
    assert.equal(s.cards.length, delivered);
    assert.equal(s.warnings.length, delivered === 3 ? 0 : 1);
    if (delivered === 3) assert.equal(s.prompts[2], "甲牌 AB-512B 对照 乙牌 XY-526X 怎么迭代？");
  }
});

test("channel change keeps the study and subject while an explicitly referenced SKU can switch questions", async () => {
  const study = "冰箱的市场容量有多大？";
  const first = "AB-605X 平台电商的销量如何？";
  const next = "它属于哪个市场？";
  const s = session({ studyIntent: text => text.includes("市场"),
    answer: text => brief(text.includes("AB-605X") ? ["AB-605X"] : []) });
  await s.ask(first);
  await s.ask("只看专业电商");
  await s.ask(next);
  await s.ask(study);
  await s.ask("平台电商呢？");
  assert.deepEqual(s.prompts, [first, "专业电商，AB-605X 的销量如何？",
    "AB-605X，" + next, study, "平台电商，" + study]);
});

test("group delivery policy, commands and numeric replies take precedence over the study classifier", async () => {
  const s = session({ studyIntent: () => true });
  assert.equal(await s.ask("冰箱市场地图", "group", "deny"), undefined);
  assert.equal(await s.ask("/new", "group"), undefined);
  assert.equal(await s.ask("1", "group"), undefined);
  await s.ask("冰箱市场地图", "group");
  await s.ask("1", "group");
  assert.deepEqual(s.prompts, ["冰箱市场地图"]);
  assert.equal(s.cards.length, 2);
});
