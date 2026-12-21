import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import adapter from "./studies/CR-02.mjs";

const route = p => plan(p, () => assert.fail(p));
const base = { category_code: "REFRIGERATOR", brand: "美菱", weeks: 4, view: "competitor_strategy" };

test("CR-02 preserves the named brand, equal window length and specific channel", async () => {
  for (const p of ["美菱冰箱近期的产品和价格策略变了吗？", "冰箱美菱最近的经营重点转移了吗",
    "美菱冰箱最近均价变了吗", "美菱冰箱是不是一直在推高价款？", "美菱冰箱最近在涨价还是降价",
    "近期美菱冰箱的产品策略有变化吗", "美菱冰箱最近卖点换了没有",
    "美菱冰箱最近的产品策略变化如何？", "美菱冰箱近期上新情况如何", "美菱冰箱近期价格策略怎么变了"]) {
    const t = await route(p);
    assert.equal(t.question, "CR-02", p);
    assert.equal(t.tool, "get_market_size");
    assert.deepEqual(t.args, base);
  }
  for (const channel of ["专业电商", "平台电商"]) {
    for (const [subject, market] of [["美菱多门冰箱", "多门冰箱"], ["美菱冰箱市场为「上新方向」", "上新方向"]]) {
      const task = await route(channel + "，" + subject + "近期的产品和价格策略变了吗，截至26W50每期两周");
      assert.deepEqual(task.args, { ...base, market, channel, week: "26W50", weeks: 2 });
    }
  }
  const p = "美菱冰箱市场为「多门冰箱」最近两周有调价吗";
  assert.deepEqual(adapter.args({ prompt: p, models: [], category: base.category_code }),
    { ...base, weeks: 2, market: "多门冰箱" });
  assert.deepEqual((await route("海尔洗衣机近期的产品和价格策略变了吗？")).args,
    { ...base, category_code: "WASHER", brand: "海尔" });
  assert.deepEqual((await route("最近四周内专业电商西门子多门冰箱的经营重点转移了吗？")).args,
    { ...base, brand: "西门子", channel: "专业电商", market: "多门冰箱" });
  assert.deepEqual((await route("上菱冰箱近期产品策略有变化吗")).args, { ...base, brand: "上菱" });
});

test("CR-02 keeps a registered market literal separate from the requested trade channel", async () => {
  for (const inside of ["平台电商", "专业电商"]) {
    const market = inside + "专属冰箱";
    for (const channel of ["", "平台电商", "专业电商"]) {
      const prompt = "美菱冰箱" + channel + "市场「" + market + "」截至26W49每期两周有调价吗？";
      const task = await route(prompt);
      assert.equal(task.question, "CR-02");
      assert.equal(task.prompt, prompt);
      assert.deepEqual(task.conditions.channels, channel ? [channel] : []);
      assert.deepEqual(task.args, { ...base, week: "26W49", weeks: 2, market, ...(channel && { channel }) });
    }
  }
  const unexpected = () => assert.fail("ask for a single market and channel before calling a tool");
  for (const scope of ["专业电商市场「专业电商」", "平台电商基础市场为“ 平台电商 ”", "市场「专业电商」",
    "市场「平台电商、专业电商」", "市场「专业 电商」", "市场「专业电商和平台电商」",
    "专业电商和平台电商市场「平台电商专属冰箱」", "平台电商市场「专业电商专属冰箱」市场「新冰箱」",
    "平台电商市场「专业电商专属冰箱」只看京东", "市场「平台电商专属冰箱」不含专业电商"]) {
    const prompt = "美菱冰箱" + scope + "近期的产品和价格策略变了吗？";
    await assert.rejects(dispatch(prompt, new AbortController().signal,
      { read: unexpected, classify: unexpected, pick: unexpected }), Clarify, prompt);
  }
});

test("CR-02 distinguishes conflicting end weeks from a duration or a request for recent changes", async () => {
  const ask = scope => "美菱冰箱平台电商" + scope + "近期的产品和价格策略变了吗？";
  const unexpected = () => assert.fail("resolve the end week before reading or picking");
  for (const scope of ["最新业务周和26W49", "截至26W49，看最新业务周", "最新与 2026w49",
    "26W49及最新", "最新业务周与截至26W49", "26W49、最新业务周", "最新的业务周和26W49相比",
    "最新跟26W49相比", "26W49还是最新", "最新还是截至26W49", "最新，和26W49相比", "26W49跟最新相比"]) {
    await assert.rejects(dispatch(ask(scope), new AbortController().signal,
      {read: unexpected, classify: unexpected, pick: unexpected}),
    error => error instanceof Clarify && /最新业务周/.test(error.message), scope);
  }
  const scoped = { ...base, channel: "平台电商" };
  for (const action of ["降价", "改款", "提价", "上新", "战略变化", "主推方向", "换代", "换卖点"]) {
    const prompt = "美菱冰箱截至26W49的最新" + action + "情况如何？";
    assert.deepEqual((await route(prompt)).args, { ...base, week: "26W49" }, prompt);
  }
  for (const [scope, args] of [["最新业务周", {}], ["截至26W49，最近两周", {week: "26W49", weeks: 2}],
    ["截至26W49的最新变化", {week: "26W49"}],
    ["最新的产品变化，截至26W49", {week: "26W49"}],
    ["市场「最新业务周专属冰箱」截至26W49", {market: "最新业务周专属冰箱", week: "26W49"}]]) {
    assert.deepEqual((await route(ask(scope))).args, { ...scoped, ...args }, scope);
  }
});

