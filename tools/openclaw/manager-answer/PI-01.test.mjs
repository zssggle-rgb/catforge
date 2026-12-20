import assert from "node:assert/strict";
import test from "node:test";
import adapter from "./studies/PI-01.mjs";
import { plan, Clarify } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const ask = text => plan(text, () => assert.fail("unexpected classifier " + text));
const signal = new AbortController().signal;
const question = "下款冰箱应该优先定义什么产品？";
const scoped = "专业电商，基础市场「厨房」，";

test("PI-01 requests one market and channel before any read and preserves exact filters", async () => {
  for (const prompt of [question, "专业电商" + question, "多门冰箱下款怎么做？", "怎么定义一款新产品？"])
    await assert.rejects(dispatch(prompt, signal, {read: () => assert.fail(prompt)}),
      e => e instanceof Clarify && e.question === "PI-01" && /市场.*渠道/.test(e.message), prompt);
  const t = await ask(scoped + question);
  const args = { category_code:"REFRIGERATOR", view:"new_product", market:"厨房", channel:"专业电商", weeks:1 };
  assert.equal(t.question,"PI-01");
  assert.equal(t.tool,"get_product_value_map");
  assert.deepEqual(t.args,args);
  const query = scoped + "26W03，价带「高」，需求键task:b，" + question;
  assert.deepEqual((await ask(query)).args, {...args, week:"26W03", band:"高", need:"task:b"});
  assert.deepEqual((await ask("专业电商，基础市场厨房，给我出一份冰箱新品定义书")).args,args);
  for (const text of ["怎么定义一款新产品？","下一款做什么？","要不要开发一款新品？","新品怎么规划？","新品定义书",
    "下款需要哪些核心规格？","下一个新品要不要做？","下一款先做哪个方向？","新品应该聚焦哪个客群？"]) {
    const item = await ask("平台电商，多门冰箱，" + text);
    assert.deepEqual(item.args,{...args, market:"多门冰箱", channel:"平台电商"}, text);
  }
  assert.throws(() => adapter.verify({}, {args}));
});

test("PI-01 rejects unrepresentable scopes and leaves redesign, pricing and selling points alone", async () => {
  for (const extra of ["最近四周","另一个市场「客厅」","华南地区","京东","平台电商","检查旗舰店",
    "高价带","要低于4000元","26W02和26W03","26W00","指定品牌","只看小厨房","战场M2",
    "需求键task:b和需求键task:c","不含专业电商","价带「高」和价带「低」","上周"])
    await assert.rejects(dispatch(scoped + extra + "，" + question, signal, {read: () => assert.fail(extra)}), Clarify, extra);
  for (const prompt of ["冰箱当前产品布局怎么查","下款冰箱主卖点怎么调整","这款冰箱怎么改款",
    "冰箱新品定价怎么定","冰箱下一代机型要怎么升级","产品线如何布局","新品开发后销量如何",
    "新品怎么做宣传","冰箱新款怎么买","新品怎么写脚本","新品和老款会互相影响吗"])
    assert.equal(adapter.match({prompt,models:[]}),0,prompt);
  for (const [text,id] of [["专业电商，跟美菱502比，容声505下一代怎么改？","PI-02"],
    ["容声505主卖点怎么调？","CS-01"],["容声505短视频宣传方案怎么做？","CS-02"],
    ["给容声505写短视频脚本","CS-03"]]) assert.equal((await ask(text)).question,id);
});
