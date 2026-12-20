import assert from "node:assert/strict";
import test from "node:test";
import { plan } from "./task.mjs";
import { Clarify } from "./study-kit.mjs";
import { continueWith, dispatch } from "./dispatch.mjs";
const { default: price } = await import("./studies/PS-01.mjs");

const route = (prompt, resume) => plan(prompt, () => assert.fail("unexpected classifier"), resume);
const query = { view: "price_adjustment", own: "容声505", lookup: "model", channel: "专业电商" };
const original = "容声505专业电商降5%，要多卖多少台才能保住销额？";

test("PS-01 routes the original revenue threshold and preserves the requested rate without adding other views", async () => {
  const task = await route(original);
  assert.equal(task.question, "PS-01");
  assert.equal(task.tool, "analyze_key_product_performance");
  assert.deepEqual(task.args, { ...query, price_step_pct: "5" });
  for (const [prompt, rate] of [["若下调 5.25％，保住销售额得多卖几台？", "5.25"],
    ["想涨价10%，销量最多可少多少？", "10"], ["降五个点要多卖几台？", "5"],
    ["降幅为0.01%保额", "0.01"], ["若按成交均价长期打九五折要多卖多少台保额？", "5"]]) {
    const result = await route("容声505专业电商" + prompt);
    assert.deepEqual(result.args, { ...query, price_step_pct: rate }, prompt);
  }
  for (const prompt of ["现在要不要调价？", "降几个点能保额？", "要涨多少才合适？", "调价试算"]) {
    assert.deepEqual((await route("容声505专业电商" + prompt)).args, query, prompt);
  }
});

test("PS-01 preserves complete role identities including suffixes and never treats a model hyphen as a negative rate", async () => {
  const task = await route("冰箱样牌 XY-505B（E） 和同门 XY-600C、竞品 XY-300X，专业电商降五个点保销额？");
  assert.deepEqual(task.args, { ...query, category_code: "REFRIGERATOR", own: "XY-505B(E)", sibling: "XY-600C",
    competitor: "XY-300X", price_step_pct: "5" });
  for (const prompt of ["容声505（E）专业电商降5%保销额", "XY-505B 与 XY-300X 专业电商降5%保额",
    "XY-505B 专业电商降5%保额，另看同门"]) {
    await assert.rejects(route(prompt), Clarify, prompt);
  }
});

test("price, period, channels, unsupported goals and conflicting conditions need clarification", async () => {
  for (const phrase of ["降0%保额", "降20.01%保额", "降5.001%保额", "降5%或10%保额", "下调5%又上调5%保额",
    "降200元能保住销额吗", "降到2999元保销额", "若降5%能保利润吗", "若降5%销量会增加多少",
    "近两周降5%需要多卖多少台", "按标价降5%保额", "若打九五折能保销额吗", "和平台电商降5%保额"]) {
    await assert.rejects(route("容声505专业电商" + phrase), e => e instanceof Clarify && e.question === "PS-01", phrase);
  }
  await assert.rejects(route("容声505降5%保额"), e => e instanceof Clarify && /渠道/u.test(e.message));
});

test("ordinary sales, past price changes, rival pressure, coupons and ladder questions stay separate", async () => {
  for (const prompt of ["已降价5%，是否有效", "已经降了5%，多卖了多少", "降价后为什么会下单",
    "上周降价5%，效果怎么样？", "对手降价5%，要不要跟价？", "竞品降价造成多少冲击",
    "平台发券降5%，怎么促销？", "成交均价降5%，为什么销量还滑了", "销量下降5%，为什么少卖",
    "价格体系有没有倒挂", "同档参考份额还能多卖多少", "为什么降价", "调价后怎么样？"]) {
    assert.equal(price.match({ prompt }), 0, prompt);
  }
  assert.equal((await route("容声505专业电商近四周少卖多少台？")).question, "BA-05");
});

test("the original three questions keep MR-05 and CI-05 independent when only the price channel is missing", async () => {
  const joint = "容声 505 的市场位置变了吗？消费者可能因为什么把它列入备选？降 5% 需要多卖多少才保住销额？";
  await assert.rejects(route(joint), e => e instanceof Clarify && e.question === "MR-05" && /品类/u.test(e.message));
  for (const complete of [false, true]) {
    const prompt = "冰箱" + (complete ? joint.replace("降 5%", "专业电商降 5%") : joint);
    const task = await route(prompt);
    assert.deepEqual(task.study.sequence, ["MR-05", "CI-05", "PS-01"]);
    assert.equal(task.args.sku, "容声 505");
    assert.equal(task.additional[0].task.args.profile_type, "purchase_decision");
    assert.equal(task.additional[0].task.args.channel, undefined);
    assert.equal(task.additional[0].task.study.ctx.originalPrompt, prompt);
    if (complete) assert.deepEqual(task.additional[1].task.args, {
      ...query, category_code: "REFRIGERATOR", own: "容声 505", price_step_pct: "5" });
    else assert.match(task.additional[1].missing, /试价渠道/u);
  }
});

test("picker retains the PS-01 rate and channel and pins the chosen SKU and version", async () => {
  const prompt = "样牌505专业电商降10%保销额，需多卖几台？";
  const signal = new AbortController().signal;
  const choice = await dispatch(prompt, signal, { read(tool, args) {
    assert.equal(tool, "analyze_key_product_performance");
    assert.equal(args.price_step_pct, "10");
    return { status: "choose_model", field: "own", requested: "样牌505",
      options: ["A", "B"].map(sku => ({ sku, model: "XY-505" + sku, brand: "样牌",
        category_code: "REFRIGERATOR", version: "v1" })) };
  } });
  const resume = continueWith(choice, choice.models[1]);
  const selected = prompt.replace("样牌505", "样牌 XY-505B");
  const next = await route(selected, resume);
  assert.deepEqual(next.args, { ...query, own: "XY-505B", version: "v1", price_step_pct: "10" });
  assert.equal(next.study.picks[0].sku, "B");
  await assert.rejects(route(selected.replace("10%", "5%"), resume), Clarify);
  await assert.rejects(route(selected.replace("专业", "平台"), resume), Clarify);
});
