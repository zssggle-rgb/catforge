import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import { hasStudyIntent } from "./study.mjs";
const { default: study } = await import("./studies/BA-06.mjs");

const route = prompt => plan(prompt, () => assert.fail("unexpected classifier"));
const query = { own: "容声505", lookup: "model", view: "diagnosis" };
const original = "容声505销量下降，应该先查市场还是先查自己？";

test("BA-06 routes the original and informal diagnostic questions without extra tool inputs", async () => {
  for (const prompt of [original, "容声505为什么掉量？", "容声505最近少卖这么多，是市场问题吗？",
    "容声505这款掉量，大盘也这样吗？", "容声505跟同门同步吗？", "容声505经营诊断，保销额先查哪里？",
    "容声505保额先查哪？", "容声505本款表现与大盘、同门产品、主要竞品是否同步？市场、消费者和竞争变化中，哪些最能解释差异？"]) {
    assert.ok(hasStudyIntent(prompt), prompt);
    const task = await route(prompt);
    assert.equal(task.question, "BA-06", prompt);
    assert.equal(task.tool, "analyze_key_product_performance");
    assert.deepEqual(task.args, query);
  }
  const one = await route("冰箱 BCD-505A 专业电商近四周对比前四周销额下滑，为什么？");
  assert.deepEqual(one.args, { ...query, own: "BCD-505A", category_code: "REFRIGERATOR", channel: "专业电商" });
  assert.deepEqual((await route("冰箱美的 BCD-505A 专业电商为什么掉量？")).args, one.args);
  const pair = await route("BCD-505A 掉量，同门是 BCD-506B，同步吗？");
  assert.deepEqual(pair.args, { ...query, own: "BCD-505A", sibling: "BCD-506B" });
});

test("BA-06 refuses missing conditions, swapped roles and abbreviated variants before reading", async () => {
  for (const prompt of ["这款掉量，大盘也这样吗？", "容声505近两周为什么掉量？", "容声505京东为什么掉量？",
    "容声505上周为什么掉量？", "容声505 26W50 为什么掉量？", "容声505渠道合计为什么掉量？",
    "容声505专业电商和平台电商销量下降先查市场还是自己？", "容声505旗舰版为什么掉量？",
    "同门 BCD-506B 与 BCD-505A 同步吗？", "BCD-505A 与 BCD-506B 经营诊断",
    "BCD-505A 跟竞品 BCD-506B 经营诊断",
    "容声505只看多门冰箱为什么掉量？", "容声505只统计5000元以上为什么掉量？"]) {
    await assert.rejects(route(prompt), Clarify, prompt);
  }
});

test("a channel cannot stand for a named shop, price tier, or amount range", async () => {
  const signal = new AbortController().signal;
  let calls = 0;
  for (const prefix of ["容声505只看专业电商", "容声505在专业电商", "BCD-505A 只看平台电商", "容声505专业电商"]) {
    for (const filter of ["城南店", "的城南分店", "城南站", "中价位", "低价段", "3000至4000这一档",
      "３０００到４０００", "三千至四千元", "的高端款", "四千以上", "低于 3999 元"]) {
      const prompt = prefix + filter + "为什么掉量？";
      await assert.rejects(dispatch(prompt, signal, { read: () => { calls++; } }), Clarify, prompt);
      // Exercise the same spelling even before the common alias parser can
      // split 容声505只看. Keep this study's own validation independent.
      if (prefix.startsWith("容声505")) {
        assert.throws(() => study.args({ prompt, models: ["容声505"], channels: ["专业电商"], channel: "专业电商" }),
          Clarify, prompt);
      }
    }
  }
  assert.equal(calls, 0);
  for (const prompt of ["容声505在专业电商为什么掉量？", "容声505专业电商少卖20台，是市场问题吗？",
    "容声505，只看专业电商销量下降，先查市场还是自己？", "容声505专业电商最近四周销量下降，先查市场还是自己？降5%要多卖多少台才保住销额？"]) {
    const task = await route(prompt);
    assert.equal(task.question, "BA-06");
    assert.deepEqual(task.args, { ...query, channel: "专业电商" });
  }
  assert.deepEqual(study.args({ prompt: "容声505只看专业电商为什么掉量？", models: ["容声505"],
    channels: ["专业电商"], channel: "专业电商" }), { ...query, channel: "专业电商" });
});

test("the whole request must be covered even without 只看 or a known locality suffix", async () => {
  let calls = 0;
  for (const subset of ["广东省", "北京市", "自营仓", "大湾区", "上海", "苏南", "西溪", "皖南", "北区中转",
    "西溪分销", "金牌会员", "企业采购", "临江网点", "直营", "省会", "经销商", "线下仓", "直营网点"]) {
    for (const prompt of ["冰箱容声505在专业电商" + subset + "的销量为什么下滑？",
      "冰箱容声505只看专业电商" + subset + "，为什么掉量？",
      "BCD-505A 在" + subset + "平台电商销量下降，先查市场还是自己？",
      "容声505为什么少卖？只看" + subset]) {
      await assert.rejects(dispatch(prompt, new AbortController().signal, {
        read() { calls++; },
      }), Clarify, prompt);
    }
  }
  assert.equal(calls, 0);
  for (const prompt of ["冰箱容声505在专业电商的销量为什么下滑？", "容声505专业电商为什么掉量？",
    "容声505在专业电商最近少卖这么多，是市场问题吗？", "容声505在专业电商量额双降，先查大盘还是自己？",
    "容声505，专业电商经营诊断，跟同门和主要竞品是否同步？"]) {
    const task = await route(prompt);
    assert.equal(task.question, "BA-06");
    assert.equal(task.args.channel, "专业电商");
    assert.equal(task.args.own, "容声505");
  }
});

test("BA-06 leaves counting, recovery, ranking, competition and price trials to their owners", async () => {
  for (const phrase of ["近四周少卖多少台？", "市场位置是上升还是下降？", "销量恢复了还要查吗？", "市场份额下降多少？",
    "竞品降价对本款有冲击吗？", "掉量是被竞品抢走了吗？", "如果降5%要多卖多少台才保住销额？",
    "为什么消费者放弃购买？", "我品组合哪款拖累增长？", "品牌整体销量下降为什么？"]) {
    assert.equal(study.match({ prompt: "容声505" + phrase, models: ["容声505"] }), 0, phrase);
  }
  assert.equal((await route("BCD-505A 平台电商近四周少卖多少台？")).question, "BA-05");
  const joint = await route("容声505最近少卖这么多，是市场问题吗，降5%有用吗？");
  assert.equal(joint.question, "BA-06");
  assert.deepEqual(joint.args, query);
});
