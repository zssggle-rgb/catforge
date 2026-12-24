import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { Clarify, plan } from "../manager-answer/task.mjs";
import { capacityMentions } from "../manager-answer/study-kit.mjs";
import { dispatch } from "../manager-answer/dispatch.mjs";
import { clarificationReply } from "../manager-answer/runtime.mjs";
import { createHandler } from "./index.mjs";

const position = "容声505在专业电商的市场位置是上升还是下降？";
const benchmark = "容声505对同价位产品有什么优势或短板？";
const iteration = "容声505与美菱502相比，下次迭代最应补什么？";

// Real planner and gateway. No model, MCP or Feishu connection.
function conversation(chat = "direct", { queued = true, respond } = {}) {
  const notices = [], cards = [], tasks = [], requests = [];
  let id = 0, time = 0;
  const handler = createHandler({ agentId: "expert" }, {
    now: () => time,
    async ask(_, prompt, signal, resume) {
      requests.push(prompt);
      try {
        const task = await plan(prompt, () => assert.fail("classification"), resume);
        tasks.push(task);
        if (respond) return await respond(task, signal, resume);
        return { question: task.question, source: "mock", version: "v", models: [], followUps: [],
          text: "结论\n\n核对", report: "结论", action: "核对" };
      } catch (error) {
        if (!(error instanceof Clarify)) throw error;
        return clarificationReply(error, prompt);
      }
    },
    async send(_, message, card) { cards.push(card); return message + "_reply"; },
  });
  const ask = (text, overrides) => handler({ sendPolicy: "allow",
    ctx: { Provider: "feishu", ChatType: chat, AccountId: "account", To: "chat", SenderId: "reader",
      SessionKey: "agent:expert:feishu:s", MessageSid: "om_" + ++id, CommandBody: text, ...overrides },
  }, { cfg: { channels: { feishu: {} } }, recordProcessed() {}, markIdle() {},
    dispatcher: { sendFinalReply({ text }) { notices.push(text); return queued; } } });
  return { ask, notices, cards, tasks, requests, advance(ms) { time += ms; } };
}

for (const chat of ["direct", "group"]) {
  test(chat + " accepts one exact missing value and preserves the original roles", async () => {
    for (const [prompt, value, question] of [[position, "冰箱", "MR-05"], [benchmark, "专业电商", "PR-06"],
      [iteration, "专业电商", "PI-02"], [iteration, "平台电商", "PI-02"]]) {
      const s = conversation(chat);
      await s.ask(prompt);
      assert.ok(s.notices[0].includes(value));
      assert.equal(s.tasks.length, 0);
      await s.ask(value);
      assert.equal(s.cards.length, 1);
      assert.deepEqual(s.requests, [prompt, value + "，" + prompt]);
      const [task] = s.tasks;
      assert.equal(task.question, question);
      assert.equal(task.args.channel, value === "冰箱" ? "专业电商" : value);
      if (question === "MR-05") assert.equal(task.args.category_code, "REFRIGERATOR");
      if (question === "PI-02") {
        assert.equal(task.args.own, "容声505");
        assert.equal(task.args.competitor, "美菱502");
      } else assert.equal(task.args.sku, "容声505");
    }
  });
}

const positionAndChoice = "容声 505 的市场位置变了吗？消费者可能因为什么把它列入备选？";
const holdRevenue = "降 5% 需要多卖多少才保住销额？";

