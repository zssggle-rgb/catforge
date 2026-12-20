import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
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
  const pair = await route("BCD-505A 掉量，同门是 BCD-506B，同步吗？");
  assert.deepEqual(pair.args, { ...query, own: "BCD-505A", sibling: "BCD-506B" });
});

test("BA-06 refuses missing conditions, swapped roles and abbreviated variants before reading", async () => {
  for (const prompt of ["这款掉量，大盘也这样吗？", "容声505近两周为什么掉量？", "容声505京东为什么掉量？",
    "容声505上周为什么掉量？", "容声505 26W50 为什么掉量？", "容声505渠道合计为什么掉量？",
    "容声505专业电商和平台电商销量下降先查市场还是自己？", "容声505旗舰版为什么掉量？",
    "同门 BCD-506B 与 BCD-505A 同步吗？", "BCD-505A 与 BCD-506B 经营诊断",
    "BCD-505A 跟同门 BCD-506B 同步吗？",
    "容声505只看多门冰箱为什么掉量？", "容声505只统计5000元以上为什么掉量？"]) {
    await assert.rejects(route(prompt), Clarify, prompt);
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
