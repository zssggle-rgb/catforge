import assert from "node:assert/strict";
import test from "node:test";
import { plan, Clarify } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import { hasStudyIntent } from "./study.mjs";
import { validateTrial } from "./studies/PS-03-verify.mjs";
const {default: adapter} = await import("./studies/PS-03.mjs");

const original = "容声冰箱的价格体系有没有重叠和倒挂？";
const category = "REFRIGERATOR", channel = "专业电商", compare_channel = "平台电商";
const query = {category_code: category, view: "pricing_ladder", weeks: 1, channel};
const route = q => plan(q, () => assert.fail("unrouted " + q));

test("PS-03 original, brand, direction, scope, and implied latest single week", async () => {
  assert.ok(hasStudyIntent(original));
  await assert.rejects(route(original), e => e instanceof Clarify && e.question === "PS-03" && /渠道/u.test(e.message));
  for (const [q, scope] of [
    ["容声冰箱专业电商的价格体系有没有重叠和倒挂？", {brand: "容声"}],
    ["美的冰箱以专业电商为基准，对照平台电商，价序反转了吗？", {brand: "美的", compare_channel}],
    ["冰箱对照专业电商，基准渠道是平台电商，价序反转了吗？", {channel: compare_channel, compare_channel: channel}],
    ["专业电商，冰箱的常规价和活动价如何衔接？", {}],
    ["冰箱专业电商，同门价格会不会倒挂？", {}],
    ["冰箱专业电商 26W50 价格梯度", {week: "26W50"}],
    ["冰箱专业电商品牌「样牌」价格体系如何？", {brand: "样牌"}],
    ["冰箱专业电商不同系列价格档位怎么划？", {}],
    ["冰箱专业电商两个系列价格区间重叠吗？", {}],
    ["冰箱专业电商，哪些系列价带相接？", {}],
    ["冰箱专业电商价格体系中有哪几款值得留出价差？", {}],
    ["冰箱专业电商相邻型号价差值得保留吗？", {}],
  ]) {
    const task = await route(q);
    assert.equal(task.question, "PS-03", q);
    assert.equal(task.tool, "get_market_size");
    assert.deepEqual(task.args, {...query, ...scope}, q);
  }
});

test("PS-03 channel-first verbs stay outside the brand, exclusions never trigger a read", async () => {
  const allowed = ["检查", "核查", "我想知道", "查下", "看下", "麻烦", "请帮我核查", "请查询", "查询",
    "请", "帮我", "分析", "核对", "查", "看", "请问", "看看", "查一下", "看一下", "查看", "麻烦请帮我"];
  const blocked = ["除", "不是", "不查", "别查", "可能是", "忽略", "不确定是不是", "排除"];
  for (const ch of [channel, compare_channel]) {
    for (const brand of ["容声", "美菱", "海尔"]) {
      const prompt = lead => ch + lead + brand + "冰箱的价格体系有没有重叠和倒挂？";
      for (const verb of allowed) {
        const task = await route(prompt(verb));
        assert.deepEqual(task.args, {...query, channel:ch, brand}, prompt(verb));
      }
      for (const negation of blocked) {
        const q = prompt(negation);
        await assert.rejects(dispatch(q, new AbortController().signal, {read(){assert.fail(q);}}), Clarify, q);
      }
    }
    for (const [prefix, scope] of [["请帮我核查", {}], ["查询全体本品", {}],
      ["检查美的", {brand:"美的"}], ["先查先锋", {brand:"先锋"}], ["核查品牌「查询样牌」", {brand:"查询样牌"}],
      ["查下品牌「非凡」", {brand:"非凡"}]]) {
      const q = ch + prefix + "冰箱价格体系";
      assert.deepEqual((await route(q)).args, {...query, channel:ch, ...scope}, q);
    }
  }
});

test("PS-03 refuses unconfirmed terms or narrower requests before a business read", async () => {
  for (const q of ["冰箱专业电商和平台电商的价格体系", "冰箱以专业电商为基准，对照专业电商和平台电商的价格体系",
    "冰箱最近四周专业电商价格体系", "冰箱上周专业电商价格体系", "冰箱专业电商 26W54 价格体系",
    "冰箱专业电商多门价格体系", "冰箱专业电商上海价格体系", "冰箱专业电商5000元以上价格体系",
    "冰箱专业电商某旗舰店价格体系", "专业电商天猫旗舰店冰箱价格体系", "冰箱专业电商平台券试算价格体系",
    "冰箱专业电商 XY-505A 价格梯度", "冰箱专业电商容声 505 升价格体系", "彩电专业电商价格体系",
    "专业电商冰箱，活动价是否倒挂？", "冰箱专业电商同门促销后价格反转了吗？",
    "冰箱以专业电商为基准，专业电商为对照，平台电商的价格梯度",
    "专业电商冰箱价格体系，试算活动价能否叠加？", "专业电商冰箱价格体系，排除低档"]) {
    await assert.rejects(dispatch(q, new AbortController().signal, {read() {assert.fail(q);}}), Clarify, q);
  }
  for (const q of ["冰箱卖多少钱？", "XY-505A 降价5%要多卖多少台才能保额？", "冰箱哪几款适合促销选款？",
    "同档本品定位重叠吗？", "冰箱最近四周同门历史价差", "冰箱产品价值「价格梯度」覆盖多少产品？",
    "冰箱基础市场「价格体系」有多少台？"]) assert.equal(adapter.match({prompt:q}), 0, q);
});