test("category reply preserves distinct position, choice and conditional trial questions", async () => {
  for (const chat of ["direct", "group"]) {
    for (const trial of ["", holdRevenue, "专业电商" + holdRevenue, "平台电商" + holdRevenue]) {
      const s = conversation(chat);
      const prompt = positionAndChoice + trial;
      await s.ask(prompt);
      assert.match(s.notices[0], /请确认品类.*冰箱/u, prompt);
      assert.equal(s.tasks.length, 0);
      await s.ask("冰箱");
      assert.deepEqual(s.requests, [prompt, "冰箱，" + prompt]);
      assert.equal(s.cards.length, 1);
      const [task] = s.tasks;
      const [choice, price] = task.additional;
      assert.deepEqual(task.study.sequence, trial ? ["MR-05", "CI-05", "PS-01"] : ["MR-05", "CI-05"]);
      assert.equal(task.args.category_code, "REFRIGERATOR");
      assert.equal(choice.task.args.sku, task.args.sku);
      assert.equal(choice.task.args.channel, undefined);
      if (!trial) assert.equal(price, undefined);
      else if (trial === holdRevenue) {
        assert.match(price.missing, /试价渠道/u);
        assert.equal(price.task, undefined);
      } else {
        assert.equal(price.task.args.channel, trial.slice(0, 4));
        assert.equal(price.task.args.price_step_pct, "5");
        assert.equal(price.task.args.own, task.args.sku);
      }
    }
  }
});

test("joint category then SKU selection keeps the three original requests", async () => {
  const options = ["XX-618A", "XX-618B"].map(model => ({
    model, sku: model, version: "v", category_code: "REFRIGERATOR", brand: "小美" }));
  const s = conversation("group", { respond: (task, signal, resume) => {
    if (!resume) return dispatch(task.prompt, signal, {
      read: () => ({ status: "choose_model", field: "sku", options }) });
    return { clarification: "模拟查询已到达指定款。" };
  } });
  const prompt = positionAndChoice.replace("容声 505", "小美618") + "专业电商" + holdRevenue;
  await s.ask(prompt);
  await s.ask("冰箱");
  assert.equal(s.cards.length, 1);
  await s.ask("2");
  assert.equal(s.tasks.length, 2, JSON.stringify([s.requests, s.notices]));
  const [, selected] = s.tasks;
  assert.deepEqual(selected.study.sequence, ["MR-05", "CI-05", "PS-01"]);
  assert.equal(selected.args.version, "v");
  assert.equal(selected.args.sku, "XX-618B");
  assert.equal(selected.additional[0].task.args.sku, "XX-618B");
  assert.equal(selected.additional[1].task.args.own, "XX-618B");
  assert.equal(selected.additional[1].task.args.price_step_pct, "5");
});

test("a category cannot bypass other restrictions on the joint request", async () => {
  for (const prompt of [
    positionAndChoice + holdRevenue.replace("5%", "50%"),
    positionAndChoice + "只在旗舰店" + holdRevenue,
    positionAndChoice + "专业电商和平台电商" + holdRevenue,
    positionAndChoice + "已经" + holdRevenue,
    positionAndChoice.replace("505", "505+Pro"),
    positionAndChoice.replace("市场", "华东市场"),
    positionAndChoice.replace("消费者", "美菱502的消费者"),
    positionAndChoice.replace("消费者", "平台电商消费者") + "专业电商" + holdRevenue,
  ]) {
    const s = conversation();
    await s.ask(prompt);
    await s.ask("冰箱");
    assert.deepEqual(s.requests, [prompt], prompt);
    assert.equal(s.tasks.length, 0, prompt);
  }
});

test("a door angle is not a SKU and cannot hide adjacent capacity mentions", () => {
  for (const text of ["开门90度", "开门 ９０ 度", "开门90°", "开门110度"]) {
    assert.deepEqual([...capacityMentions(text)], []);
    const mixed = "甲牌505，" + text + "完整取出抽屉，乙牌502L";
    assert.deepEqual([...capacityMentions(mixed)].map(m => mixed.slice(m.index, m.end)), ["甲牌505", "乙牌502L"]);
  }
  for (const text of ["甲牌90", "容声505度量", "对开门90升", "对开门90L", "双开门505"])
    assert.equal([...capacityMentions(text)].length, 1, text);
});

