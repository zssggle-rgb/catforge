import assert from "node:assert/strict";
import test from "node:test";
import { existsSync } from "node:fs";
import { Clarify, plan } from "./task.mjs";
import { capacityMentions, checkChannelScope } from "./study-kit.mjs";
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

test("a channel immediately following a capacity alias keeps the SKU, not a count", async () => {
  for (const channel of ["专业电商", "平台电商"]) {
    for (const sku of ["容声505", "甲牌 ６１３"]) {
      const original = "冰箱" + sku + "只看" + channel + "的市场位置是上升还是下降？";
      const task = await route(original);
      assert.equal(task.question, "MR-05");
      assert.deepEqual(task.args, { ...defaults, sku, channel });
      assert.equal(task.prompt, original);
      await assert.rejects(route(original.replace("只看", "+Pro只看")), Clarify);
    }
  }
  for (const prompt of ["累计售出505只冰箱", "售出505只，按渠道分列", "最近多卖505台", "价格降至505元"])
    assert.deepEqual([...capacityMentions(prompt)], [], prompt);
  await assert.rejects(route("冰箱容声505只看专业电商和平台电商的市场位置"), Clarify);
  await assert.rejects(route("冰箱容声505只看专业电商某店的市场位置"), Clarify);
  await assert.rejects(route("冰箱容声505只看专业电商5000元以上的市场位置"), Clarify);
});

test("a channel restriction permits only the exact market revenue floor in a verified growth request", () => {
  const prefix = "近四周容声冰箱只看平台电商哪些市场还有增长机会，";
  const prompt = prefix + "市场规模10000元以上？";
  const args = {view: "opportunity", brand: "容声", opportunity_review: true, channel: "平台电商",
    rules: {min_market_revenue: "10000"}};
  const task = {question: "MR-02", tool: "get_market_size", models: [], args};
  assert.doesNotThrow(() => checkChannelScope(prompt, task));
  for (const other of [undefined, {...task, tool: "other"}, {...task, question: "MR-01"},
    {...task, models: ["容声505"]}, ...[{view: "size"}, {brand: ""}, {opportunity_review: false},
      {channel: "专业电商"}, {rules: {}}, {rules: {min_market_revenue: "1000"}}].map(change =>
      ({...task, args: {...args, ...change}}))])
    assert.throws(() => checkChannelScope(prompt, other), Clarify);
  for (const part of ["10000元以上", "单价10000元以上", "市场规模10000元以上，另看5000元以上",
    "市场规模10000元以上，市场容量10000元以上", "市场规模10000元以上，城南店",
    "市场规模10000元以上，高价带", "市场规模10000元以上，华南地区"])
    assert.throws(() => checkChannelScope(prefix + part, task), Clarify, part);
});

if (existsSync(new URL("./studies/MR-02.mjs", import.meta.url))) {
  test("brand growth retains the same channel and amount for either revenue floor wording", async () => {
    for (const channel of ["专业电商", "平台电商"]) {
      const prefix = "近四周容声冰箱只看" + channel + "哪些市场还有增长机会，";
      for (const [part, amount] of [["市场规模10000元以上", "10000"], ["市场规模10000元及以上", "10000"],
        ["市场规模至少10000元", "10000"], ["市场销额1万元以上", "10000"], ["市场容量010000.0050元以上", "10000.005"]]) {
        const task = await route(prefix + part);
        assert.equal(task.prompt, prefix + part);
        assert.deepEqual(task.args, {category_code: "REFRIGERATOR", weeks: 4, view: "opportunity", channel,
          brand: "容声", opportunity_review: true, rules: {min_market_revenue: amount}});
      }
      for (const part of ["10000元以上", "市场规模10000元以上，品牌份额多少？", "市场规模10000元以上，另看5000元以上"])
        await assert.rejects(route(prefix + part), Clarify);
    }
  });
}

test("a hypothetical share or a peer median is not the current share", () => {
  const match = text => position.match({ prompt: "冰箱容声505" + text, models: ["容声505"] });
  for (const question of ["如果销量份额达到15%，能多卖多少台？", "如果达到同档份额的中位数，还有多少空间？",
    "假如拿到同档销量份额中位数，增量多少？", "按份额目标15%计算，还有多少可争取空间？"]) {
    assert.equal(match(question), 0, question);
    assert.equal(match("市场位置变了吗？" + question), 2, question);
  }
  for (const question of ["当前销量份额是多少？", "同款销量份额上升了吗？", "当前份额达到15%了吗？"])
    assert.equal(match(question), 2, question);
});