function context() {
  const models = ["XY-505A", "XY-600B"], brand = "样牌";
  const members = models.map((model, i) => ({model, brand, requested:model, role:"own", sku:i ? "B" : "A"}));
  const common = {brand, channel, can_stack:null, source:{kind:"hypothesis"},
    valid_from:"2026-12-21", valid_until:"2026-12-28"};
  const items = [{...common, role:"upper", sku:"A", model:models[0], basis_cny:"3199", candidate_cny:"2969"},
    {...common, role:"lower", sku:"B", model:models[1], basis_cny:"2999", candidate_cny:"2899"}];
  const request = {...query, brand, pricing_trial:{items}, version:"graph"};
  const scope = {category_code:category, snapshot:"snap", instance:"inst", source_id:"s", project_id:"p",
    fact_manifest_hash:"a".repeat(64)};
  return {prompt:"样牌冰箱在专业电商，按已确认方案试算同门 XY-505A 和 XY-600B 的价格梯度会不会倒挂？",
    models, category, channels:[channel], channel, question:"PS-03",
    participants:{version:"graph", weekly_version:"weekly", request, members, scope, question:"PS-03"}};
}

test("PS-03 keeps the independent confirmed trial and observes only with a matching request", () => {
  const ctx = context(), copy = structuredClone(ctx);
  const {version, ...args} = ctx.participants.request;
  assert.deepEqual(adapter.args(ctx), args);
  assert.deepEqual(adapter.args({...ctx, prompt:"样牌冰箱专业电商 XY-505A 和 XY-600B 活动后价序会倒挂吗"}), args);
  assert.deepEqual(ctx, copy);
  const named = "样牌冰箱专业电商试算高档 XY-505A 原价3199元到手价2969元和低档 XY-600B 到手价2899元的价格梯度";
  assert.deepEqual(adapter.args({...ctx, prompt:named}), args);
  const plain = ctx.prompt.replace("按已确认方案试算", "");
  for (const prompt of [plain, ctx.prompt.replace("样牌", "别牌"), ctx.prompt.replace("试算", "不试算"),
    ctx.prompt.replace("同门", "同门另加100元券"), ctx.prompt.replace("专业电商", "专业电商某店"),
    named.replace("高档", "低档"), named.replace("3199", "3000"), named.replace("2969", "2899"),
    named.replace("2899", "2969"), named.replace("XY-505A", "XY-505B"), named + "撤回"]) {
    assert.throws(() => adapter.args({...ctx, prompt}), Error, prompt);
  }
  assert.throws(() => adapter.args({...ctx, participants:undefined}), Clarify);
  delete ctx.participants.request.pricing_trial;
  assert.throws(() => adapter.args(ctx), Clarify);
  assert.deepEqual(adapter.args({...ctx, prompt:plain}), {...query,brand:"样牌"});
  ctx.participants.members[0].role = "competitor";
  assert.throws(() => adapter.args({...ctx, prompt:plain}), Clarify);
});

test("PS-03 verifies base direction separately from final price and rejects conflicting discounts", () => {
  const ctx = context();
  const [a,b] = ctx.participants.request.pricing_trial.items;
  for (const extra of [{basis_cny:"2999"}, {basis_cny:"2899"}, {valid_from:"2026-12-22"},
    {source:{kind:"PS-01",analysis_id:"stale"}}]) {
    assert.throws(() => validateTrial({items:[b,{...a,...extra}]}), Clarify);
  }
  delete a.candidate_cny;
  a.discounts = [{condition:"平台券",value:"80",kind:"amount"},{condition:"商家减免",value:"0.05",kind:"reduction"}];
  for (const value of [null,false]) {
    a.can_stack = value;
    assert.throws(() => adapter.args(ctx));
  }
  a.can_stack = true;
  assert.deepEqual(adapter.args(ctx).pricing_trial.items[0], a);
  a.discounts[0].value = "3199";
  assert.throws(() => adapter.args(ctx), Clarify);
});