if (existsSync(new URL("../manager-answer/studies/PR-02.mjs", import.meta.url))) {
  test("a channel reply preserves both brand roles, comparison group and literal capability limits", async () => {
    const drawer = {metric: "drawer_removal_90"};
    const width = {metric: "body_width", maximum: "600", unit: "mm"};
    for (const chat of ["direct", "group"]) for (const channel of ["专业电商", "平台电商"]) {
      for (const [prompt, brand, compare, limits] of [
        ["容声冰箱和美菱冰箱相比，哪些能力更突出？", "容声", "美菱"],
        ["美菱冰箱和容声冰箱，开门90度完整取出抽屉谁更强？", "美菱", "容声", [drawer]],
        ["容声冰箱和美菱冰箱，机身宽度不超过600毫米、开门 ９０ 度能完整取出抽屉，谁更强？", "容声", "美菱", [width, drawer]],
        ["容声冰箱与同类产品相比，哪些能力在多个系列都领先？哪些只集中在少数旗舰款？", "容声"],
      ]) {
        const s = conversation(chat);
        await s.ask(prompt);
        assert.match(s.notices[0], /专业电商、平台电商.*品牌比较条件/u, prompt);
        assert.equal(s.tasks.length, 0);
        await s.ask(channel);
        assert.deepEqual(s.requests, [prompt, channel + "，" + prompt]);
        assert.equal(s.cards.length, 1);
        const [task] = s.tasks;
        assert.equal(task.question, "PR-02");
        assert.equal(task.tool, "get_product_value_map");
        assert.deepEqual(task.args, {category_code: "REFRIGERATOR", channel, brand, view: "capabilities",
          capability_insights: true, ...(compare && {compare_brand: compare}), ...(limits && {conditions: limits})});
      }
    }
  });

  test("a channel cannot repair an ambiguous brand, an unavailable subset or a different angle", async () => {
    for (const part of ["和海尔冰箱", "只有旗舰款", "某系列", "柜位宽度最多600毫米",
      "开门95度取出抽屉", "专业电商和平台电商", "京东旗舰店", "价带为三千元以上"]) {
      const s = conversation();
      await s.ask("容声冰箱和美菱冰箱" + part + "，哪些能力更突出？");
      assert.ok(!s.notices.some(text => text.includes("两分钟")), part);
      await s.ask("专业电商");
      assert.equal(s.tasks.length, 0, part);
      assert.ok(s.requests.length <= 1, part);
    }
  });
}

if (existsSync(new URL("../manager-answer/studies/PR-04.mjs", import.meta.url))) {
  test("layout keeps the category, section and week after a channel reply, without requiring a SKU", async () => {
    for (const chat of ["direct", "group"]) for (const channel of ["专业电商", "平台电商"]) {
      for (const [question, section] of [
        ["哪些市场已有方案而我方缺位？", "coverage"],
        ["各系列、价位提供哪些价值组合？哪些产品定位重复？哪些市场已有方案而我方缺位？", "members"],
        ["哪些市场的产品定位重复？", "overlaps"],
        ["有哪些价值需求我们没有合适的产品覆盖？", "coverage"],
      ]) {
        const s = conversation(chat);
        const prompt = "冰箱26W50 " + question;
        await s.ask(prompt);
        assert.ok(s.notices[0]?.includes(channel), prompt);
        assert.equal(s.tasks.length, 0);
        await s.ask(channel);
        assert.equal(s.cards.length, 1);
        assert.deepEqual(s.requests, [prompt, channel + "，" + prompt]);
        const [task] = s.tasks;
        assert.equal(task.question, "PR-04");
        assert.equal(task.tool, "get_consumer_map");
        assert.deepEqual(task.args, { category_code: "REFRIGERATOR", channel, section, week: "26W50",
          view: "layout", layout_insights: true });
      }
    }
  });

  test("a channel cannot repair additional layout filters or an independent market question", async () => {
    for (const prefix of ["华东区", "只看高端", "26W43和26W50", "有哪些市场？", "哪些市场有共同成员，",
      "专业电商和平台电商", "不看平台电商", "冰柜和", "哪些市场有哪些机型？", "市场成员重叠吗？"]) {
      const s = conversation();
      await s.ask("冰箱" + prefix + "哪些市场已有方案而我方缺位？");
      await s.ask("专业电商");
      assert.equal(s.requests.length, 1, prefix);
      assert.equal(s.tasks.length, 0, prefix);
    }
    for (const tail of ["还有哪些机型", "哪些选购问题有重叠", "哪些市场有几款本品覆盖"]) {
      const text = "冰箱专业电商哪些市场已有方案而我方缺位？" + tail + "？";
      await assert.rejects(plan(text), e => e instanceof Clarify && !e.missing, text);
    }
  });
}

