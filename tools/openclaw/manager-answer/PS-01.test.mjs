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
    ["降5%要多卖多少才能保证销额不降？", "5"], ["要不要降价5%保额？", "5"],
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
    "近两周降5%需要多卖多少台", "按标价降5%保额", "若打九五折能保销额吗", "和平台电商降5%保额",
    "要不要降价，若涨5%保额呢？"]) {
    await assert.rejects(route("容声505专业电商" + phrase), e => e instanceof Clarify && e.question === "PS-01", phrase);
  }
  await assert.rejects(route("容声505降5%保额"), e => e instanceof Clarify && /渠道/u.test(e.message));
});

test("the previous cut cannot supply a rate for a later trial", async () => {
  for (const first of ["降价3%后卖得少", "降价5%后卖得差", "降价3%了，卖得少", "下调２％后掉量", "降3%后掉量", "降价3%，掉量了"]) {
    for (const next of ["若降价能解决吗？", "若降价能改善吗？", "若降价有用吗？", "若再降5%有用吗？"]) {
      const prompt = "样牌618专业电商" + first + "，" + next;
      await assert.rejects(dispatch(prompt, new AbortController().signal, {
        read: () => assert.fail("unexpected read: " + prompt),
        classify: () => assert.fail("unexpected classification: " + prompt),
      }), Clarify, prompt);
    }
  }
  const result = await route("样牌618专业电商销量下降了，若降价能解决吗？");
  assert.deepEqual(result.study.sequence, ["BA-06", "PS-01"]);
  assert.deepEqual(result.additional[0].task.args, { ...query, own: "样牌618" });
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

test("category boundaries and quoted value names are not requests to change prices", async () => {
  for (const prompt of ["空调价值「节能」有哪些技术方案", "空调价值「多款共同价值」有哪些方案",
    "冰箱价值「调价」有哪些方案", "冰箱价值名称为“降价5%保额”有哪些方案", '空调 价值名称："上调5%试算"有哪些方案',
    "空调价值地图有哪些方案", "空调价格带有哪些？"]) {
    assert.equal(price.match({ prompt }), 0, prompt);
  }
  for (const tail of ["这台空调调价试算", "空调价格怎么调？", "空调降5%，要多卖多少台才能保住销额？"]) {
    const prompt = "样牌 XY-505B 专业电商" + tail;
    const task = await route(prompt);
    assert.equal(task.question, "PS-01");
    assert.equal(task.study.ctx.prompt, prompt);
    assert.equal(task.args.category_code, "AC");
    assert.equal(task.args.own, "XY-505B");
  }
  const mixed = "空调价值「调价」有哪些方案？XY-505B 专业电商降5%保额";
  assert.equal(price.match({ prompt: mixed }), 2);
  assert.throws(() => price.args({ prompt: mixed, models: ["XY-505B"], channel: "专业电商",
    channels: ["专业电商"] }), Clarify);
});

test("specific shops and custom price bands cannot become channel-wide trials", async () => {
  let reads = 0;
  for (const model of ["容声505，", "容声 505 ", "样牌 XY-505B", "样牌 XY-505B只看"])
    for (const channel of ["平台电商", "专业电商"])
      for (const limit of ["城南店", "的旗舰店", "某专柜", "某站点", "华东区", "高价带", "中价位", "低价段", "中高端档",
        "3000至4000这一档", "3000至低于4000", "3000以上", "三千到四千档", "3K-4K", "3000档"]) {
        const prompt = "冰箱" + model + channel + limit + "降5%要多卖多少台保销额？";
        const own = model.includes("XY-") ? "XY-505B" : model.replace("，", "").trim();
        assert.throws(() => price.args({ prompt, models: [own], channels: [channel], channel }),
          e => e instanceof Clarify && /店铺.*价档/u.test(e.message), prompt);
        await assert.rejects(dispatch(prompt, new AbortController().signal, { read() { reads++; } }), Clarify, prompt);
      }
  assert.equal(reads, 0);
  assert.equal((await route("样牌 XK-505-123专业电商降5%多卖20台能保额吗？")).args.own, "XK-505-123");
  for (const clause of ["降5%多卖20台能保额吗？", "降5%这一档要多卖多少台才能保住销额？"]) {
    const task = await route("容声505，专业电商" + clause);
    assert.deepEqual(task.args, { ...query, price_step_pct: "5" });
  }
});

test("unrecognized subsets before or after the trial stop before any channel read", async () => {
  let reads = 0;
  for (const limit of ["仅限北京市", "北京", "广东省", "南边区域", "只要两门的", "低价款", "自营仓",
    "只看银色", "排除会员", "只算嵌入式", "小容量", "清仓批次", "指定网点", "新客"])
    for (const model of ["容声505，", "样牌 XY-505B "])
      for (const clause of [limit + "，降5%保销额", "降5%保销额，" + limit, "，" + limit + "，降5%要多卖多少台保住销额？"]) {
        const prompt = "冰箱" + model + "在专业电商" + clause;
        await assert.rejects(dispatch(prompt, new AbortController().signal, { read() { reads++; } }), Clarify, prompt);
      }
  assert.equal(reads, 0);
  for (const cap of ["容声505", "容声 505 升", "容声505L"]) {
    const task = await route("冰箱" + cap + "，专业电商我想试着降5%，多卖20台能保住销额吗？");
    assert.equal(task.args.price_step_pct, "5");
  }
  for (const phrase of ["仅限专业电商，若降5%要多卖多少台才能保额？",
    "在平台电商最近少卖这么多，是市场问题吗，降5%有用吗？",
    "专业电商近四周销量下降，应该先查市场还是自己？降5%要多卖多少台才能保住销额？"]) {
    const channel = phrase.includes("平台") ? "平台电商" : "专业电商";
    const args = price.args({ prompt: "冰箱样牌 XY-505B " + phrase, models: ["XY-505B"],
      channels: [channel], channel });
    assert.equal(args.price_step_pct, "5");
  }
  for (const brand of ["美的", "西门子", "样牌"]) {
    const task = await route("冰箱" + brand + " XY-505B 专业电商降5%保额");
    assert.equal(task.args.own, "XY-505B");
  }
});

test("a separate share target is not a second price step, in either order", async () => {
  const space = { match: () => 2, args: ctx => ({ sku: ctx.models[0], lookup: "model", channel: ctx.channel }) };
  const modules = new Map([["PS-01", price], ["MR-06", space]]);
  const combined = q => plan("冰箱容声505" + q, assert.fail, undefined, modules);
  const goal = "按目标份额15%，还有多少可争取空间？";
  const hold = "专业电商近四周降5%，要多卖多少台才能保住销额？";
  for (const share of [goal, "按目标销量份额15.25％，还有多少可争取空间？",
    "如果销量份额达到15%，还有多少可争取空间？", "如果拿到同档参考份额，还有多少可争取空间？"]) {
    for (const clause of [share + hold, hold + share]) {
      const task = await combined(clause);
      const item = task.question === "PS-01" ? task : task.additional[0].task;
      assert.deepEqual(item.args, { ...query, price_step_pct: "5", category_code: "REFRIGERATOR" });
      assert.equal(item.study.ctx.prompt, "冰箱容声505" + clause);
    }
  }
  const missing = await combined(goal + hold.replace("专业电商", ""));
  assert.match(missing.additional[0].missing, /试价渠道/u);
  await assert.rejects(combined(hold.replace("专业电商", "") + goal), /试价渠道/u);
  for (const condition of ["城南店", "中价位", "本周", "近两周", "按标价", "不打算"]) {
    const clause = hold.replace("近四周", condition);
    await assert.rejects(combined(clause + goal), Clarify, clause);
    assert.ok((await combined(goal + clause)).additional[0].missing, clause);
  }
  const two = hold.replace("降5%", "降8%后降5%");
  for (const clause of [two + goal, goal + two]) await assert.rejects(combined(clause), Clarify, clause);
  for (const note of ["在城南店", "近两周", "上月", "高价带", "按标价", "仅限城区", "，只要两门的"]) {
    const task = await combined(note + goal + hold);
    assert.ok(task.additional[0].missing, note);
  }
  for (const clause of [goal.replace("？", "，") + hold, goal + hold.replace("降5%", "降5%或8%"),
    goal + hold.replace("降5%", "取消降5%的试算"), goal.replace("15%", "15%或25%") + hold,
    goal.replace("15%", "150%") + hold, goal.replace("目标份额", "销额目标份额") + hold]) {
    assert.throws(() => price.args({ prompt: "冰箱容声505" + clause, models: ["容声505"],
      channels: ["专业电商"], channel: "专业电商" }), Clarify, clause);
  }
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

test("a cancelled or negated direction never triggers a price read", async () => {
  let reads = 0;
  for (const clause of ["取消降5%的试算，改为维持原价", "不是降5%，是维持原价，如何保额？",
    "不打算降5%，要保额怎么办？", "如果不降5%，要多卖多少台才能保住销额？", "撤回涨价5%的试算",
    "不下调5%，只看原价保额", "不要按降5%试算", "降5%这档先取消，要保额怎么办？",
    "不涨价，也不降价，维持原价", "不降5%，不涨5%，如何保额？", "取消之前降5%的试算",
    "不建议降价5%，要保额怎么办", "不要给我试算降5%，要保额", "不是要降价5%，是要维持原价保额",
    "取消了降5%的试算", "撤销掉涨价5%的试算"]) {
    const prompt = "容声505专业电商" + clause;
    await assert.rejects(dispatch(prompt, new AbortController().signal, { read() { reads++; } }),
      e => e instanceof Clarify && e.question === "PS-01" && /维持原价/u.test(e.message), prompt);
  }
  assert.equal(reads, 0);
});

test("a clear replacement keeps only the active direction and rate, including in the optional choices", async () => {
  const findings = ["上调试算", "下调试算", "维持对照", "计算锚点", "试行与撤回", "同门与竞品"]
    .map(label => ({ label, detail: label + "原句" }));
  const data = { price_adjustment: { product: { model: "XY-505B" } }, report: { findings } };
  for (const [clause, side, rate] of [["不降价，若涨5%", "上调", "5"],
    ["不是降5%，是涨3%保额", "上调", "3"], ["取消上调7%的试算，改为下调2.5%保额", "下调", "2.5"],
    ["调整价格时不要降5%，改成涨3%试算", "上调", "3"]]) {
    const task = await route("XY-505B专业电商" + clause);
    assert.equal(task.args.price_step_pct, rate);
    const result = price.present(data, task.study.ctx);
    assert.equal(result.headline, side + "试算原句");
    assert.deepEqual(result.optional, []);
    assert.ok(result.primary.every(row => !row.label.includes("试算")));
  }
});

test("role plus 的 binds an alias before selection and retains its SKU, rate and channel after selection", async () => {
  const signal = new AbortController().signal;
  for (const [word, field] of [["同门", "sibling"], ["同品牌款", "sibling"], ["兄弟款", "sibling"],
    ["竞品", "competitor"], ["对手", "competitor"]]) {
    const prompt = "容声505专业电商降5%保销额，比较" + word + "的甲牌600";
    const pick = await dispatch(prompt, signal, { read(tool, args) {
      assert.equal(tool, "analyze_key_product_performance");
      assert.deepEqual(args, { ...query, price_step_pct: "5", [field]: "甲牌600" });
      return { status: "choose_model", field, requested: "甲牌600", options: ["A", "B"].map(sku => ({
        sku, model: "XY-600" + sku, brand: "甲牌", category_code: "REFRIGERATOR", version: "v1" })) };
    } });
    const resume = continueWith(pick, pick.models[1]);
    const next = await route(prompt.replace("甲牌600", pick.models[1]), resume);
    assert.deepEqual(next.args, { ...query, price_step_pct: "5", [field]: "XY-600B", version: "v1" });
    assert.deepEqual(next.study.picks[0], { field, sku: "B", model: "XY-600B", label: "甲牌 XY-600B" });
    await assert.rejects(route(prompt.replace("甲牌600", pick.models[1])
      .replace(word, field === "sibling" ? "竞品" : "同门"), resume), Clarify);
  }
});