test("an explicit channel cannot silently absorb an outlet or price filter", async () => {
  const modules = new Map([["PS-01", { match: () => 2, args: ctx => ({
    lookup: "model", own: ctx.models[0], channel: ctx.channel }) }]]);
  for (const channel of ["专业电商", "平台电商"]) {
    const start = "容声505只看" + channel;
    for (const extra of ["城南店", "某站点", "中价位", "高价带", "三千到五千元", "3000至4000这一档", "华东区",
      "的北京区域", "低价款", "广东省", "自营仓", "，只要两门的，", "，燕尾仓，", "，仅限海岛，", "白色款",
      "的不同客群", "，降5%保销额，按白色款", "，只看某个组，"])
      await assert.rejects(route(start + extra + "降5%保销额", undefined, modules), Clarify, extra);
    for (const rest of ["降5%保销额", "近四周少卖20台", "如果拿到同档参考份额", "同一档参考份额", "同价位有优势吗？"])
      assert.equal((await route(start + rest, undefined, modules)).args.channel, channel);
  }
});

test("a scoped brand landscape must not be checked as a SKU or admit incomplete requests", async () => {
  const query = "甲牌冰箱只看专业电商，市场位置变了吗？";
  const make = overrides => new Map([["MR-01", { match: () => 2, args: ctx => ({
    view: "size", brand: "甲牌", brand_landscape: true, channel: ctx.channel,
    ...(ctx.models.length ? { lookup: "model", own: ctx.models[0] } : {}), ...overrides }) }]]);
  const task = await route(query, undefined, make({}));
  assert.equal(task.question, "MR-01");
  assert.equal(task.args.brand, "甲牌");
  assert.equal(task.args.channel, "专业电商");
  for (const change of [{ brand: "" }, { view: "other" }, { brand_landscape: false }, { channel: undefined }])
    await assert.rejects(route(query, undefined, make(change)), Clarify);
  for (const change of ["城南店", "高价带", "和平台电商"])
    await assert.rejects(route(query.replace("电商", "电商" + change), undefined, make({})), Clarify);
  await assert.rejects(route("冰箱甲牌505只看专业电商广东省，市场位置变了吗？", undefined, make({})), Clarify);
});

