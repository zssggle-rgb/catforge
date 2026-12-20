import assert from "node:assert/strict";
import test from "node:test";
import study from "./studies/PI-02.mjs";
const { plan, Clarify } = await import("./task.mjs");
const { continueWith, dispatch } = await import("./dispatch.mjs");

const ask = text => plan(text, () => { throw Error("unexpected classifier"); });
const initial = "容声505与美菱502相比，下次迭代最应补什么？";
const full = "AB-505EX 与 XY-502WW 相比，专业电商下次迭代最应补什么？";

test("PI-02 asks for channel and role before comparing any conditions", async () => {
  await assert.rejects(ask(initial), e => e instanceof Clarify && e.question === "PI-02" && /专业电商/.test(e.message));
  const first = await ask("专业电商，" + initial);
  assert.equal(first.question, "PI-02");
  assert.deepEqual(first.args, { own: "容声505", competitor: "美菱502", lookup: "model", view: "iteration_plan", channel: "专业电商" });
  for (const phrase of ["与美菱502相比，容声505下次迭代最应补什么？", "美菱502作为对标，容声505改款怎么改？",
    "竞品美菱502和我品容声505，下一代该怎么改", "容声505与美菱502相比，哪些优势必须保留，哪些短板优先补？"])
    assert.deepEqual((await ask(phrase + "专业电商")).args, first.args);
  for (const text of [full, "对比 XY-502WW，AB-505EX 专业电商下一代要改什么？",
    "竞品 XY-502WW 和我品 AB-505EX，专业电商怎么改款？",
    "AB-505EX 与 XY-502WW 相比，专业电商哪些功能可以精简？"]) {
    const task = await ask(text);
    assert.equal(task.question, "PI-02", text);
    assert.equal(task.args.own, "AB-505EX", text);
    assert.equal(task.args.competitor, "XY-502WW", text);
  }
  for (const s of ["谁更适合", "功能怎么选", "机身哪款更窄", "谁的配置好", "应该买哪个", "调价后效果如何",
    "主卖点怎么改", "应该怎么宣传", "新品定义怎么做", "产品线该撤哪款"])
    assert.equal(study.match({ prompt: s, models: ["A", "B"] }), 0, s);
  assert.throws(() => study.verify({}, {}));
});

test("PI-02 cannot widen a named outlet, region or price tier to the entire channel", async () => {
  for (const scope of ["城南店", "某站点", "华东区", "中价位", "三千至五千元", "3000到4000这一档"]) {
    await assert.rejects(ask(full.replace("专业电商", "专业电商" + scope)), Clarify, scope);
    await assert.rejects(ask("容声505只看平台电商" + scope + "，与美菱502相比，下次迭代怎么改？"), Clarify, scope);
  }
});

test("PI-02 refuses unconsumed constraints before reading, with or without an explicit limit verb", async () => {
  assert.equal((await ask("专业电商，美的 AB-505EX 与甲牌 XY-502WW 相比，下一代怎么改？")).args.own, "AB-505EX");
  for (const label of ["广东省", "低价款", "自营仓"]) {
    await assert.rejects(ask("专业电商" + label + " AB-505EX 与 XY-502WW 相比，下一代怎么改？"), Clarify);
  }
  for (const extra of ["北京区域", "低价款", "广东省", "自营仓", "，只要两门的", "，仅限岛内", "只分析银色款", "白色款",
    "的样本区", "，东岗，", "，某个新的组别，"]) {
    for (const prefix of ["只看平台电商", "在专业电商", "平台电商"]) {
      for (const prompt of ["容声505" + prefix + extra + "，与美菱502相比，下次迭代怎么改？",
        full.replace("专业电商", prefix) + extra]) {
        await assert.rejects(dispatch(prompt, new AbortController().signal, {read: () => assert.fail(prompt)}),
          Clarify, prompt);
      }
    }
  }
});

