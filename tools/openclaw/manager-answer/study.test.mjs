import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { Clarify, plan } from "./task.mjs";
import { continueWith, dispatch } from "./dispatch.mjs";
import { managerCard } from "../feishu-expert/card.mjs";
import { createHandler } from "../feishu-expert/index.mjs";
import { skillInstructions } from "./runtime.mjs";
import { hasStudyIntent, studyCatalog } from "./study.mjs";

const signal = new AbortController().signal;
const fake = { match: () => 2, args: ctx => ({category_code: ctx.category}),
  present: data => ({subjects: [], primary: data.report.findings.slice(0, 1),
    optional: data.report.findings.slice(1), actions: ["建议核对适用范围。", "建议先看遗漏成员。"]}) };
const one = (id, extra = {}) => new Map([[id, { ...fake, ...extra }]]);
const market = one("MR-03");
const route = (text, modules = market) => plan(text, () => assert.fail("unexpected classifier"), undefined, modules);

// These examples belong to the reviewed plan. They never participate in matching.
const planText = readFileSync(new URL("../../../docs/expert-qa/delivery-plan.md", import.meta.url), "utf8");
const examples = [...planText.matchAll(/^### ([A-Z]{2}-\d\d) [^\n]+\n\n[^\n]+\n\n> (.+)$/gm)];
const participantViews = { "PS-02": "promotion_plan", "PS-03": "pricing_ladder", "PI-03": "portfolio_plan" };

test("only historical brand actions can disambiguate a price or selling point request", async () => {
  const price = one("PS-01", { match: ({ prompt }) => /调价|试价/u.test(prompt) ? 2 : 0 });
  const selling = one("CS-01", { match: ({ prompt }) => /卖点/u.test(prompt) ? 2 : 0 });
  const scope = { view: "competitor_strategy", brand: "乙牌", channel: "专业电商", weeks: 4 };
  const text = "专业电商，乙牌冰箱近期有没有调价和调整卖点？";
  const history = patch => one("CR-02", { args: ctx => {
    assert.equal(ctx.prompt, text);
    return { ...scope, ...patch };
  } });
  for (const entries of [[...history(), ...price, ...selling], [...selling, ...price, ...history()]]) {
    const task = await route(text, new Map(entries));
    assert.equal(task.question, "CR-02");
    assert.deepEqual(task.args, { ...scope, category_code: "REFRIGERATOR" });
  }
  for (const patch of [{ brand: "甲牌" }, { brand: "" }, { view: "portfolio" }, { weeks: 0 }, { weeks: 14 },
    { channel: "平台电商" }]) {
    await assert.rejects(route(text, new Map([...history(patch), ...price, ...selling])), Clarify);
  }
  await assert.rejects(route(text, new Map([...history(), ...one("PS-01")])), Clarify);
  await assert.rejects(route(text, new Map([...history(), ...price, ...one("MR-04")])), Clarify);
});

test("declined mixed history and pricing questions never reach classification", async () => {
  const declined = one("CR-02", { match: () => 0 });
  const history = "乙牌冰箱近期有没有调整卖点";
  for (const other of ["我们调价了吗", "我们也打算跟价", "怎么定价", "我方该如何定价",
    "我们也在考虑跟价", "我们准备跟价", "要不要跟价", "我方产品也调价了吗", "我们应该跟价吗"]) {
    await assert.rejects(route(history + "？" + other, declined), Clarify);
    await assert.rejects(route(other + "？" + history, declined), Clarify);
  }
});

if (existsSync(new URL("./studies/CR-02.mjs", import.meta.url))) {
  test("a dated brand action summary is historical, but a second pricing question is not", async () => {
    const unexpected = () => assert.fail("unexpected read, classification or selection");
    const clarify = prompt => assert.rejects(dispatch(prompt, signal,
      { read: unexpected, classify: unexpected, pick: unexpected }), Clarify, prompt);
    for (const action of ["调价", "调整卖点", "上新和调价", "改款", "降价", "换卖点"]) {
      const prompt = "美菱冰箱专业电商截至26W49的最新" + action + "情况如何？";
      const task = await plan(prompt, unexpected);
      assert.equal(task.question, "CR-02");
      assert.equal(task.prompt, prompt);
      assert.deepEqual(task.args, { category_code: "REFRIGERATOR", view: "competitor_strategy",
        brand: "美菱", weeks: 4, week: "26W49", channel: "专业电商" });
      for (const advice of ["我们应该跟价吗？", "我方该如何定价？", "还要不要调价？"]) {
        await clarify(prompt + advice);
        await clarify(advice + prompt);
      }
    }
    for (const first of ["降价", "调价", "调整卖点", "上新"]) {
      const history = "美菱冰箱最近" + first + "情况如何？";
      for (const separate of ["建议改款", "我方卖点怎么改", "调整卖点", "卖点调整", "我方该如何调整卖点",
        "调整卖点呢", "改款呢", "上新还是提价", "我方是否调整卖点", "我方要提价吗", "那改款呢",
        "上新或者提价呢", "我们要换代吗", "我们该怎么做"]) {
        await clarify(history + separate + "？");
        await clarify(separate + "？" + history);
      }
    }
    assert.equal((await plan("美菱冰箱最近上新跟改款情况如何？", unexpected)).question, "CR-02");
    for (const second of ["降价有变化吗", "改款情况怎样", "降价有没有变化", "改款变了吗", "有过改款吗", "有过调价吗",
      "改款有吗", "改款有过吗", "改款有没"]) {
      const task = await plan("美菱冰箱最近上新情况如何，" + second + "？", unexpected);
      assert.equal(task.question, "CR-02", second);
    }
    for (const q of ["近期如何调价", "最近调价情况如何调整", "最近调价情况如何？另请建议降价",
      "最近调价情况如何？排除旗舰店", "最近调价情况如何？只看华东"]) await clarify("美菱冰箱" + q);
  });

  test("installed CR-02 distinguishes changes already observed from a proposed SKU action", async () => {
    const unavailable = () => assert.fail("unexpected read, classification or selection");
    const reject = prompt => assert.rejects(dispatch(prompt, signal,
      { read: unavailable, classify: unavailable, pick: unavailable }), Clarify, prompt);
    for (const brand of ["美菱", "西门子", "TCL"]) {
      for (const channel of ["专业电商", "平台电商", undefined]) {
        const prefix = channel ? channel + "，" : "";
        for (const question of ["最近上新、改款和调价有什么变化", "最近两周有调价吗",
          "近期的卖点有调整吗", "有没有上新或调整卖点"]) {
          const text = prefix + brand + "多门冰箱" + question;
          const task = await plan(text, unavailable);
          assert.equal(task.question, "CR-02");
          assert.equal(task.prompt, text);
          assert.deepEqual(task.args, { category_code: "REFRIGERATOR", view: "competitor_strategy",
            brand, market: "多门冰箱", weeks: question.includes("两周") ? 2 : 4, ...(channel && { channel }) });
          for (const limit of ["，只查华东", "，排除旗舰店", "，专业电商和平台电商", "，另外要不要调价",
            "，调整卖点", "？降价", "，调整文案", "？我们调价了吗", "？我们也打算跟价", "？怎么定价"])
            await reject(text + limit);
        }
      }
    }
    const quoted = await plan("美菱冰箱市场为「多门冰箱」最近两周有调价吗", unavailable);
    assert.equal(quoted.args.market, "多门冰箱");
    assert.equal(quoted.args.weeks, 2);
    assert.equal((await plan("近期美菱冰箱有没有上新或调整卖点", unavailable)).question, "CR-02");
    for (const prompt of ["冰箱近期的卖点有调整吗", "美菱和海尔冰箱最近两周有调价吗",
      "美菱冰箱最近怎么调价？", "美菱冰箱最近要不要调整卖点", "美菱冰箱最近两周有调价吗？再试降5%"])
      await reject(prompt);
    assert.equal((await plan("样牌618专业电商降5%要多卖多少台保额？", unavailable)).question, "PS-01");
    assert.equal((await plan("样牌618主卖点怎么调整？", unavailable)).question, "CS-01");
  });
}

test("a market scope can qualify a layout question but never consumes a separate catalog question", async () => {
  const modules = new Map([
    ["MR-03", { ...fake, match: ({prompt}) => /哪些市场|市场地图|成员/u.test(prompt) ? 2 : 0 }],
    ["PR-04", { ...fake, match: ({prompt}) => /我方缺位|定位重复/u.test(prompt) ? 2 : 0,
      args({prompt, channel, category}) {
        if (!channel) throw new Clarify("请确认渠道");
        assert.match(prompt, /哪些市场已有方案/u);
        return { category_code: category, view: "layout", channel };
      } }],
  ]);
  const gap = "冰箱哪些市场已有方案而我方缺位？";
  const task = await route("平台电商，" + gap, modules);
  assert.equal(task.question, "PR-04");
  assert.equal(task.prompt, "平台电商，" + gap);
  assert.equal(task.args.channel, "平台电商");
  await assert.rejects(route(gap, modules), error => error.question === "PR-04" &&
    error.missing?.values.join("/") === "专业电商/平台电商" && !error.missing.models.length);
  for (const text of ["有哪些市场？", "市场地图。", "哪些市场有共同成员，", "哪些市场，", "哪些市场和"]) {
    await assert.rejects(route(text + gap, modules), error => error instanceof Clarify && !error.question, text);
  }
  assert.equal((await route("冰箱有哪些市场？", modules)).question, "MR-03");
  modules.set("CI-03", fake);
  await assert.rejects(route(gap, modules), error => error instanceof Clarify && !error.question);
});

test("all 32 business examples preserve exact model spans and explicit scope", async () => {
  assert.deepEqual(examples.map(m => m[1]).sort(), Object.keys(studyCatalog).sort());
  const single = new Set(["MR-05", "BA-06", "PR-06", "CI-05", "MR-06", "PS-01", "CS-01", "CS-02", "CS-03"]);
  for (const [, id, text] of examples) {
    const expected = single.has(id) ? ["容声505"] : id === "PI-02" ? ["容声505", "美菱502"] : [];
    const planned = route(text, one(id, {args(ctx) {
      assert.deepEqual(ctx.models, expected, id);
      assert.equal(ctx.category, text.includes("冰箱") ? "REFRIGERATOR" : undefined);
      if (participantViews[id]) return {view: participantViews[id], channel: ctx.channel};
      if (id === "BA-02") return {view: "brand_risk", brand: "容声", weeks: 4};
      return { lookup: "model", own: ctx.models[0], competitor: ctx.models[1], channel: ctx.channel };
    }}));
    // These three approved examples do not name a mandatory channel.
    if (participantViews[id]) {
      await assert.rejects(planned, e => e instanceof Clarify && e.question === id && /渠道/u.test(e.message));
      continue;
    }
    const task = await planned;
    assert.equal(task.tool, studyCatalog[id].tool);
    assert.equal(task.prompt, text);
  }
});

test("named and nested participants cannot bypass channel, selection or scope before reading", async () => {
  const channel = "专业电商";
  const query = (id, args, prompt = "冰箱专业电商") =>
    route(prompt, one(id, {args: () => ({view: participantViews[id], channel, ...args})}));
  const valid = await query("PS-03", {compare_channel: "平台电商"}, "冰箱专业电商与平台电商价序");
  assert.equal(valid.args.category_code, "REFRIGERATOR");
  assert.equal(valid.args.compare_channel, "平台电商");
  assert.equal((await query("PI-03", {})).args.view, "portfolio_plan");
  await assert.rejects(query("PS-03", {compare_channel: "平台电商"}), /渠道/);
  await assert.rejects(query("PI-03", {}, "冰箱平台电商"), /渠道/);
  await assert.rejects(query("PI-03", {}, "冰箱专业电商撤下 AB-301X"), /授权/);
  await assert.rejects(query("PS-02", {promotion_selection: {brand: "甲牌", objective: "volume"}}), /授权/);
  await assert.rejects(query("PS-02", {promotion_brief: {items: [{sku: "code"}]}}), /授权/);
  await assert.rejects(query("PS-03", {pricing_trial: {items: []}}), /授权/);
  await assert.rejects(query("PI-03", {participants: {members: []}}), /participants/);
  await assert.rejects(query("PI-03", {view: "pricing_ladder"}), /participants/);
  await assert.rejects(query("PS-03", {category_code: "TV"}), /parameters/);
  await assert.rejects(query("PS-03", {version: "client"}), /parameters/);
  await assert.rejects(query("MR-04", {view: "size", promotion_selection: {}}), /participants/);
});

// The initial utterance may omit information needed by the underlying view.
// A clarification must identify the right study and its missing inputs.
const missingInput = {
  "MR-05": /(?=.*品类)(?=.*完整型号)/u, "MR-06": /(?=.*品类)(?=.*完整型号)/u,
  "PR-06": /渠道|对照|条件/u, "PR-04": /渠道/u, "CR-04": /渠道/u,
  "PR-02": /渠道|条件/u, "PS-02": /渠道|目标/u, "PS-03": /渠道/u,
  "PI-01": /市场|渠道/u, "PI-02": /渠道|完整型号/u, "PI-03": /渠道/u,
  "CS-01": /人群|家庭|选购|需求/u, "CS-02": /人群|家庭|目标|渠道/u,
  "CS-03": /人群|家庭|目标|渠道/u,
};

// Keep the real Feishu handler, picker and planner together. Stop at the
// worker boundary with no report, model call, socket or real delivery.
async function chatPlan(prompt, chat, options) {
  const requests = [], sent = [], notices = [];
  const handle = createHandler({ agentId: "study-test" }, {
    ask: async (_, text, signal, resume) => {
      requests.push({ text, resume });
      if (options && !resume) return dispatch(text, signal, {
        read: () => ({ status: "choose_model", field: "sku", options }),
      });
      return { clarification: "stop before report" };
    },
    send: async (_, id, card) => { sent.push(card); return id + "_reply"; },
  });
  const enter = (text, id) => handle({
    sendPolicy: "allow", ctx: { Provider: "feishu", ChatType: chat, SenderId: "reader", To: "room",
      SessionKey: "agent:study-test:feishu:" + chat, CommandBody: text, MessageSid: id },
  }, { cfg: { channels: { feishu: {} } }, recordProcessed() {}, markIdle() {},
    dispatcher: { sendFinalReply: msg => notices.push(msg.text) } });
  await enter(prompt, "om_first");
  assert.deepEqual(requests, [{ text: prompt, resume: undefined }], chat + " " + prompt);
  if (options) {
    assert.equal(sent.length, 1, prompt);
    await enter("2", "om_second");
    assert.equal(requests.length, 2, prompt);
    assert.ok(requests[1].resume, prompt);
  }
  assert.deepEqual(notices, ["stop before report"], prompt);
  const { text, resume } = requests.at(-1);
  return plan(text, () => assert.fail("unexpected classifier for " + text), resume);
}

test("each installed study receives its planned question and only its own Skill supplement", async () => {
  for (const [, id, prompt] of examples) {
    if (!existsSync(new URL("./studies/" + id + ".mjs", import.meta.url))) {
      assert.equal(hasStudyIntent(prompt), false, "unexpected overlap with " + id + " " + prompt);
      continue;
    }
    assert.equal(hasStudyIntent(prompt), true, id);
    for (const chat of ["direct", "group"]) {
      try {
        const task = await chatPlan(prompt, chat);
        assert.equal(task.question, id, prompt);
        assert.equal(task.skill, studyCatalog[id].skill);
      } catch (error) {
        if (!(error instanceof Clarify) || !missingInput[id]) throw error;
        assert.equal(error.question, id, prompt);
        assert.match(error.message, missingInput[id]);
      }
    }
    assert.ok(skillInstructions(studyCatalog[id].skill, id).trim());
  }
});

test("installed studies do not divert adjacent single-product, comparison and operating questions", async () => {
  for (const [id, prompt] of [
    ["CR-05", "XX-654QR(B) 平台电商哪些对手也主打净化？"],
    ["CR-06", "XX-654QR(B) 和 ZY-59000 机身宽度最多 745 mm 哪款符合？"],
    ["PR-05", "XX-654QR(B) 的净化技术是什么？"],
    ["CI-04", "XX-654QR(B)回应了哪些家庭的净化需求？"],
    ["BA-05", "XX-654QR(B) 平台电商近四周少卖多少台？"],
    ["CR-07", "美菱502价格这么低，对我们哪些产品有影响？这些产品的销量有没有受到冲击？"],
  ]) {
    for (const chat of ["direct", "group"]) assert.equal((await chatPlan(prompt, chat)).question, id, prompt);
  }
  if (existsSync(new URL("./studies/MR-04.mjs", import.meta.url))) {
    for (const chat of ["direct", "group"]) {
      const map = await chatPlan("冰箱市场包含哪些细分市场？", chat);
      const size = await chatPlan("平台电商的冰箱，最近4周哪些细分市场占比升了？", chat);
      assert.equal(map.question, "MR-03");
      assert.equal(size.question, "MR-04");
      assert.deepEqual([size.args.dimension, size.args.channel, size.args.weeks], ["market", "平台电商", 4]);
      if (existsSync(new URL("./studies/CI-03.mjs", import.meta.url))) {
        const demand = await chatPlan("冰箱关注点“耗电量”的成交规模", chat);
        assert.equal(demand.question, "CI-03");
        assert.equal(demand.tool, "get_consumer_map");
        assert.deepEqual(demand.args.path_filter, { concern: "耗电量" });
      }
      if (existsSync(new URL("./studies/PR-03.mjs", import.meta.url))) {
        for (const prompt of ["冰箱同一种价值有哪些技术和产品方案？各方案覆盖哪些机型、价位和成交规模？",
          "冰箱哪些价值成交规模最大？"]) {
          const value = await chatPlan(prompt, chat);
          assert.equal(value.question, "PR-03");
          assert.equal(value.tool, "get_product_value_map");
          assert.equal(value.args.rank_by, "revenue");
        }
      }
    }
  }
});

test("selecting a candidate changes only the subject and locks the same version and conditions", async () => {
  const options = ["A", "B"].map(k => ({
    category_code: "REFRIGERATOR", brand: "样牌", sku: "key" + k, model: "XY-505" + k, version: "v1",
  }));
  for (const [id, prompt] of [
    ["CI-05", "顾客为什么放弃了样牌505？"],
    ["CS-01", "样牌505主卖点怎么调？"],
    ["PR-06", "样牌505专业电商和同档比，机身厚度最多 60 cm，符合条件吗？"],
  ]) {
    if (!existsSync(new URL("./studies/" + id + ".mjs", import.meta.url))) continue;
    const initial = await plan(prompt, () => assert.fail("missed " + id));
    assert.equal(initial.question, id);
    if (id === "PR-06") {
      assert.equal(initial.args.channel, "专业电商");
      assert.deepEqual(initial.args.conditions, [{ metric: "body_depth", maximum: "60", unit: "cm" }]);
    }
    for (const chat of ["direct", "group"]) {
      const task = await chatPlan(prompt, chat, options);
      assert.equal(task.question, id);
      assert.equal(task.via, "selection");
      assert.equal(task.prompt, prompt.replace("样牌505", "样牌 XY-505B"));
      assert.deepEqual(task.args, { ...initial.args, sku: "XY-505B", version: "v1" });
      assert.equal(task.study.picks[0].sku, "keyB");
    }
  }
});

const priceRelation = "品牌、系列、型号和渠道之间的价格关系怎么定？";
const tierValue = "不同系列的价格档位怎么划，相邻型号多提供什么价值才值得拉开价差？常规价和活动价如何衔接？";

test("only incidental price and value matches yield to a ladder question", async () => {
  const ladder = one("PS-03", { args: ctx => ({ view: "pricing_ladder", channel: ctx.channel }) });
  const price = one("PS-01", { match: ({prompt}) => /价格.{0,6}怎么定|试价/u.test(prompt) ? 2 : 0 });
  const brand = one("PR-01", { match: ({prompt}) => /价值/u.test(prompt) ? 2 : 0 });
  const map = one("PR-03", { match: ({prompt}) => /什么价值|价值地图/u.test(prompt) ? 2 : 0 });
  const entries = [...ladder, ...price, ...brand, ...map];
  const prefix = "甲牌冰箱专业电商";
  for (const order of [entries, entries.toReversed()]) {
    for (const part of [priceRelation, tierValue, priceRelation + tierValue]) {
      const prompt = prefix + part;
      const task = await route(prompt, new Map(order));
      assert.deepEqual(task.study.sequence, ["PS-03"]);
      assert.equal(task.prompt, prompt);
    }
  }
  for (const part of [priceRelation + "怎么试价？", tierValue + "产品价值地图呢？",
    tierValue + "品牌还有什么价值？", "相邻型号多提供什么价值？价差怎么定？",
    "容声505" + priceRelation, "市场「" + priceRelation + "」的价格体系"]) {
    await assert.rejects(route(prefix + part, new Map(entries)), /先了解/, part);
  }
  await assert.rejects(route(prefix + tierValue, new Map([...entries, ...market])), /先了解/);
});

if (existsSync(new URL("./studies/PS-03.mjs", import.meta.url))) {
  test("installed ladder keeps the original channel direction, week and brand, or asks for them", async () => {
    const direct = text => plan(text, () => assert.fail("unexpected classifier"));
    for (const [base, compare] of [["专业电商", "平台电商"], ["平台电商", "专业电商"]]) {
      for (const part of [priceRelation, tierValue]) {
        const prompt = "冰箱以" + base + "为基准，对照" + compare + "，" + part;
        const task = await direct(prompt);
        assert.equal(task.prompt, prompt);
        assert.deepEqual(task.args, {category_code: "REFRIGERATOR", channel: base,
          compare_channel: compare, view: "pricing_ladder", weeks: 1});
        for (const prefix of ["", "冰箱", "冰箱专业电商和平台电商"]) {
          await assert.rejects(direct(prefix + part), error => error.question === "PS-03" &&
            error.message.includes(prefix ? "基准" : "品类"));
        }
      }
      await assert.rejects(direct("冰箱" + base + priceRelation), /基准/);
      const scoped = await direct("甲牌冰箱" + base + "26W50" + tierValue);
      assert.deepEqual(scoped.args, {category_code: "REFRIGERATOR", brand: "甲牌", channel: base,
        week: "26W50", view: "pricing_ladder", weeks: 1});
      await assert.rejects(direct("冰箱" + base + tierValue + "如果直减200元呢？"), Clarify);
    }
  });
}

test("brand and category value collisions require exactly one complete interpretation", async () => {
  const prompt = "甲牌冰箱主打哪些产品价值";
  const brand = one("PR-01", { args: ctx => {
    assert.equal(ctx.prompt, prompt);
    return { category_code: ctx.category, brand: "甲牌" };
  } });
  const map = one("PR-03");
  const reject = { args: () => { throw new Clarify("范围不符"); } };
  const onlyBrand = [...brand, ...one("PR-03", reject)];
  for (const entries of [onlyBrand, onlyBrand.toReversed()]) {
    const task = await route(prompt, new Map(entries));
    assert.deepEqual(task.study.sequence, ["PR-01"]);
    assert.equal(task.args.brand, "甲牌");
  }
  const category = await route("冰箱主打哪些产品价值", new Map([...map, ...one("PR-01", reject)]));
  assert.deepEqual(category.study.sequence, ["PR-03"]);
  assert.equal(category.args.brand, undefined);
  for (const entries of [[...brand, ...map], [...one("PR-01", reject), ...one("PR-03", reject)],
    [...onlyBrand, ...market]]) {
    await assert.rejects(route(prompt, new Map(entries)), /先了解/);
  }
  const broken = one("PR-03", { args() { throw Error("broken parser"); } });
  await assert.rejects(route(prompt, new Map([...brand, ...broken])), /broken parser/);
});

if (existsSync(new URL("./studies/PR-01.mjs", import.meta.url)) &&
    existsSync(new URL("./studies/PR-03.mjs", import.meta.url))) {
  test("the installed product value studies preserve the original brand, code or category", async () => {
    const direct = text => plan(text, () => assert.fail("unexpected classifier"));
    for (const [prompt, brand] of [["容声冰箱一直在讲什么价值", "容声"], ["容声冰箱主打哪些产品价值", "容声"],
      ["海尔冰箱有哪些价值是多款重复的", "海尔"], ["甲牌空调的产品价值编码 Value_01 有哪些支撑机型", "甲牌"]]) {
      const task = await direct(prompt);
      assert.equal(task.question, "PR-01", prompt);
      assert.equal(task.args.brand, brand);
      assert.equal(task.args.value_code, prompt.includes("Value_01") ? "Value_01" : undefined);
    }
    for (const prompt of ["冰箱主打哪些产品价值", "冰箱价值「多款共同价值」有哪些方案"]) {
      const task = await direct(prompt);
      assert.equal(task.question, "PR-03");
      assert.equal(task.args.brand, undefined);
    }
    for (const prompt of ["容声冰箱主打哪些产品价值，只看专业电商", "容声和海尔冰箱主打哪些产品价值",
      "容声冰箱最近四周主打哪些产品价值", "容声冰箱主打哪些产品价值，只看甲系列"]) {
      await assert.rejects(direct(prompt), Clarify, prompt);
    }
  });
}

test("a rival layout collision may resolve to a named rival but never to a broader query", async () => {
  const prompt = "甲牌冰箱产品布局如何";
  const reject = { args() { throw new Clarify("范围不符"); } };
  const rival = (brand, view = "competitor_profile") => one("CR-01", { args: () => ({ brand, view }) });
  for (const id of ["MR-03", "PR-04"]) {
    const valid = [...one(id, reject), ...rival("甲牌")];
    for (const entries of [valid, valid.toReversed()]) {
      const task = await route(prompt, new Map(entries));
      assert.deepEqual(task.study.sequence, ["CR-01"]);
      assert.equal(task.args.brand, "甲牌");
    }
    for (const entries of [[...one(id), ...one("CR-01", reject)], [...one(id), ...rival("甲牌")],
      [...valid, ...one("CI-03", reject)], [...one(id, reject), ...one("CR-01", reject)],
      ...[rival(""), rival(undefined), rival("乙牌"), rival("甲牌", "layout")].map(r => [...one(id, reject), ...r])]) {
      await assert.rejects(route(prompt, new Map(entries)), /先了解/);
    }
    for (const text of ["排除" + prompt, "平台电商" + prompt, "平台电商和专业电商" + prompt, "冰箱市场「甲牌」产品布局如何"]) {
      await assert.rejects(route(text, new Map(valid)), /先了解/);
    }
  }
});

if (["CR-01", "MR-03", "PR-04"].every(id => existsSync(new URL("./studies/" + id + ".mjs", import.meta.url)))) {
  test("installed studies distinguish a named competitor's layout from our coverage and the market map", async () => {
    const direct = text => plan(text, () => assert.fail("unexpected classifier"));
    for (const [prompt, brand, scope] of [
      ["美菱冰箱主要铺在哪个价位，哪些战场", "美菱", {}],
      ["美菱冰箱主要铺在哪个价位，哪些战场，截至26W50近四周", "美菱", { week: "26W50", weeks: 4 }],
      ["美菱冰箱产品布局如何", "美菱", {}],
      ["平台电商甲牌冰箱产品布局如何", "甲牌", { channel: "平台电商" }],
      ["冰箱美菱产品布局如何", "美菱", {}],
      ["美菱多门冰箱产品布局如何", "美菱", { market: "多门冰箱" }],
      ["美菱冰箱产品布局如何，专业电商近四周", "美菱", { channel: "专业电商", weeks: 4 }],
    ]) {
      const task = await direct(prompt);
      assert.equal(task.question, "CR-01", prompt);
      assert.deepEqual(task.args, { category_code: "REFRIGERATOR", view: "competitor_profile", brand, weeks: 1, ...scope });
    }
    for (const prompt of ["冰箱产品布局如何", "我方冰箱产品布局如何"]) {
      await assert.rejects(direct(prompt), error => error.question === "PR-04" &&
        error.missing?.values.join("/") === "专业电商/平台电商");
    }
    assert.equal((await direct("平台电商冰箱产品布局如何")).question, "PR-04");
    assert.equal((await direct("冰箱有哪些战场")).question, "MR-03");
    const market = await direct("冰箱市场为「美菱冰箱产品布局」有哪些战场");
    assert.equal(market.question, "MR-03");
    assert.equal(market.args.market, "美菱冰箱产品布局");
    for (const prompt of ["美菱和甲牌冰箱产品布局如何", "美菱冰箱产品布局如何，专业电商和平台电商",
      "平台电商美菱和甲牌冰箱产品布局如何", "平台电商排除美菱冰箱产品布局如何", "美菱冰箱产品布局如何，近十四周",
      "排除美菱冰箱产品布局如何", "美菱冰箱产品布局如何，只看3000元以上", "美菱冰箱主攻哪些战场，排除专业电商"]) {
      await assert.rejects(direct(prompt), Clarify, prompt);
    }
  });
}

test("only a verified battlefield scope can resolve an environment and catalog collision", async () => {
  const prompt = "多门冰箱战场 M4-01 专业电商最近2周市场、需求和竞争发生了什么变化？";
  const args = { view: "environment", market: "多门冰箱", fields: ["M4-01"], channel: "专业电商", weeks: 2 };
  const changes = patch => one("BA-03", { args: ctx => {
    assert.equal(ctx.prompt, prompt);
    return { ...args, ...patch };
  } });
  const reject = { args() { throw new Clarify("范围不符"); } };
  const catalog = one("MR-03", { ...reject, match: ({ prompt }) => prompt.includes("M4-01") ? 2 : 0 });
  const pair = [...changes(), ...catalog];
  for (const entries of [pair, pair.toReversed()]) {
    const task = await route(prompt, new Map(entries));
    assert.deepEqual(task.study.sequence, ["BA-03"]);
    assert.deepEqual(task.args, { ...args, category_code: "REFRIGERATOR" });
    assert.equal(task.prompt, prompt);
  }
  const accepted = one("MR-03", { args: () => ({ channel: "专业电商" }) });
  for (const entries of [[...accepted, ...changes()], [...accepted, ...one("BA-03", reject)],
    [...catalog, ...one("BA-03", reject)], [...pair, ...one("CR-03", reject)],
    [...one("MR-03", reject), ...changes()]]) {
    await assert.rejects(route(prompt, new Map(entries)), /先了解/);
  }
  for (const patch of [{ view: "size" }, { market: "三门冰箱" }, { market: "" }, { channel: undefined },
    { fields: undefined }, { fields: ["M4-02"] }, { fields: ["M4-01", "M4-02"] }]) {
    await assert.rejects(route(prompt, new Map([...catalog, ...changes(patch)])), /先了解/);
  }
});

test("category demand rankings keep the requested axis and metric, never a made-up brand", async () => {
  const entries = await Promise.all(["CI-03", "MR-01"].map(async id =>
    [id, (await import("./studies/" + id + ".mjs")).default]));
  for (const modules of [new Map(entries), new Map(entries.toReversed()), undefined]) {
    const ask = text => plan(text, assert.fail, undefined, modules);
    for (const [word, axis] of [["客群", "audience"], ["人群", "audience"], ["消费群体", "audience"],
      ["场景", "scene"], ["关注点", "concern"], ["用户任务", undefined]]) {
      for (const [label, metric] of [["销量", "units"], ["销售额", "revenue"]]) {
        const prompt = "冰箱" + word + label + "排名如何？";
        const task = await ask(prompt);
        assert.equal(task.question, "CI-03");
        assert.equal(task.prompt, prompt);
        assert.equal(task.tool, "get_consumer_map");
        assert.deepEqual(task.args, {category_code: "REFRIGERATOR", view: "demand", weeks: 1,
          limit: 5, metric, ...(axis && {rank_dimension: axis})});
        for (const channel of ["平台电商", "专业电商"])
          await assert.rejects(ask(channel + prompt), e => e instanceof Clarify && e.question === "CI-03");
      }
    }
    const scoped = await ask("截至26W49，近四周洗衣机场景销售额排名如何？");
    assert.equal(scoped.args.week, "26W49");
    assert.equal(scoped.args.weeks, 4);
    assert.equal(scoped.args.category_code, "WASHER");
    assert.equal(scoped.args.rank_dimension, "scene");
    for (const phrase of ["给我列出冰箱不同客群的销量排名", "冰箱客群按销售额排名如何？",
      "冰箱按客群看销量排名", "冰箱客群的销量和销售额排名如何？", "冰箱客群销量排名如何？哪些品牌在覆盖？"]) {
      const ranked = await ask(phrase);
      assert.equal(ranked.question, "CI-03", phrase);
      assert.equal(ranked.args.rank_dimension, "audience", phrase);
    }
    const comparison = await ask("冰箱按客群销量排名26W50对比26W49");
    assert.equal(comparison.args.compare_week, "26W49");
    const brand = await ask("冰箱美菱销量排名如何？");
    assert.equal(brand.question, "MR-01");
    assert.equal(brand.args.brand, "美菱");
    const labeled = await ask("冰箱市场「用户任务销量排名」美菱的排名如何？");
    assert.equal(labeled.question, "MR-01");
    assert.equal(labeled.args.market, "用户任务销量排名");
  }
});

test("a consumer ranking cannot absorb a second ranking, brand, market or filter", async () => {
  const prompt = "冰箱客群销量排名如何？";
  for (const extra of ["机型排名如何？", "品牌排名如何？", "美菱冰箱销量排名如何？", "品牌份额是多少？",
    "市场「客群」", "冰箱哪些场景有成交规模？", "冰箱用户任务销量排名如何？", "近十四周", "只看线下", "排除海尔"]) {
    for (const text of [prompt + extra, extra + "，" + prompt])
      await assert.rejects(dispatch(text, signal, {classify: assert.fail, pick: assert.fail, read: assert.fail}),
        Clarify, text);
  }
});

test("an environment request must bind the only external channel and the full period", async () => {
  const prompt = "最近四周冰箱市场、需求和竞争发生了什么变化？只看专业电商";
  const modules = change => one("BA-03", {args: () => ({category_code: "REFRIGERATOR",
    view: "environment", channel: "专业电商", weeks: 4, ...change})});
  const task = await route(prompt, modules());
  assert.equal(task.args.channel, "专业电商");
  assert.equal(task.prompt, prompt);
  for (const change of [{view: "size"}, {weeks: 0}, {weeks: 14}, {weeks: "4"}, {channel: "平台电商"}])
    await assert.rejects(route(prompt, modules(change)), Clarify);
  await assert.rejects(route(prompt + "和平台电商", modules()), Clarify);
});

test("a design audience or proposed lead role is not a second request for a brand profile", async () => {
  const market = "专业电商，基础市场「多门冰箱」，";
  const portfolio = "一个品类的产品线怎么安排？哪些客群、价位和价值战场需要覆盖？" +
    "哪些型号负责主销、升级或补位，哪些应当合并或退出？";
  for (const [id, other, queries, params, separate] of [
    ["PI-01", "CI-01", [market + "下款冰箱应该优先定义什么产品，服务谁？",
      market + "请定义一款新冰箱，面向哪些人，解决什么问题？", market + "新产品如何设计，目标客群是谁？",
      market + "下款冰箱怎么定义，重点面向什么样的消费者？", market + "请定义一款新冰箱，主要服务哪几类家庭？",
      market + "下一款冰箱怎么定义，为哪些人解决什么问题？"],
    { view: "new_product", market: "多门冰箱", weeks: 1 }, "容声冰箱主要服务哪些人？"],
    ["PI-03", "CR-01", ["容声冰箱专业电商，" + portfolio],
    { view: "portfolio_plan", brand: "容声", weeks: 4 }, "美菱冰箱主销哪些价位？"],
  ]) {
    const neighbor = (await import("./studies/" + other + ".mjs")).default;
    for (const prompt of queries) {
      const args = { ...params, channel: "专业电商", category_code: "REFRIGERATOR" };
      const entry = one(id, { args: ctx => {
        assert.equal(ctx.prompt, prompt);
        return { ...args };
      } });
      const both = [...entry, [other, neighbor]];
      for (const order of [both, both.toReversed()]) {
        const modules = new Map(order);
        const task = await route(prompt, modules);
        assert.equal(task.question, id);
        assert.deepEqual(task.args, args);
        assert.equal(task.prompt, prompt);
        for (const conflict of [separate + prompt, prompt + separate]) {
          await assert.rejects(route(conflict, modules), Clarify, conflict);
        }
        await assert.rejects(route(prompt + " AB-301X", new Map([...entry, ...one(other)])), Clarify);
        await assert.rejects(route(prompt, new Map([...order, ...one("BA-04")])), Clarify);
      }
    }
  }
});

test("a planning week alone cannot turn a new design into a competitor launch", async () => {
  const rival = (await import("./studies/CR-02.mjs")).default;
  const prefix = "专业电商，基础市场「多门冰箱」，";
  const question = "新品冰箱怎么规划？";
  const args = { category_code: "REFRIGERATOR", market: "多门冰箱", channel: "专业电商",
    view: "new_product", weeks: 1, week: "26W03" };
  const design = one("PI-01", { args: () => ({ ...args }) });
  const prompt = prefix + "26W03，" + question;
  const both = [...design, ["CR-02", rival]];
  for (const order of [both, both.toReversed()]) {
    const task = await route(prompt, new Map(order));
    assert.equal(task.question, "PI-01");
    assert.equal(task.prompt, prompt);
    assert.deepEqual(task.args, args);
    await assert.rejects(route(prompt, new Map([...order, ...one("CI-01")])), Clarify);
    for (const extra of ["美菱冰箱最近有没有新品？", "有上新吗？", "价格策略变了吗？", "另问新品", " AB-301X "]) {
      for (const mixed of [extra + prompt, prompt + extra])
        await assert.rejects(route(mixed, new Map(order)), Clarify, mixed);
    }
  }
});

test("the local product action cannot silence an independent brand or competitor clause", async () => {
  for (const [id, profile, prompt] of [
    ["PI-01", "CI-01", "新冰箱怎么定义？容声冰箱服务谁？"],
    ["PI-01", "CI-01", "请定义一款新冰箱，容声服务哪些人群？"],
    ["PI-01", "CI-01", "新冰箱怎么定义，面向哪些人？美菱冰箱目标客群是谁？"],
    ["PI-01", "CI-01", "新冰箱怎么定义？另外，目标客群是谁？"],
    ["PI-01", "CI-01", "基础市场「下款产品定义」，服务谁？"],
    ["PI-03", "CR-01", "竞争品牌在什么价位负责主销、升级或补位，哪些合并或退出？"],
    ["PI-03", "CR-01", "哪些战场负责主销、升级或补位，哪些要合并？主销价档在哪里？"],
    ["PI-03", "CR-01", "哪个价位负责主销、升级或补位？"],
  ]) {
    const neighbor = (await import("./studies/" + profile + ".mjs")).default;
    const modules = new Map([...one(id, { args: assert.fail }), [profile, neighbor]]);
    await assert.rejects(route("冰箱专业电商，" + prompt, modules), Clarify, prompt);
  }
});

test("installed design studies preserve the scope and leave standalone brand questions intact", async () => {
  const audience = "容声冰箱主要服务哪些人？";
  const rival = "美菱冰箱在哪些价带和战场重点布局？";
  assert.equal((await plan(audience)).question, "CI-01");
  assert.equal((await plan(rival)).question, "CR-01");
  const shared = { category_code: "REFRIGERATOR", channel: "专业电商" };
  for (const [id, question, other, args] of [
    ["PI-01", "专业电商，基础市场「多门冰箱」，请定义一款新冰箱，面向哪些人，解决什么问题？",
      audience, { view: "new_product", market: "多门冰箱", weeks: 1 }],
    ["PI-03", "容声冰箱专业电商，一个品类的产品线怎么安排？哪些客群、价位和价值战场需要覆盖？" +
      "哪些型号负责主销、升级或补位，哪些应当合并或退出？",
    rival, { view: "portfolio_plan", brand: "容声", weeks: 4 }],
  ]) {
    if (!existsSync(new URL("./studies/" + id + ".mjs", import.meta.url))) continue;
    const task = await plan(question);
    assert.equal(task.question, id);
    assert.equal(task.prompt, question);
    assert.deepEqual(task.args, { ...shared, ...args });
    for (const extra of [other, "只看上海门店", "另外查平台电商"]) {
      await assert.rejects(plan(question + extra), Clarify);
      await assert.rejects(plan(extra + question), Clarify);
    }
  }
});

if (existsSync(new URL("./studies/BA-03.mjs", import.meta.url))) {
  test("installed environment study keeps exclusive channel wording without widening subsets", async () => {
    const direct = text => plan(text, () => assert.fail("unexpected classifier"));
    const q = "最近四周冰箱市场、需求和竞争发生了什么变化？";
    for (const channel of ["专业电商", "平台电商"]) {
      const only = "只看" + channel;
      const expected = {category_code: "REFRIGERATOR", channel, weeks: 4, view: "environment"};
      for (const prompt of [q + only, only + "，" + q, "仅看" + channel + "，" + q])
        assert.deepEqual((await direct(prompt)).args, expected, prompt);
      const prompt = only + "，冰箱市场「专业电商多门」战场 M4-01 最近四周市场、需求和竞争怎么变了？";
      assert.deepEqual((await direct(prompt)).args, {...expected, market: "专业电商多门", fields: ["M4-01"]});
      for (const tail of ["的本品", "的末周", "只看竞品", "，只看同款", "高价带", "城南店", "2000元以上"])
        await assert.rejects(direct(q + only + tail), Clarify, tail);
    }
  });

  test("installed studies preserve a battlefield on changes and keep independent member requests separate", async () => {
    const direct = text => plan(text, () => assert.fail("unexpected classifier"));
    const suffix = "专业电商最近2周市场、需求和竞争发生了什么变化？";
    for (const [market, name] of [["多门冰箱", "多门冰箱"], ["冰箱市场「多门冰箱」", "多门冰箱"],
      ["冰箱市场为「平台电商产品布局」", "平台电商产品布局"], ["冰箱市场「M1-02 厨房」", "M1-02 厨房"]]) {
      const text = market + "战场 m4-01 " + suffix;
      const task = await direct(text);
      assert.equal(task.question, "BA-03");
      assert.equal(task.prompt, text);
      assert.deepEqual(task.args, { category_code: "REFRIGERATOR", view: "environment", market: name,
        fields: ["M4-01"], channel: "专业电商", weeks: 2 });
    }
    assert.equal((await direct("多门冰箱战场 M4-01 有哪些机型")).question, "MR-03");
    assert.equal((await direct("多门冰箱战场 M4-01 谁领先")).question, "CR-03");
    for (const prefix of ["多门冰箱战场 M4-01 只看末周", "冰箱战场 M4-01 ", "多门冰箱战场 M4-01 和 M4-02 ",
      "多门冰箱战场 M4-01 有哪些战场，", "多门冰箱战场 M4-01 成员有哪些，", "多门冰箱战场 M4-01 平台电商与"]) {
      await assert.rejects(direct(prefix + suffix), Clarify, prefix);
    }
  });
}

test("brand risk may qualify growth and share together, never an additional market request", async () => {
  const ask = "近三周样牌冰箱只看专业电商，增长是不是就靠一款？哪些市场持续失份额，哪些新增长点值得关注？";
  const query = { view: "brand_risk", brand: "样牌", channel: "专业电商", weeks: 3 };
  const risk = patch => one("BA-02", { args: ({ prompt }) => {
    assert.ok(prompt.includes(ask));
    return { ...query, ...patch };
  } });
  const others = [
    ...one("BA-01", { match: ({prompt}) => /靠|来源/u.test(prompt) ? 2 : 0 }),
    ...one("MR-01", { match: ({prompt}) => /份额|地位/u.test(prompt) ? 2 : 0 }),
    ...one("MR-04", { match: ({prompt}) => /增长|份额|规模/u.test(prompt) ? 2 : 0 }),
  ];
  for (const entries of [[...risk(), ...others], [...others, ...risk()], [...risk()]]) {
    const modules = new Map(entries);
    const task = await route(ask, modules);
    assert.equal(task.question, "BA-02");
    assert.deepEqual(task.args, { ...query, category_code: "REFRIGERATOR" });
    for (const extra of ["市场规模多少？", "市场有多大？", "大盘如何？", "份额呢？", "品牌地位如何？",
      "增长来自哪里？", "增长来自大盘还是份额？", "哪些市场有增长空间？", "均价如何？", "谁拉动销量？"]) {
      await assert.rejects(route(extra + ask, modules), Clarify);
      await assert.rejects(route(ask + extra, modules), Clarify);
    }
  }
  for (const patch of [{brand: ""}, {brand: "乙牌"}, {weeks: 0}, {weeks: 14}, {weeks: 2.5},
    {view: "brand_performance"}, {channel: "平台电商"}]) {
    await assert.rejects(route(ask, new Map([...others, ...risk(patch)])), Clarify);
  }
  await assert.rejects(route(ask, new Map([...risk(), ...one("MR-04")])), Clarify);
  await assert.rejects(route(ask, new Map([...risk(), ...others, ...one("MR-02")])), Clarify);
  const mixed = "样牌冰箱经营风险和机会有哪些？哪些市场有增长空间？";
  const exclusive = one("BA-02", { match: ({prompt}) => /经营风险/u.test(prompt) && !/增长空间/u.test(prompt) ? 2 : 0 });
  assert.equal(hasStudyIntent(mixed, exclusive), true);
  await assert.rejects(route(mixed, exclusive), Clarify);
  assert.equal(hasStudyIntent("样牌冰箱哪些市场有增长空间？", exclusive), false);
});

if (existsSync(new URL("./studies/BA-02.mjs", import.meta.url))) {
  test("installed risk keeps literal markets, brand, channel and weeks, including shorthand", async () => {
    for (const [subject, brand] of [["容声冰箱", "容声"], ["冰箱美的", "美的"], ["海尔洗衣机", "海尔"]]) {
      for (const channel of ["平台电商", "专业电商"]) {
        const head = "近三周" + subject + "只看" + channel + "，";
        for (const tail of ["最值得先处理的风险和机会有哪些？", "增长是不是就靠一款？", "哪块一直掉份额？",
          "哪些市场持续失份额？", "重点市场的销额份额持续下滑吗？", "哪些新增长点值得关注？", "爆款依赖有多大？",
          "增长是否依赖少数品类、渠道或爆款？哪些重要市场持续失份额，哪些新增长点值得关注？"]) {
          const task = await plan(head + tail);
          assert.equal(task.question, "BA-02");
          assert.equal(task.args.brand, brand);
          assert.equal(task.args.view, "brand_risk");
          assert.equal(task.args.channel, channel);
          assert.equal(task.args.weeks, 3);
          for (const extra of ["份额多少？", "市场规模有多大？", "增长来自大盘还是份额？",
            "哪些市场有增长空间？", "品牌地位如何？", "经营表现如何？", "市场变了吗？"]) {
            await assert.rejects(plan(head + tail + extra), Clarify);
            await assert.rejects(plan(head + extra + tail), Clarify);
          }
        }
      }
    }
    const task = await plan("容声冰箱市场为「平台电商增长空间」只看专业电商，哪些市场持续失份额？");
    assert.equal(task.args.channel, "专业电商");
    assert.equal(task.args.market, "平台电商增长空间");
    for (const prefix of ["平台电商与专业电商", "只看专业电商的东区", "近十四周", "市场为「平台电商」"])
      await assert.rejects(plan("容声冰箱" + prefix + "，增长是不是就靠一款？"), Clarify);
  });
}

test("brand drivers qualify metrics but cannot replace an independent market request", async () => {
  const text = "近四周样牌冰箱只看专业电商，销额增长来自哪里？";
  const query = { view: "brand_performance", brand: "样牌", channel: "专业电商", weeks: 4 };
  const driver = patch => one("BA-01", { args: ({ prompt }) => {
    assert.ok(prompt.includes(text));
    return { ...query, ...patch };
  } });
  const size = one("MR-04", { match: ({ prompt }) => /销额|销量|增长|份额|规模/u.test(prompt) ? 2 : 0 });
  for (const entries of [[...driver(), ...size], [...size, ...driver()], [...driver()]]) {
    const modules = new Map(entries);
    const task = await route(text, modules);
    assert.equal(task.question, "BA-01");
    assert.deepEqual(task.args, { ...query, category_code: "REFRIGERATOR" });
    for (const extra of ["市场规模有多大？", "市场销量多少？", "市场份额呢？", "市场销量？",
      "市场销量如何变化？", "份额是否变了？", "大盘销量和销额？", "市场增长了吗？", "市场增量有多少？",
      "大盘涨了多少？", "市场变化如何？", "市场均价是多少？", "大盘跌了吗？", "大盘如何？"]) {
      await assert.rejects(route(extra + text, modules), Clarify);
      await assert.rejects(route(text + extra, modules), Clarify);
    }
  }
  for (const patch of [{ brand: "乙牌" }, { brand: "" }, { weeks: 0 }, { weeks: 15 }, { view: "size" },
    { channel: "平台电商" }]) {
    await assert.rejects(route(text, new Map([...driver(patch), ...size])), Clarify);
  }
  await assert.rejects(route(text, new Map([...driver(), ...one("MR-04")])), Clarify);
  await assert.rejects(route(text, new Map([...driver(), ...size, ...one("MR-02")])), Clarify);
});

test("a growth decomposition can name share without requesting market position", async () => {
  const query = { view: "brand_performance", brand: "样牌", weeks: 4 };
  const modules = new Map([
    ...one("MR-01", { match: ({ prompt }) => /份额|地位/u.test(prompt) ? 2 : 0 }),
    ...one("MR-04", { match: ({ prompt }) => /销量|增长|份额/u.test(prompt) ? 2 : 0 }),
    ...one("BA-01", { args: () => ({ ...query }) }),
  ]);
  for (const tail of ["增长来自大盘还是份额？", "销量、销额、均价和份额怎样变化？增长或下滑主要来自哪些产品？"]) {
    const text = "样牌冰箱" + tail;
    assert.equal((await route(text, modules)).question, "BA-01");
    for (const extra of ["市场份额是否上升？", "市场地位如何？"]) {
      await assert.rejects(route(extra + text, modules), Clarify);
      await assert.rejects(route(text + extra, modules), Clarify);
    }
  }
});

if (existsSync(new URL("./studies/BA-01.mjs", import.meta.url))) {
  test("installed brand performance retains its channel without claiming market totals", async () => {
    for (const text of ["容声冰箱销量、销额、均价和份额怎样变化？增长或下滑主要来自哪些品类、渠道、系列和产品？",
      "容声冰箱专业电商增长来自大盘还是份额？"]) {
      const task = await plan(text);
      assert.equal(task.question, "BA-01", text);
      assert.equal(task.args.brand, "容声");
      assert.equal(task.args.channel, text.includes("专业电商") ? "专业电商" : undefined);
    }
    for (const name of ["容声冰箱", "冰箱美的", "海尔洗衣机"]) {
      for (const channel of ["专业电商", "平台电商"]) {
        for (const tail of ["增长来自哪里？", "增长来源是什么？", "销量增长来自哪里？", "品牌增量来自哪里？",
          "增长来自大盘还是份额？", "销量、销额、均价和份额如何变化？增长或下滑主要来自哪些产品？",
          "增长靠大盘、份额还是产品结构？", "销额增长来自哪里？", "谁拖累了销量？"]) {
          const text = "近四周" + name + "只看" + channel + "，" + tail;
          const task = await plan(text);
          assert.equal(task.question, "BA-01", text);
          assert.equal(task.args.channel, channel);
          assert.equal(task.args.weeks, 4);
          assert.ok(name.includes(task.args.brand));
          for (const extra of ["市场规模是多少？", "市场销量多少？", "市场份额呢？", "市场销量？",
            "市场份额是否上升？", "市场销量如何变化？", "市场销售额变了吗？", "大盘销量和销额？"])
            await assert.rejects(plan(text + extra), Clarify, text + extra);
          for (const extra of ["市场增量有多少？", "大盘涨了多少？", "市场变化如何？", "市场均价是多少？",
            "大盘减少了多少？", "市场均价增减多少？", "市场有多少？", "大盘是多少？", "市场多少？"]) {
            await assert.rejects(plan(text + extra), Clarify, text + extra);
            await assert.rejects(plan(text.replace(tail, extra + tail)), Clarify, extra + text);
          }
        }
      }
    }
    for (const limit of ["华东", "城南店", "仓库", "高端款", "和平台电商", "上周", "3000元以上"])
      await assert.rejects(plan("容声冰箱只看专业电商" + limit + "，增长来自哪里？"), Clarify, limit);
    assert.equal((await plan("冰箱平台电商市场规模是多少？")).question, "MR-04");
  });
}

test("only the requested battlefield and market can disambiguate a strength assessment", async () => {
  const text = "最近四周平台电商多门冰箱战场 M4-01 我品在哪个价位更占优";
  const params = { view: "battlefield_strength", market: "多门冰箱", field: "M4-01", weeks: 4, channel: "平台电商" };
  const strength = patch => one("CR-04", { args: ctx => {
    assert.equal(ctx.prompt, text);
    return { ...params, ...patch };
  } });
  const catalog = one("MR-03", { match: ({ prompt }) => prompt.includes("M4-01") ? 2 : 0 });
  for (const pair of [[...strength(), ...catalog], [...catalog, ...strength()]]) {
    const task = await route(text, new Map(pair));
    assert.equal(task.question, "CR-04");
    assert.deepEqual(task.args, { ...params, category_code: "REFRIGERATOR" });
  }
  for (const patch of [{ view: "size" }, { field: undefined }, { field: "M4-03" }, { market: undefined },
    { market: "三门冰箱" }, { channel: undefined }]) {
    await assert.rejects(route(text, new Map([...strength(patch), ...catalog])), Clarify);
  }
  await assert.rejects(route(text, new Map([...strength(), ...one("MR-03")])), Clarify);
  await assert.rejects(route(text, new Map([...strength(), ...catalog, ...one("CR-03")])), Clarify);
  const brand = one("MR-01", { match: ({ prompt }) => /强弱|市场地位/u.test(prompt) ? 2 : 0 });
  const both = new Map([...brand, ...one("CR-04", { args: () => ({ view: "battlefield_strength" }) })]);
  assert.equal((await route("冰箱战场强弱如何", both)).question, "CR-04");
  await assert.rejects(route("冰箱战场强弱如何？市场地位呢？", both), Clarify);
});

if (existsSync(new URL("./studies/CR-04.mjs", import.meta.url))) {
  test("installed strength analysis keeps market qualifiers but cannot take over brands or roster requests", async () => {
    for (const category of ["冰箱", "空调", "洗衣机"]) {
      for (const goal of ["哪些战场我们强，哪些战场我们弱？", "战场强弱如何", "有哪些战场我们强？", "有哪些战场更有优势？"]) {
        const t = await plan(category + goal);
        assert.equal(t.question, "CR-04");
        assert.equal(t.args.market, undefined);
      }
    }
    for (const tail of ["我们有哪些优势和弱点，在哪些战场？", "我们的优势和弱点分别在哪些战场？",
      "我方弱点在哪些战场", "优势在哪些战场？", "强弱在哪些战场？", "我们在哪些战场有哪些优势和弱点？"]) {
      for (const channel of ["", "平台电商", "专业电商"]) {
        const text = "冰箱" + channel + "最近4周，" + tail;
        const t = await plan(text);
        assert.equal(t.question, "CR-04", text);
        assert.equal(t.args.channel, channel || undefined);
        assert.equal(t.args.weeks, 4);
      }
    }
    for (const prefix of ["平台电商", "专业电商", ""]) {
      const t = await plan(prefix + "最近四周多门冰箱战场M4-01我品在哪个价位更占优");
      assert.deepEqual(t.args, { category_code: "REFRIGERATOR", view: "battlefield_strength", limit: 15,
        weeks: 4, market: "多门冰箱", field: "M4-01", ...(prefix && { channel: prefix }) });
    }
    for (const p of ["冰箱有哪些战场？哪些价位有优势？", "冰箱战场M4-01优势在哪", "容声冰箱战场强弱如何",
      "多门冰箱战场M4-01容声在哪个价位更占优", "冰箱战场M4-01有哪些机型，战场强弱如何？",
      "冰箱哪些战场我们强，顺便列出成员", "冰箱战场强弱如何，仅看高端", "华东冰箱战场强弱如何",
      "冰箱战场强弱如何，战场有哪些", "冰箱哪些战场？哪些价位更强？", "冰箱战场有哪些？哪些我们更占优？",
      "冰箱哪些战场更强，分别有哪些成员？", "冰箱弱点在哪些战场？还有哪些战场？"]) {
      await assert.rejects(plan(p), Clarify, p);
    }
    assert.equal((await plan("多门冰箱战场M4-01有哪些机型")).question, "MR-03");
    assert.equal((await plan("冰箱战场谁领先")).question, "CR-03");
    assert.equal((await plan("容声冰箱市场地位如何")).question, "MR-01");
  });
}

test("a channel in a catalog name remains part of the name rather than a transaction filter", async () => {
  const label = "平台电商产品布局", market = "市场为「" + label + "」";
  for (const [id, query] of [
    ["CR-01", "美菱冰箱在" + market + "的产品布局如何"],
    ["CR-01", "美菱冰箱在" + market + "主要铺在哪个价位，哪些战场"],
    ["MR-01", "容声冰箱" + market + "市场份额多少"],
    ["MR-03", "冰箱" + market + "有哪些战场"],
    ["CR-03", "冰箱" + market + "战场M4-01谁领先"],
    ["CR-04", "冰箱" + market + "战场M4-01我方强弱如何"],
    ["MR-04", "冰箱" + market + "的销量"],
    ["BA-04", "冰箱" + market + "组合销量下降"],
    ["BA-01", "容声冰箱" + market + "增长来自哪里？"],
  ]) {
    if (!existsSync(new URL("./studies/" + id + ".mjs", import.meta.url))) continue;
    const direct = prefix => plan(prefix + query, () => assert.fail("unexpected classifier"));
    for (const channel of ["", "专业电商", "平台电商"]) {
      const task = await direct(channel);
      assert.equal(task.question, id);
      assert.equal(task.prompt, channel + query);
      assert.equal(task.args.market, label);
      assert.equal(task.args.channel, channel || undefined);
      assert.deepEqual(task.conditions.channels, channel ? [channel] : []);
    }
    for (const prefix of ["平台电商和专业电商", "不看专业电商", "排除平台电商"]) {
      await assert.rejects(direct(prefix), Clarify, prefix + query);
    }
  }
});

test("ignoring a quoted channel requires a study that actually binds the complete market name", async () => {
  const prompt = "冰箱市场「专业电商目录」有哪些战场";
  for (const id of ["MR-03", "CR-01", "BA-04", "MR-04", "CR-03", "MR-01", "CR-04", "BA-01"]) {
    await assert.rejects(route("冰箱市场「平台电商」有哪些战场", one(id, { args: () => ({ market: "平台电商" }) })), Clarify);
    for (const market of [undefined, "不同市场"]) {
      await assert.rejects(route(prompt, one(id, { args: () => ({ market }) })), Clarify, id);
    }
  }
  await assert.rejects(route(prompt, one("PR-04")), /渠道/);
});

const opportunityFilter = "哪些市场容量大、增长快，而品牌份额仍低？哪些市场已占优势但整体趋缓？";
const opportunityPotential = "哪些市场还有增长潜力？";
test("a brand growth filter does not consume separate market or ranking requests", async () => {
  const subject = "近四周甲牌冰箱只看专业电商，";
  const modules = changes => new Map([
    ...one("MR-01", { match: ({prompt}) => /份额|排名/u.test(prompt) ? 2 : 0 }),
    ...one("MR-04", { match: ({prompt}) => /规模|增长/u.test(prompt) ? 2 : 0 }),
    ...one("MR-02", { args: ctx => ({ brand: "甲牌", channel: ctx.channel, weeks: 4,
      view: "opportunity", opportunity_review: true, ...changes }) }),
  ]);
  for (const part of [opportunityFilter, opportunityPotential]) {
    const prompt = subject + part;
    const task = await route(prompt, modules());
    assert.equal(task.prompt, prompt);
    assert.deepEqual(task.study.sequence, ["MR-02"]);
    assert.equal(task.args.channel, "专业电商");
    for (const extra of ["市场规模是多少？", "品牌排名呢？", "各市场份额如何？"])
      await assert.rejects(route(prompt + extra, modules()), /先了解/);
    for (const change of [{ brand: " " }, { view: "size" }, { opportunity_review: false }, { channel: undefined }])
      await assert.rejects(route(prompt, modules(change)), Clarify);
    await assert.rejects(route(prompt, new Map([...modules(), ...market])), /先了解/);
  }
});

if (existsSync(new URL("./studies/MR-02.mjs", import.meta.url))) {
  test("installed opportunity study retains the market label, channel and growth scope", async () => {
    const direct = text => plan(text, () => assert.fail("unexpected classifier"));
    for (const part of [opportunityFilter, opportunityPotential, "增长机会在哪些市场？"]) {
      const prompt = "近四周容声冰箱只看专业电商，" + part;
      const task = await direct(prompt);
      assert.deepEqual(task.args, { category_code: "REFRIGERATOR", brand: "容声", weeks: 4,
        channel: "专业电商", view: "opportunity", opportunity_review: true });
      for (const extra of ["城南店", "高价带", "和平台电商", "华南地区"])
        await assert.rejects(direct(prompt.replace("专业电商", "专业电商" + extra)), Clarify);
    }
    for (const prefix of ["", "只看平台电商，", "只看专业电商，"]) {
      const task = await direct(prefix + "容声冰箱在市场「专业电商多门」的增长空间如何？");
      assert.equal(task.args.market, "专业电商多门");
      assert.equal(task.args.channel, prefix ? prefix.slice(2, 6) : undefined);
    }
    for (const part of [opportunityPotential, opportunityFilter, "增长机会在哪些市场？"]) {
      for (const extra of ["市场容量有多大？", "市场规模是多少？", "市场销售额有多少？",
        "市场有多大？", "市场份额多少？", "份额多少？", "市场规模？", "销额呢？"]) {
        for (const prompt of ["近四周容声冰箱只看专业电商，" + part + extra, extra + "容声冰箱" + part])
          await assert.rejects(direct(prompt), /先了解/, prompt);
      }
    }
    for (const single of ["增长空间有多大？", "在哪些市场有多少增长空间？", "增长潜力有多少？"])
      assert.equal((await direct("容声冰箱" + single)).question, "MR-02");
    const screened = await direct("容声冰箱增长机会在哪些市场？市场规模10000元以上");
    assert.deepEqual(screened.args.rules, {min_market_revenue: "10000"});
    for (const [filter, rules] of [
      ["市场规模10000元以上", {min_market_revenue: "10000"}],
      ["市场规模至少888万元，增速超过10%", {min_market_revenue: "8880000", fast_growth_pct: "10"}],
    ]) {
      const prompt = "容声冰箱哪些市场还有增长潜力，" + filter + "？";
      assert.deepEqual((await direct(prompt)).args.rules, rules);
      await assert.rejects(direct(prompt + "市场规模是多少？"), /先了解/);
    }
    await assert.rejects(direct("容声冰箱" + opportunityFilter + "品牌排名呢？"), Clarify);
  });
}

test("only reviewed brand/category pairs can resolve overlapping strong matches", async () => {
  const prompt = "甲牌冰箱市场份额多少";
  const reject = { args: () => { throw new Clarify("范围不符"); } };
  const brand = one("MR-01", { args: () => ({ brand: "甲牌", brand_landscape: true, view: "size" }) });
  const task = await route(prompt, new Map([...one("MR-04", reject), ...brand]));
  assert.deepEqual(task.study.sequence, ["MR-01"]);
  for (const text of ["冰箱市场里不看三门冰箱的份额", "冰箱未归属的销量份额"]) {
    await assert.rejects(route(text, new Map([...one("MR-04", reject), ...brand])), /先了解/);
  }
  await assert.rejects(route(prompt, new Map([...brand, ...one("PR-03", reject)])), /先了解/);
  await assert.rejects(route(prompt, new Map([...brand, ...one("MR-04")])), /先了解/);
});

if (existsSync(new URL("./studies/MR-01.mjs", import.meta.url)) &&
    existsSync(new URL("./studies/MR-04.mjs", import.meta.url))) {
  test("share questions retain the named brand and channel or the category breakdown", async () => {
    const direct = text => plan(text, () => assert.fail("unexpected classifier"));
    for (const channel of [undefined, "专业电商", "平台电商"]) {
      const task = await direct(channel ? "容声冰箱在" + channel + "的销量份额多少？" : "容声冰箱市场份额多少？");
      assert.equal(task.question, "MR-01");
      assert.equal(task.args.brand, "容声");
      assert.equal(task.args.channel, channel);
    }
    for (const [prompt, dimension] of [["冰箱各品牌份额如何？", "brand"], ["多门冰箱占比多少？", "market"]]) {
      const task = await direct(prompt);
      assert.equal(task.question, "MR-04");
      assert.equal(task.args.dimension, dimension);
    }
    for (const text of ["容声冰箱在专业电商旗舰店的销量份额多少？", "容声和海尔冰箱市场份额多少？"]) {
      await assert.rejects(direct(text), Clarify, text);
    }
  });
}

test("only a clarification raised by the selected study is attributed to it", async () => {
  const module = one("MR-05", { args: () => { throw new Clarify("请提供品类和完整型号。"); } });
  await assert.rejects(route("甲牌505的市场位置", module), e =>
    e instanceof Clarify && e.question === "MR-05" && missingInput[e.question].test(e.message));
  await assert.rejects(route("冰箱和洗衣机", module), e => e instanceof Clarify && !e.question);
});

test("a weak match cannot steal an existing SKU task or authorize an unscoped call", async () => {
  const weak = one("PR-06", {match: () => 1});
  assert.equal((await route("XX-600M 的功能", weak)).question, "PR-05");
  assert.equal(hasStudyIntent("你好", weak), false);
  assert.equal(hasStudyIntent("电视市场分析", weak), true);
  assert.equal(hasStudyIntent("市场地图", market), true);
  assert.equal(hasStudyIntent(undefined, market), false);
  assert.equal((await route("彩电和电视的市场地图")).args.category_code, "TV");
  await assert.rejects(route("冰箱和洗衣机市场"), Clarify);
  await assert.rejects(route("整体市场"), Clarify);
  await assert.rejects(route("冰箱专业电商"), Clarify);
  await assert.rejects(route("冰箱销售", new Map([...market, ...one("MR-04")])), /先了解/);
  await assert.rejects(route("空调市场", one("MR-03", { args: () => ({category_code: "TV"}) })), /parameters/);
  await assert.rejects(route("冰箱市场", one("MR-03", { args: () => ({tool: "other"}) })), /parameters/);
  await assert.rejects(route("冰箱市场", one("MR-03", { match: () => 3 })), /match/);
  await assert.rejects(route("冰箱市场 XY-529D"), Clarify);
  await assert.rejects(route("XY-529D 冰箱", one("CI-05", {args: () => ({sku:"XY-529C", lookup:"model"})})), Clarify);
  const sku = one("CI-05", {args: ({ models }) => ({sku: models[0], lookup:"model"})});
  for (const sample of ["美的518", "甲牌 611升", "样牌505L", "XX-520K(Z)"])
    assert.equal((await route("顾客为什么买" + sample + "？", sku)).args.sku, sample);
});

function receipt() {
  const findings = ["基础市场去重。", "战场允许交集。"].map((detail, i) =>
    ({detail, label: "范围" + i, confidence: "observed", evidence_refs: ["E" + i]}));
  return { schema_version: "1.2", generation: "rules", version: "version-1", analysis_id: "market",
    market_map: {question_id: "MR-03", version: "version-1", scope: {category_code: "REFRIGERATOR", snapshot: "s"}},
    provenance: {snapshot_id: "s", evidence: findings.map((row, i) => ({
      evidence_id: "E" + i, excerpt: row.detail, field_path: "/report/findings/" + i, source: "fixture"}))},
    report: {title: "范围", context: "授权图谱", focus: "核实范围。", findings},
    summary: "不同战场不宜加总。", gaps: ["仅限授权产品。"],
    follow_ups: ["交集", "边界", "去重"].map(question => ({question, answer: "见原图", evidence_refs: ["E0"]})) };
}

test("market price labels never become SKUs and cannot suppress a separately named model", async () => {
  const markets = one("MR-03", { match: ({models}) => models.length ? 0 : 2,
    args: ({channel}) => ({channel}) });
  for (const label of ["3200至低于5000", "低于2800", "5000及以上"]) {
    for (const unit of ["", "元"]) {
      for (const text of ["多门冰箱专业电商" + label + unit + "战场名单",
        "冰箱市场「多门冰箱」专业电商" + label + unit + "的机型", "冰箱平台电商价带" + label + unit + "的成员"]) {
        assert.equal(hasStudyIntent(text, markets), true, text);
        assert.deepEqual((await route(text, markets)).models, [], text);
        assert.equal(hasStudyIntent("甲牌505，" + text, markets), false);
        assert.equal(hasStudyIntent(text + "和 AB-301X", markets), false);
        await assert.rejects(route("甲牌505冰箱（E），" + text, markets), /完整型号/);
      }
    }
  }
});

test("a capacity with an unresolved suffix never reads or renders the base product", async () => {
  const sku = one("CI-05", { args: ({ models, channel }) => ({sku: models[0], lookup: "model", channel}) });
  for (const variant of ["甲牌505（E）", "乙牌 619 (E)", "甲牌505-E", "丙牌600 E版",
    "甲牌505L－Ｅ", "甲牌505 (E", "甲牌505E版", "甲牌505升级版", "甲牌505（旗舰版）",
    "甲牌505—旗舰版", "乙牌619尊享版", "乙牌619【E】", "甲牌505·E版", "丙牌600（升级款）",
    "甲牌505与乙牌619【E】", "甲牌505·纪念版", "乙牌619 [V2]", "乙牌619 2026款",
    "甲牌505的升级版", "甲牌505的E版", "乙牌619冰箱（E）", "甲牌505冰箱-E", "甲牌505 的 冰箱 升级版",
    "甲牌505+Pro", "乙牌619+E", "甲牌505 ＋增强版", "甲牌505（升级）", "丙牌600【旗舰】",
    "甲牌505+定制", "乙牌619（尊享）", "甲牌505（纪念款）"]) {
    for (const modules of [sku, new Map()]) {
      await assert.rejects(dispatch(variant + "的卖点是什么？", signal, {
        modules, classify: () => assert.fail("suffix dropped before classification"),
        read: () => assert.fail("unexpected read"), pick: () => assert.fail("unexpected card"),
      }), error => error instanceof Clarify && /完整型号/.test(error.message), variant);
    }
  }
  for (const [phrase, expected] of [["甲牌505（专业电商）", "甲牌505"], ["甲牌505L", "甲牌505L"],
    ["甲牌505 冰箱", "甲牌505"], ["XY-505C（Ｅ）", "XY-505C(E)"]]) {
    assert.equal((await route("顾客为什么买" + phrase, sku)).args.sku, expected);
  }
  for (const prompt of ["冰箱市场3000-5000元", "冰箱市场3000-5000 元", "冰箱市场26W47", "冰箱市场2026W47"]) {
    assert.deepEqual((await route(prompt)).models, []);
  }
});

test("an extra variant after a complete model cannot silently become the base lookup", async () => {
  const direct = one("CI-05", {args: ctx => ({sku: ctx.models[0], lookup: "model"})});
  for (const [term, code] of [["甲牌 XX-372A", "XX-372A"], ["甲牌 XX-372A（S）", "XX-372A(S)"],
    ["甲牌372", "甲牌372"]]) {
    for (const suffix of ["+Pro", "／E", "（升级版）", "+版", "＋", "冰箱（旗舰）", "的增强版", "【E】"]) {
      const prompt = "顾客为什么会把" + term + suffix + "列入备选？";
      for (const modules of [direct, new Map()]) {
        await assert.rejects(dispatch(prompt, signal, {modules, classify: () => assert.fail("classified"),
          read: () => assert.fail("read"), pick: () => assert.fail("rendered")}),
        e => e instanceof Clarify && /完整型号/.test(e.message), prompt);
      }
    }
    for (const suffix of ["", "+5%", "-5%", "－4.5％", "（+5%）", "（90度开门）", "（26W47）", "的版本"]) {
      assert.equal((await route(term + suffix + "为什么列入备选？", direct)).args.sku, code, term + suffix);
    }
  }
  assert.equal((await route("XX-372A-S2 的购买理由", direct)).args.sku, "XX-372A-S2");
  const pair = one("PI-02", {args: ctx => ({own: ctx.models[0], competitor: ctx.models[1], lookup: "model"})});
  for (const connector of [" VS ", " / ", " 和 "]) {
    const t = await route("XX-372A（S）" + connector + "YY-421D 下次怎么迭代？", pair);
    assert.deepEqual(t.models, ["XX-372A(S)", "YY-421D"]);
  }
});

test("purchase and rejection verbs remain in the question, outside the selected brand", async () => {
  const modules = one("CI-05", { args: ({models}) => ({sku: models[0], lookup: "model"}) });
  for (const verb of ["放弃", "放弃了", "买了", "选择了", "选了"]) {
    const prompt = "用户" + verb + "甲牌 613的原因是什么？";
    const planned = await route(prompt, modules);
    assert.equal(planned.args.sku, "甲牌 613");
    assert.equal(planned.prompt, prompt);
  }
});

test("sibling roles preserve the exact aliases of all three pricing participants", async () => {
  const pricing = one("PS-01", { args: ({ models, channel }) =>
    ({ own: models[0], sibling: models[1], competitor: models[2], channel, lookup: "model" }) });
  for (const role of ["同门", "同品牌款", "兄弟款"]) {
    for (const prefix of ["", "比较", "与", "看", "对比"]) {
      const prompt = "冰箱甲牌505专业电商降5%保销额，" + prefix + role + "乙牌 ６００、竞品丙牌412";
      const task = await route(prompt, pricing);
      assert.deepEqual(task.models, ["甲牌505", "乙牌 ６００", "丙牌412"], prompt);
      assert.equal(task.prompt, prompt);
      await assert.rejects(route(prompt.replace("６００", "６００+Pro"), pricing), Clarify);
    }
    const task = await route("甲牌505和甲" + role + "乙600、竞品丙牌412", pricing);
    assert.equal(task.args.sibling, "甲" + role + "乙600");
  }
});

test("comparison verbs stay outside both literal model spans", async () => {
  const pair = one("PI-02", { args: ({ models, channel }) =>
    ({ competitor: models[0], own: models[1], lookup: "model", channel }) });
  for (const clause of ["参考乙牌 ４１２", "对标乙牌 ４１２", "拿乙牌 ４１２做对照", "以乙牌 ４１２为对标",
    "参考款乙牌 ４１２", "对标款乙牌 ４１２", "跟乙牌 ４１２比"]) {
    const prompt = "专业电商，" + clause + "，升级甲牌613，下一代怎么改？";
    const task = await route(prompt, pair);
    assert.deepEqual(task.models, ["乙牌 ４１２", "甲牌613"], clause);
    assert.equal(task.prompt, prompt);
    assert.equal(task.args.channel, "专业电商");
    await assert.rejects(route(prompt.replace("４１２", "４１２+Pro"), pair), Clarify);
  }
  for (const name of ["以甲牌", "拿乙牌", "甲以甲", "乙拿乙"]) {
    assert.deepEqual((await route(name + "412与甲牌613如何迭代？", pair)).models, [name + "412", "甲牌613"]);
  }
  for (const [reference, target] of [["对手乙牌412", "现款甲牌613"], ["参照乙牌412", "我方甲牌613"],
    ["乙牌412为对标", "本品甲牌613"], ["拿乙牌412当标杆", "改进甲牌613"], ["乙牌412作为参考", "改造甲牌613"]]) {
    const prompt = reference + "，" + target + "，怎么迭代？";
    assert.deepEqual((await route(prompt, pair)).models, ["乙牌412", "甲牌613"], prompt);
  }
});

test("comparison, week, dimension and price qualifiers survive model routing", async () => {
  const pair = one("PI-02", {args: ctx => ({own: ctx.models[0], competitor: ctx.models[1],
    lookup: "model", channel: ctx.channel})});
  for (const connector of ["VS", "vs.", "与"]) {
    const prompt = "甲牌505 " + connector + " 乙牌619，专业电商下次迭代最应补什么？";
    assert.deepEqual((await route(prompt, pair)).models, ["甲牌505", "乙牌619"]);
  }
  const single = one("PS-01", {args: ctx => ({own: ctx.models[0], lookup: "model", channel: ctx.channel})});
  for (const clause of ["（26W47）", "（90°开门）", " -5%", "（5%降幅）", " - 5.2 %", "（专业电商）", "的版本",
    "冰箱", "（90度开门）", "冰箱（90度开门）", "+5%", "（+10%）", "＋ 6.5 ％"]) {
    const prompt = "甲牌505" + clause + "，专业电商要多卖多少台？";
    const task = await route(prompt, single);
    assert.deepEqual(task.models, ["甲牌505"]);
    assert.equal(task.prompt, prompt);
  }
});

test("a real dispatcher, renderer and card share a verified study, with no generated facts", async () => {
  const run = reply => dispatch("冰箱市场有哪些？", signal, {
    modules: market, read: (tool, args) => {
      assert.equal(tool, "get_market_map");
      assert.deepEqual(args, {category_code:"REFRIGERATOR"});
      return receipt();
    }, pick: (skill, payload) => {
      assert.equal(skill, "catforge-market-map");
      assert.equal(payload.study, "MR-03");
      assert.deepEqual(payload.questions, ["交集", "边界", "去重"]);
      assert.equal(payload.options.length, 1);
      assert.ok(!JSON.stringify(payload).includes("fixture"));
      return reply;
    }});
  const brief = await run("PICK 1 2 3");
  assert.deepEqual(brief.binding.models, []);
  assert.equal(brief.action, "建议先看遗漏成员。");
  assert.equal(brief.followUps[0].question, "去重");
  assert.ok(brief.report.includes("战场允许交集。") && brief.report.includes("仅限授权产品。"));
  assert.ok(JSON.stringify(managerCard(brief)).includes(studyCatalog["MR-03"].title));
  const invalid = await run("PICK 1 2 3\n销量大增");
  assert.equal(invalid.actionSource, "default");
  assert.ok(!invalid.text.includes("销量大增"));
});

test("ambiguous profile preserves requested brand, original study, task, suffix and graph version", async () => {
  const modules = one("CI-05", {args: ctx => ({sku: ctx.models[0], lookup: "model", profile_type: "purchase_decision"})});
  const options = ["XX-612D", "XX-612E"].map(model => ({model, sku: model, brand: "样牌", category_code: "REFRIGERATOR", version:"v1"}));
  const preview = (changes = {}) => dispatch("顾客为什么选择样牌612", signal, {modules,
    read: () => ({status:"choose_model", field:"sku", options, ...changes})});
  const initial = await preview();
  assert.equal(initial.requested, "样牌612");
  const resume = continueWith(initial, initial.models[1]);
  const next = await plan("顾客为什么选择样牌 XX-612E", undefined, resume, modules);
  assert.equal(next.id, initial.binding.id);
  assert.equal(next.args.sku, "XX-612E");
  assert.equal(next.args.version, "v1");
  assert.equal(next.question, "CI-05");
  for (const error of [{brand:"乙牌"}, {version:"v2"}, {model:"XX-6120D"}, {category_code:"TV"}])
    await assert.rejects(preview({options: [options[0], {...options[1], ...error}]}), /inconsistent/);
  await assert.rejects(preview({field:"own"}), /inconsistent/);
  await assert.rejects(preview({question_id:"CS-01"}), /inconsistent/);
});

test("selection changes the subject but cannot reinterpret a channel, permission or other nested condition", async () => {
  const prompt = "样牌512门店、短视频可用，怎么组织宣传？";
  const media = { availability: "available", resources: ["展机", "许可"] };
  const study = (brief) => one("CS-02", { args: ({ models }) => ({
    sku: models[0], lookup: "model", profile_type: "campaign_plan", campaign_brief: brief,
  }) });
  const options = ["A", "B"].map(suffix => ({ category_code: "REFRIGERATOR", brand: "样牌",
    model: "XY-512" + suffix, sku: "sku" + suffix, version: "v1" }));
  const initial = await dispatch(prompt, signal, { modules: study({ goal: null, channels: [media] }),
    read: () => ({ status: "choose_model", field: "sku", options }) });
  const selected = initial.models[1], text = prompt.replace("样牌512", selected);
  const resume = JSON.parse(JSON.stringify(continueWith(initial, selected)));
  assert.doesNotMatch(JSON.stringify(resume), /展机|许可|campaign_brief|available/);
  const same = study({ channels: [{ resources: media.resources, availability: "available" }], goal: null });
  const request = await plan(text, undefined, resume, same);
  assert.equal(request.args.sku, "XY-512B");
  assert.equal(request.args.version, "v1");
  assert.equal(request.args.campaign_brief.channels[0].availability, "available");
  let reads = 0;
  for (const altered of [
    { channels: [media] }, { goal: "recall", channels: [media] }, { goal: null, channels: [] },
    { goal: null, channels: [{ ...media, availability: "unknown" }] },
    { goal: null, channels: [{ ...media, resources: ["许可", "展机"] }] },
    { goal: null, channels: [{ ...media, resources: ["展机"] }] },
  ]) {
    await assert.rejects(dispatch(text, signal, { modules: study(altered), read: () => { reads++; } }, resume),
      error => error instanceof Clarify && /选款.*条件/.test(error.message));
  }
  assert.equal(reads, 0);
  for (const change of [{ version: "v2" }, { studyScopes: undefined }, { studyScopes: [] },
    { studyScopes: [null] }, { studyScopes: ["wrong"] }, { studyScopes: [resume.studyScopes?.[0], "extra"] }]) {
    await assert.rejects(plan(text, undefined, { ...resume, ...change }, same), Clarify);
  }
});

for (const phrase of ["甲牌512 对照 乙牌526 怎么迭代？", "拿乙牌526做对照，升级甲牌512，怎么迭代？"]) {
  test("two selections keep SKU keys and roles through the last receipt — " + phrase, () => checkBothSelections(phrase));
}

async function checkBothSelections(phrase) {
  const targetFirst = phrase.startsWith("甲牌");
  const modules = one("PI-02", {
    args: ({ models }) => ({ lookup: "model", own: models[targetFirst ? 0 : 1], competitor: models[targetFirst ? 1 : 0] }),
    present: data => ({ subjects: ["XA-512B", "YB-526A"], primary: data.report.findings }),
  });
  const version = "version-1";
  const options = (brand, prefix) => ["A", "B"].map(suffix => ({
    category_code: "REFRIGERATOR", version, brand, model: prefix + suffix, sku: brand + suffix,
  }));
  const own = options("甲牌", "XA-512"), other = options("乙牌", "YB-526");
  const first = await dispatch(phrase, signal, { modules,
    read: () => ({ status: "choose_model", field: "own", options: own }) });
  const afterOwn = phrase.replace("甲牌512", "甲牌 XA-512B");
  const second = await dispatch(afterOwn, signal, { modules,
    read: () => ({ status: "choose_model", field: "competitor", options: other }) },
  continueWith(first, first.models[1]));
  const resume = continueWith(second, second.models[0]);
  const prompt = afterOwn.replace("乙牌526", "乙牌 YB-526A");
  const run = (left, right) => dispatch(prompt, signal, { modules, read: (_, args) => {
    assert.deepEqual(args, { lookup: "model", own: "XA-512B", competitor: "YB-526A", version });
    const data = receipt();
    const { scope } = data.market_map;
    delete data.market_map;
    data.iteration_plan = { question_id: "PI-02", version, scope,
      comparison: { question_id: "CR-06", version, scope,
        own: { definition: { product: left } }, competitor: { definition: { product: right } } } };
    return data;
  }, pick: (_, payload) => {
    assert.doesNotMatch(JSON.stringify(payload), /甲牌B|乙牌A/);
    return "PICK 0 1 1";
  } }, resume);
  assert.equal((await run(own[1], other[0])).binding.id, first.binding.id);
  await assert.rejects(run({ ...own[1], sku: own[0].sku }, other[0]), /inconsistent/);
  await assert.rejects(run(own[1], { ...other[0], sku: other[1].sku }), /inconsistent/);
  await assert.rejects(plan(prompt, undefined, { ...resume, studyPicks: [] }, modules), Clarify);
  const swapped = structuredClone(resume);
  swapped.studyPicks[0].field = "sibling";
  await assert.rejects(plan(prompt, undefined, swapped, modules), Clarify);
}

test("only approved question and Skill pairs can load a supplement", () => {
  const reads = [];
  const load = url => { reads.push(url.pathname); return reads.length === 1 ? "name: catforge-market-map\n" : "本题内容"; };
  const prompt = skillInstructions("catforge-market-map", "MR-03", load);
  assert.ok(prompt.includes("本题内容") && prompt.includes("PICK"));
  assert.ok(reads[1].endsWith("/catforge-market-map/studies/MR-03.md"));
  assert.throws(() => skillInstructions("catforge-product-definition", "MR-03", load));
  assert.throws(() => skillInstructions("catforge-market-map", "../MR-03", load));
  assert.equal(reads.length, 2);
});