test("recognize the product's existing market without accepting a new denominator", async () => {
  const { channel, ...both } = defaults;
  for (const ask of ["参加了哪些市场", "参加哪些市场", "参与了哪些细分市场", "进入了哪个基础市场",
    "属于哪个市场", "目前在哪个市场"]) {
    const prompt = "冰箱容声505" + ask + "？";
    const task = await route(prompt);
    assert.equal(task.question, "MR-05", prompt);
    assert.deepEqual(task.args, both);
    for (const clause of [ask + "？消费者为什么买？", "消费者为什么买？" + ask + "？"]) {
      const combined = "冰箱容声505" + clause;
      assert.equal(position.match({ prompt: combined, models: ["容声505"] }), 2, combined);
      assert.deepEqual(position.args({ prompt: combined, category: "REFRIGERATOR", models: ["容声505"] }), both);
    }
  }
  for (const ask of ["所属市场的销量份额变化如何", "目前在所属市场的销量份额怎么样",
    "在所属的基础市场销量排名如何", "在所在细分市场的销量份额升了吗", "现在在所属市场的量份额变了吗"]) {
    const task = await route("冰箱容声505" + ask + "？");
    assert.deepEqual(task.args, { ...both, position_metric: "units" }, ask);
  }
  for (const restriction of ["其他市场", "多门冰箱", "三门冰箱市场", "多门所属市场", "指定市场",
    "京东市场", "海外市场", "任意前缀所属市场", "品牌所在市场", "所属市场之外", "只看高端市场"]) {
    const prompt = "冰箱容声505目前在" + restriction + "的销量份额怎么样？";
    await assert.rejects(route(prompt), Clarify, prompt);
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

test("share wording leaves competitor pressure, price response and two-model trade with their original plans", async () => {
  const a = "BCD-502WFP9CZXG1", b = "BCD-505Q50CZLBD";
  for (const [prompt, owner] of [
    ["美菱502价格这么低，对我们哪些产品有影响？这些产品的销量份额有没有受到冲击？", "CR-07"],
    ["冰箱容声505份额下降，要不要跟价？", "CR-07"],
    [a + "在专业电商会抢走我们哪些产品的销量份额？", "CR-07"],
    [a + "低价会影响我们的市场份额吗？", "CR-07"],
    ["美菱 " + a + " 跟容声 " + b + " 比，销量和份额谁更高？", "CR-06"],
    [a + "和" + b + "在平台电商的销额份额有何差异？", "CR-06"],
  ]) {
    const expected = await route(prompt, undefined, new Map());
    const actual = await route(prompt);
    assert.equal(expected.question, owner);
    assert.equal(actual.question, owner, prompt);
    assert.deepEqual(actual.args, expected.args, prompt);
    assert.deepEqual(actual.required, expected.required, prompt);
  }
  for (const ask of ["份额下降了吗？", "专业电商销量份额提高了吗？", "销额排名如何？", "排第几？"]) {
    const task = await route("冰箱容声505" + ask);
    assert.equal(task.question, "MR-05");
    assert.equal(task.args.sku, "容声505");
  }
  const joint = await route("冰箱容声505市场位置变了吗？顾客为什么会下单？");
  assert.deepEqual(joint.study.sequence, ["MR-05", "CI-05"]);
  assert.equal(joint.additional[0].task.question, "CI-05");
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


test("standalone purchase questions preserve both orders, model selection and position filters", async () => {
  const modules = new Map([["MR-05", position], ["CI-05", purchase]]);
  const where = "市场位置变了吗？";
  const { channel, ...both } = defaults;
  for (const why of ["顾客为什么会下单？", "为什么顾客会放弃？", "为什么会购买？", "消费者为什么买？",
    "顾客为什么会选择它？", "用户为何选中它？", "为什么会放弃这款？", "为什么会把它列入备选？"]) {
    for (const prompt of ["冰箱容声505" + where + why, "冰箱容声505" + why + where]) {
      const task = await route(prompt, undefined, modules);
      const tasks = [task, task.additional[0].task];
      assert.deepEqual(tasks.map(x => x.question), prompt.indexOf(where) < prompt.indexOf(why) ?
        ["MR-05", "CI-05"] : ["CI-05", "MR-05"], prompt);
      assert.deepEqual(tasks.find(x => x.question === "MR-05").args, both, prompt);
    }
  }
  const reverse = await route("容声505冰箱为什么顾客会放弃？市场位置变了吗？", undefined, modules);
  assert.deepEqual(reverse.additional[0].task.args, both);
  const comma = await route("冰箱容声505市场位置变了吗，为什么顾客会放弃？", undefined, modules);
  assert.deepEqual(comma.args, both);
  assert.equal(comma.additional[0].task.question, "CI-05");
  for (const why of ["用户为什么选它？", "为什么顾客会放弃？", "消费者为什么购买？"]) {
    for (const prompt of ["冰箱 样牌 XY-505B 在专业电商截至26W50近两周排第几？" + why,
      "冰箱 样牌 XY-505B " + why + "在专业电商截至26W50近两周排第几？"]) {
      assert.deepEqual(position.args({ prompt, models: ["XY-505B"], category: "REFRIGERATOR",
        channel, channels: [channel] }), { ...defaults, sku: "XY-505B", week: "26W50", weeks: 2 }, prompt);
    }
  }
});

test("a purchase condition, past price action or ambiguous qualifier is not a second standalone goal", () => {
  for (const tail of ["市场位置如何？顾客为什么放弃京东渠道？", "为什么顾客放弃这个战场？市场位置呢？",
    "市场位置怎么变？在京东为什么会购买？", "在低价款中为什么买？市场位置如何？",
    "市场位置如何？降价5%后为什么会下单？", "市场位置如何？顾客为什么在降5%后放弃？",
    "为什么顾客放弃专业电商？市场位置如何？", "为什么放弃M4-02？市场位置如何？",
    "市场位置变了吗？为什么顾客会下单但只看门店？", "如果放弃购买，市场位置会提升吗？"]) {
    const prompt = "冰箱容声505" + tail;
    assert.throws(() => position.args({ prompt, models: ["容声505"], category: "REFRIGERATOR" }), Clarify, prompt);
  }
  for (const prompt of ["冰箱容声505为什么顾客会放弃？", "顾客为什么会下单冰箱容声505？"])
    assert.equal(position.match({ prompt, models: ["容声505"] }), 0);
});