test("PI-02 never replaces a cutout with a body dimension or drops extra restrictions", async () => {
  for (const [phrase, axis, unit] of [["机身宽度上限为600毫米", "body_width", "mm"],
    ["整机厚度≤600MM", "body_depth", "mm"], ["机身深600厘米以内", "body_depth", "cm"]]) {
    const t = await ask(full + phrase + "，开门90°完整取出抽屉");
    assert.deepEqual(t.args.conditions, [{ metric: axis, maximum: "600", unit }, { metric: "drawer_removal_90" }]);
  }
  for (const suffix of ["柜位宽度不超过600mm", "机身深度至少60cm", "机身宽度≤0mm", "机身宽度600mm",
    "开门90°", "开门80°完整取抽屉", "机身宽度≤600mm或整机深度≤60cm", "只改制冰", "最近四周",
    "平台电商", "多加一款 AB-500X", "柜位净宽600", "机身宽度上限600mm左右", "价格带低于4000元"])
    await assert.rejects(ask(full + suffix), Clarify, suffix);
  await assert.rejects(ask("专业电商，容声505+Pro 与美菱502怎么改款？"), Clarify);
  await assert.rejects(ask("专业电商，容声505下一代怎么改？"), Clarify);
});

const comparisons = ["跟甲比，乙", "参考甲，乙", "对标甲，乙", "拿甲做对照，乙", "甲做对标款，乙",
  "以甲为对标，乙", "与甲相比，升级乙", "甲用作参考，乙是我品", "乙对标甲", "乙参考甲", "乙是我品，甲是竞品"];
const question = pair => "专业电商，" + pair + "下次迭代最应补什么？";

test("PI-02 binds the upgrade target independently of a leading benchmark and brand", async () => {
  const channel = "专业电商";
  for (const phrase of comparisons) {
    const short = question(phrase.replace("甲", "美菱502").replace("乙", "容声505"));
    const models = short.indexOf("美菱") < short.indexOf("容声") ? ["美菱502", "容声505"] : ["容声505", "美菱502"];
    const args = study.args({ prompt: short, models, channel, channels: [channel] });
    assert.deepEqual([args.own, args.competitor], ["容声505", "美菱502"], short);
    for (const branded of [true, false]) {
      const text = question(phrase.replace("甲", branded ? "美菱 XY-502WW" : "XY-502WW")
        .replace("乙", branded ? "容声 AB-505EX" : "AB-505EX"));
      const task = await ask(text);
      assert.deepEqual(task.args, { ...args, own: "AB-505EX", competitor: "XY-502WW" }, text);
    }
  }
});

test("PI-02 asks about conflicting role declarations before any read", async () => {
  const signal = new AbortController().signal;
  for (const pair of ["我品甲做对标款，乙", "参考甲，竞品乙", "跟我品甲比，乙", "甲做对照，乙也是竞品",
    "甲是我品，乙是现款", "对标甲，乙做对照", "我品甲和我品乙", "竞品甲和竞品乙", "甲不是我品，乙", "甲和乙都是我品，"]) {
    const text = question(pair.replace("甲", "美菱 XY-502WW").replace("乙", "容声 AB-505EX"));
    await assert.rejects(dispatch(text, signal, { read: () => assert.fail(text) }),
      e => e instanceof Clarify && e.question === "PI-02" && /我品.*竞品/.test(e.message), text);
  }
});

test("PI-02 keeps two selected roles, suffix, channel and original limit", async () => {
  const options = (brand, prefix) => ["A", "B"].map(s => ({
    sku: prefix + s, brand, model: prefix + s, version: "v1", category_code: "REFRIGERATOR",
  }));
  const choose = (field, opts) => ({ read: () => ({ status: "choose_model", field, options: opts }) });
  const signal = new AbortController().signal;
  const pairs = comparisons.map(phrase => phrase.replace("甲", " 美菱502 ").replace("乙", " 容声505 "));
  for (const pair of ["容声505与美菱502相比，", "跟美菱502比，容声505", "美菱502做对标款，容声505", ...pairs]) {
    const text = question(pair) + "机身宽度不超过60cm";
    const a = await dispatch(text, signal, choose("own", options("容声", "AB-505")));
    assert.equal(a.requested, "容声505", text);
    const next = text.replace(a.requested, a.models[1]);
    const b = await dispatch(next, signal, choose("competitor", options("美菱", "XY-502")), continueWith(a, a.models[1]));
    assert.equal(b.requested, "美菱502", text);
    const t = await plan(next.replace(b.requested, b.models[0]), undefined, continueWith(b, b.models[0]));
    assert.equal(t.question, "PI-02");
    assert.deepEqual(t.study.picks.map(p => [p.field, p.model]), [["own", "AB-505B"], ["competitor", "XY-502A"]]);
    assert.deepEqual(t.args, { own: "AB-505B", competitor: "XY-502A", lookup: "model", view: "iteration_plan",
      version: "v1", channel: "专业电商", conditions: [{ metric: "body_width", maximum: "60", unit: "cm" }] }, text);
  }
});
