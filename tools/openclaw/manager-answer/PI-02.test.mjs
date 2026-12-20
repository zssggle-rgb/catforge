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

test("PI-02 keeps two selected roles, suffix, channel and original limit", async () => {
  const options = (brand, prefix) => ["A", "B"].map(s => ({
    sku: prefix + s, brand, model: prefix + s, version: "v1", category_code: "REFRIGERATOR",
  }));
  const choose = (field, opts) => ({ read: () => ({ status: "choose_model", field, options: opts }) });
  const signal = new AbortController().signal;
  const text = "专业电商，" + initial + "机身宽度不超过60cm";
  const a = await dispatch(text, signal, choose("own", options("容声", "AB-505")));
  const next = text.replace(a.requested, a.models[1]);
  const b = await dispatch(next, signal, choose("competitor", options("美菱", "XY-502")), continueWith(a, a.models[1]));
  const t = await plan(next.replace(b.requested, b.models[0]), undefined, continueWith(b, b.models[0]));
  assert.equal(t.question, "PI-02");
  assert.deepEqual(t.args, { own: "AB-505B", competitor: "XY-502A", lookup: "model", view: "iteration_plan",
    version: "v1", channel: "专业电商", conditions: [{ metric: "body_width", maximum: "60", unit: "cm" }] });
});
