import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { plan, experts, Clarify } from "./task.mjs";

const a = "XX-654QR(B)", b = "ZY-59000";
const route = text => plan(text, () => assert.fail("unexpected model call"));

test("same feature, four distinct outcomes, no SKU-specific router", async () => {
  for (const [query, id] of [
    [a + " 平台电商哪些对手也主打净化？", "CR-05"],
    [a + "和" + b + "看净化怎么选？谁卖得好", "CR-06"],
    [a + "的净化技术是什么", "PR-05"],
    [a + "回应了哪些家庭的净化需求", "CI-04"],
    [a + "在" + b + "的竞品榜排第几", "CR-05"],
    [a + "专业电商最近销量反弹是否恢复？", "BA-05"],
    [a + "降价是否冲击" + b, "CR-07"],
  ]) {
    const task = await route(query);
    assert.equal(task.question, id);
    assert.equal(task.prompt, query);
    assert.ok(readFileSync(new URL("../skills/" + task.skill + "/SKILL.md", import.meta.url), "utf8")
      .includes("name: " + task.skill));
    assert.equal(task.tool, experts[id][0]);
  }
});

test("retain axis, channel, quantity and date, no guessed third model", async () => {
  const pair = await route(a + "和" + b + "机身宽度最多 745 mm 哪款符合？");
  assert.deepEqual(pair.models, [a, b]);
  assert.equal(pair.conditions.dimension.value, "745");
  assert.equal(pair.conditions.dimension.axis, "宽");
  assert.equal(pair.args.prompt, pair.prompt);
  const week = await route(a + "平台电商近四周少卖多少台？");
  assert.equal(week.args.channel, "平台电商");
  assert.deepEqual(week.conditions.dates, ["近四周"]);
  assert.equal(week.args.focus, "units");
  assert.deepEqual((await route(a + "跟价？")).args.focus, "prices");
  assert.equal((await route(a + "和" + b + "谁更便宜")).args.reference_model, b);
  await assert.rejects(route(a + "和" + b + "机身宽最多75cm深最多64cm怎么选"), Clarify);
});

test("model provides only source spans and allowlisted intent, never a fabricated suffix", async () => {
  const q = "样牌599，厨房小会喜欢吗";
  const suggest = { cue: "厨房小", models: ["样牌599"], question: "CI-04" };
  const t = await plan(q, () => ({ ...suggest, version: "override", tool: "anything" }));
  assert.equal(t.args.sku, "样牌599");
  assert.equal(t.args.version, undefined);
  for (const invalid of [{ cue: "捏造" }, { question: "__proto__" }, { models: [a] }, { models: [] }])
    await assert.rejects(plan(q, () => ({ ...suggest, ...invalid })), Clarify);
});

test("when all codes are explicit the classifier can only supply intent", async () => {
  const q = "某牌 " + a + " 如果写一页介绍，最有底气讲哪一点？";
  for (const models of [["某牌 " + a], [], [b]]) {
    const t = await plan(q, () => ({ question: "PR-05", cue: "最有底气", models }));
    assert.deepEqual(t.models, [a]);
    assert.equal(t.args.sku, a);
  }
  await assert.rejects(plan(q, () => ({ question: "PR-05", cue: "捏造", models: [a] })), Clarify);
  const pair = await plan(a + "和" + b + " 二选一？",
    () => ({ question: "CR-06", cue: "二选一", models: [b] }));
  assert.deepEqual(pair.models, [a, b]);
});

test("a full-width suffix stays bound through routing, classification and selection", async () => {
  const q = "样牌 XX-654QR（B）最近出了几台？";
  const t = await plan(q, () => ({ question: "BA-05", cue: "出了几台", models: ["XX-654QR（B）"] }));
  assert.equal(t.args.own, a);
  assert.equal(t.prompt, q);
  assert.equal((await route("ＸＸ－６５４ＱＲ（Ｂ）的核心卖点")).args.sku, a);
  assert.equal((await plan(q, null, { ...t, version: "v2" })).args.own, a);
  await assert.rejects(route("XX-654QR（B 最近销量"), Clarify);
  await assert.rejects(route("XX-654QR (B) 最近销量"), Clarify);
  await assert.rejects(route("ＸＸ－６５４ＱＲ（ Ｂ）最近销量如何？"), Clarify);
  await assert.rejects(route("XX-654QR（B ）最近销量"), Clarify);
});

test("a leading brand and capacity go to the graph without selecting a variant", async () => {
  const impact = await route("样牌620价格很低，对我们哪些产品有影响？销量受到冲击吗？");
  assert.equal(impact.question, "CR-07");
  assert.equal(impact.args.competitor, "样牌620");
  assert.equal(impact.args.own_skus, undefined);
  assert.equal((await route("品牌甲 410 适合哪些家庭？")).args.sku, "品牌甲 410");
});