test("CR-02 rejects lists of channels and competing end weeks in either order", async () => {
  const unexpected = () => assert.fail("clarify the scope before routing to a tool");
  for (const join of ["和", "跟", "与", "及", "还是", "或者", "、", "以及", "，"]) {
    for (const scope of ["市场「专业电商" + join + "平台电商」", "市场「平台电商" + join + "专业电商」",
      "最新的" + join + "26W49的相比", "26W49的" + join + "最新的相比"]) {
      const prompt = "美菱冰箱的产品和价格策略，" + scope + "变了吗？";
      await assert.rejects(dispatch(prompt, new AbortController().signal,
        { read: unexpected, classify: unexpected, pick: unexpected }), Clarify, prompt);
    }
  }
});

test("CR-02 treats a product subset as a filter and a launch question as an action", async () => {
  for (const p of ["美菱冰箱近期有没有上新", "美菱冰箱最近有没有新品？", "美菱冰箱最近是否有新款上市？",
    "美菱冰箱最近一直在推高价款吗"]) assert.deepEqual((await route(p)).args, base);
  for (const p of ["美菱冰箱的新品最近两周有调价吗？", "美菱冰箱主力款最近两周有调价吗？",
    "美菱冰箱最近两周的主销款有调价吗？", "美菱冰箱最近两周有调价吗？重点看主销款。",
    "美菱冰箱新款近期卖点有调整吗？", "美菱冰箱主销款的产品和价格策略变了吗？",
    "美菱冰箱近期的产品和价格策略变了吗，重点看新品", "美菱冰箱主 力 款最近两周有调价吗",
    "美菱冰箱最近有没有新品调价", "美菱冰箱近期上新了吗，看看主力款"]) {
    let calls = 0;
    assert.throws(() => adapter.args({ prompt: p, category: base.category_code, models: [] }), Clarify, p);
    await assert.rejects(dispatch(p, new AbortController().signal, {
      read: () => { calls++; }, classify: () => { calls++; }, pick: () => { calls++; },
    }), Clarify, p);
    assert.equal(calls, 0, p);
  }
});

test("CR-02 never infers a brand, expands a filter, or reads a rejected scope", async () => {
  let reads = 0;
  const invalid = ["这家最近一直在推高价款吗", "冰箱这家最近一直在推高价款吗",
    "冰箱对手持续在哪些方向上新、改款、调价、调整卖点？哪些变化反映其经营重点转移？",
    ...["内蒙", "自营", "厂商", "剔除", "除去", "旗下", "国补", "嵌入式", "店铺", "直营", "新品", "旗舰",
      "中端", "大促", "上期", "上一期", "几台", "低价位", "大盘", "整体", "请比较", "高价", "已售", "包含"]
      .map(s => s + "美菱冰箱近期的产品和价格策略变了吗"),
    ...["最近十四周美菱", "截至26W55美菱", "仅看美菱", "美菱和容声", "美菱、容声", "华南美菱",
      "美菱高端", "美菱旗舰款", "美菱全系", "美菱线上", "平台电商专业电商美菱", "双十一美菱", "美菱三款",
      "美菱部分", "去年美菱", "本周美菱", "某品牌", "这家", "该品牌", "品牌", "我们", "美菱仅限",
      "美菱2500元以上"].map(s => s + "冰箱近期的产品和价格策略变了吗"),
    "美菱冰箱近期的产品和价格策略变了吗，只查专业电商和平台电商", "美菱冰箱近期的价格策略变了吗，合计渠道",
    "美菱冰箱近期产品策略有变化吗，排除多门冰箱", "美菱冰箱近期的产品策略变了吗，仅看旗舰款"];
  for (const p of invalid) await assert.rejects(dispatch(p, new AbortController().signal,
    { read: () => { reads++; }, classify: () => null, pick: () => assert.fail() }), Clarify, p);
  assert.equal(reads, 0);
  assert.throws(() => adapter.verify({ question_id: "CR-01" }, { args: base }));
});

test("CR-02 does not read history for a proposed action even when it is the sole candidate", async () => {
  for (const request of ["最近如何降价", "价格策略如何调整", "近期怎么涨价", "最近的产品策略怎么调整",
    "最近怎么推高价款", "近期有没有上新，怎么调整价格策略", "产品策略变化如何调整", "最近如何改款"]) {
    const prompt = "专业电商容声冰箱" + request;
    assert.throws(() => adapter.args({ prompt, category: base.category_code, models: [],
      channel: "专业电商", channels: ["专业电商"] }), Clarify);
    let reads = 0;
    await assert.rejects(dispatch(prompt, new AbortController().signal, {
      read: () => { reads++; }, classify: () => assert.fail(prompt), pick: () => assert.fail(prompt),
    }), Clarify, prompt);
    assert.equal(reads, 0);
  }
});

test("CR-02 leaves static layouts, single-product movements, pricing trials and market rank alone", async () => {
  for (const [p, q] of [["美菱冰箱在哪些价带和战场重点布局？", "CR-01"], ["美菱冰箱主打哪些价值", "PR-01"],
    ["美菱冰箱在平台电商的市场地位怎么变了", "MR-01"]]) assert.equal((await route(p)).question, q);
  for (const prompt of ["这款冰箱调价有什么冲击", "我们冰箱现在应该如何提价", "美菱冰箱价格体系怎么定",
    "冰箱市场为「产品策略变了吗」有哪些战场", "最近我品调价效果如何", "美菱冰箱的市场份额变了吗",
    "这个单品一直在降价吗", "专业电商，海尔冰箱最近有没有核心卖点调整建议"]) {
    assert.equal(adapter.match({ prompt, models: [] }), 0, prompt);
  }
  assert.equal(adapter.match({ prompt: "美菱冰箱近期的产品和价格策略变了吗？", models: ["BCD-123"] }), 0);
});
