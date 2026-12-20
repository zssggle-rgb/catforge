import assert from "node:assert/strict";
import test from "node:test";
import { Clarify, plan } from "./task.mjs";
import { continueWith, dispatch } from "./dispatch.mjs";
import position from "./studies/MR-05.mjs";
import purchase from "./studies/CI-05.mjs";

const route = (prompt, resume, modules) => plan(prompt, () => assert.fail("unexpected classifier"), resume, modules);
const signal = new AbortController().signal;
const original = "容声505在专业电商的市场位置是上升还是下降？";
const defaults = { category_code: "REFRIGERATOR", sku: "容声505", lookup: "model", channel: "专业电商",
  weeks: 4, view: "position", position_comparison: true, position_metric: "revenue" };

test("ask for missing category and full model together, then preserve original scope", async () => {
  await assert.rejects(dispatch(original, signal, { read: () => assert.fail("no read") }),
    e => e instanceof Clarify && e.question === "MR-05" && /品类.*完整型号.*专业电商.*四周/u.test(e.message));
  for (const prompt of ["冰箱" + original, "容声505冰箱在专业电商的市场位置变了吗？",
    "冰箱容声505近四周对比前四周在专业电商排第几？", "冰箱容声505在专业电商销额份额掉了吗？",
    "请问冰箱容声505在专业电商排名如何？", "专业电商，冰箱容声505市场地位怎么样？"]) {
    const task = await route(prompt);
    assert.equal(task.question, "MR-05");
    assert.equal(task.tool, "get_market_map");
    assert.deepEqual(task.args, defaults, prompt);
  }
});

test("explicit field, equal non-overlapping ISO windows and per-channel scope", async () => {
  const { channel, ...both } = defaults;
  assert.deepEqual((await route("冰箱容声505参加哪些市场和价值战场？各自的容量、增速、本款排名和份额如何？")).args, both);
  assert.deepEqual((await route("冰箱容声505的市场位置变了吗？")).args, both);
  assert.deepEqual((await route("冰箱容声505在平台电商最近两周销量份额多少？")).args,
    { ...defaults, channel: "平台电商", position_metric: "units", weeks: 2 });
  assert.deepEqual((await route("冰箱 XY-505B 在战场M4-02专业电商26W50对26W46销量排名如何？")).args,
    { ...defaults, sku: "XY-505B", position_field: "M4-02", position_metric: "units", week: "26W50",
      compare_week: "26W46", weeks: 1 });
  assert.deepEqual((await route("冰箱 样牌 型号为 XY-505B 截至26W50在专业电商的市场位置如何？")).args,
    { ...defaults, sku: "XY-505B", week: "26W50" });
});

test("unsupported constraints stop before invoking a reader", async () => {
  for (const part of ["容声505+Pro", "容声505旗舰版", "容声505平台电商和专业电商", "容声505全渠道",
    "容声505近四周对比前两周", "容声505线上", "容声505上月", "容声505剔除专业电商",
    "容声505最近十四周", "容声505近四周26W50对26W48", "容声50526W54", "容声505与样牌605",
    "容声505在战场M4-02和M4-03", "容声505在3000元价带", "容声505在京东", "容声505上周",
    "容声505在多门冰箱", "容声505在冰箱中专业电商的销量占比", "XY-505A + Pro"]) {
    const prompt = "冰箱" + part + "的市场位置如何？";
    await assert.rejects(dispatch(prompt, signal, {
      read: () => assert.fail("unexpected read " + prompt), classify: () => assert.fail("unexpected classifier"),
    }), Clarify, prompt);
  }
});

test("leave transaction, market, brand, diagnosis, competitor and scenario queries with their owners", () => {
  for (const prompt of ["容声505卖得怎样？", "冰箱容声505的直接竞品排名", "容声505销量下降先查市场还是自己？",
    "容声505如果拿到同档参考份额，还有多少可争取空间？", "容声505专业电商降5%，要多卖多少台才能保住销额？",
    "容声505的品牌市场份额", "容声505的竞争压力怎么样？", "容声505在哪些战场？"])
    assert.equal(position.match({ prompt, models: ["容声505"] }), 0, prompt);
  assert.equal(position.match({ prompt: "冰箱容声品牌市场位置", models: [] }), 0);
});

test("choice preserves week, channel, SKU and version on the same task", async () => {
  const prompt = "冰箱样牌505在平台电商截至26W50最近两周市场位置如何？";
  const options = ["A", "B"].map(k => ({ category_code: "REFRIGERATOR", brand: "样牌", sku: "key" + k,
    model: "XY-505" + k, version: "v1" }));
  const pick = await dispatch(prompt, signal, {
    read: () => ({ status: "choose_model", field: "sku", requested: "样牌505", options }),
  });
  const resume = continueWith(pick, pick.models[1]);
  const next = await route(prompt.replace("样牌505", "样牌 XY-505B"), resume);
  assert.deepEqual(next.args, { ...defaults, channel: "平台电商", week: "26W50", weeks: 2, sku: "XY-505B", version: "v1" });
  assert.equal(next.study.picks[0].sku, "keyB");
  await assert.rejects(route(prompt.replace("样牌505", "样牌 XY-505A"), resume), Clarify);
});

test("wave two keeps MR-05 as primary or additional and leaves the shared scope intact", async () => {
  const who = "冰箱 样牌 XY-505B ";
  const one = "市场位置变了吗？", two = "消费者可能因为什么把它列入备选？";
  const modules = new Map([["MR-05", position], ["CI-05", purchase]]);
  const first = await route(who + one + two, undefined, modules);
  const second = await route(who + two + one, undefined, modules);
  assert.deepEqual(first.study.sequence, ["MR-05", "CI-05"]);
  assert.deepEqual(second.study.sequence, ["CI-05", "MR-05"]);
  assert.deepEqual(second.additional[0].task.args, first.args);
  const trial = { match: () => 2, args: ctx => ({ own: ctx.models[0], lookup: "model", channel: ctx.channel }) };
  const price = "在专业电商降5%需要多卖多少才保住销额？";
  const scenario = new Map([["MR-05", position], ["PS-01", trial]]);
  for (const prompt of [who + "最近两周" + one + price, who + price + "最近两周" + one]) {
    const primary = await route(prompt, undefined, scenario);
    const task = primary.question === "MR-05" ? primary : primary.additional[0].task;
    assert.deepEqual(task.args, { ...defaults, weeks: 2, sku: "XY-505B" });
  }
});