test("preserve channel, width, version and the selected second model across both replies", async () => {
  const options = ["XX-505A", "XX-505B"].map(model => ({
    model, sku: model, version: "v", category_code: "REFRIGERATOR", brand: "小美" }));
  const s = conversation("group", { respond: (task, signal, resume) => {
    if (!resume) return dispatch(task.prompt, signal, {
      read: () => ({ status: "choose_model", field: "sku", options }) });
    return { clarification: "模拟查询已到达指定款。" };
  } });
  await s.ask("小美505同档有优势吗？机身宽度不超过600毫米");
  await s.ask("平台电商");
  assert.equal(s.cards.length, 1);
  await s.ask("2");
  assert.equal(s.tasks.length, 2);
  assert.deepEqual(s.tasks[1].args, { ...s.tasks[0].args, sku: "XX-505B", version: "v" });
  assert.equal(s.tasks[1].args.channel, "平台电商");
  assert.deepEqual(s.tasks[1].args.conditions, [{ metric: "body_width", maximum: "600", unit: "mm" }]);
});

test("scope is isolated, duplicate events cannot consume the next reply or create a second read", async () => {
  const s = conversation("group");
  await s.ask(benchmark);
  for (const field of ["AccountId", "SenderId", "To", "MessageThreadId", "SessionKey", "ChatType"])
    await s.ask("专业电商", { [field]: field === "ChatType" ? "direct" : "agent:expert:feishu:other" });
  await s.ask(benchmark, { MessageSid: "om_1" });
  assert.equal(s.requests.length, 1);
  await s.ask("专业电商", { MessageSid: "om_fill" });
  await s.ask("专业电商", { MessageSid: "om_fill" });
  assert.equal(s.requests.length, 2);
  assert.equal(s.cards.length, 1);
});

test("expiry, a different next turn, an old quote or failed queue invalidate the offer", async () => {
  for (const step of ["expired", "failed", "quote", "谢谢", "1", "/help", "平台电商和专业电商", "专业电商，美菱502"]) {
    const s = conversation("direct", { queued: step !== "failed" });
    await s.ask(benchmark);
    if (step === "expired") s.advance(120_000);
    else if (step === "quote") await s.ask("专业电商", { ReplyToId: "om_old" });
    else if (step !== "failed") await s.ask(step);
    await s.ask("专业电商");
    assert.deepEqual(s.requests, [benchmark], step);
  }
});

test("a different question, a second clarification or a read failure cannot reuse the offer", async () => {
  const s = conversation("direct", { respond: () => ({ clarification: "机型待确认。" }) });
  await s.ask(position);
  await s.ask(benchmark);
  await s.ask("平台电商");
  await s.ask("专业电商");
  assert.deepEqual(s.requests, [position, benchmark, "平台电商，" + benchmark]);
  assert.equal(s.notices.at(-1), "机型待确认。");
  const wrong = conversation("direct", { respond: () => ({ question: "BA-05" }) });
  await wrong.ask(benchmark);
  await wrong.ask("专业电商");
  assert.equal(wrong.cards.length, 0);
  assert.match(wrong.notices.at(-1), /原分析不可用/);
});

test("preflight rejects mixed goals, conflicting scopes, variants and unsupported filters", async () => {
  for (const q of ["容声505的市场位置和购买理由是什么？", position.replace("专业电商", "专业电商和平台电商"),
    benchmark.replace("容声505", "容声505+Pro"), benchmark.replace("对同", "在京东对同"),
    benchmark + "只看噪音实测", iteration.replace("美菱502", "另一款"), benchmark + " ".repeat(775) + "？"]) {
    const error = await plan(q).catch(e => e);
    assert.ok(error instanceof Clarify, q);
    assert.deepEqual(await clarificationReply(error, q), { clarification: error.message }, q);
  }
});
