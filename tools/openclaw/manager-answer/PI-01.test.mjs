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
  assert.deepEqual((await ask("仅看专业电商，基础市场「厨房」，下款冰箱怎么定义？")).args,args);
  await assert.rejects(ask("专业电商，多门冰箱，对标容声505，下一款冰箱怎么定义？"),
    e => e instanceof Clarify && e.question === "PI-01" && /不能指定单款/.test(e.message));
  for (const text of ["怎么定义一款新产品？","下一款做什么？","要不要开发一款新品？","新品怎么规划？","新品定义书",
    "下款需要哪些核心规格？","下一个新品要不要做？","下一款先做哪个方向？","新品应该聚焦哪个客群？"]) {
    const item = await ask("平台电商，多门冰箱，" + text);
    assert.deepEqual(item.args,{...args, market:"多门冰箱", channel:"平台电商"}, text);
  }
  assert.throws(() => adapter.verify({}, {args}));
});

test("PI-01 preserves the requested planning week and asks for an unambiguous weekly code", async () => {
  for (const text of ["新品冰箱怎么规划？", "新款冰箱怎么规划？", "冰箱新品要不要立项？"]) {
    for (const [when, week] of [["26W03", "26W03"], ["业务周2026w03", "2026W03"]]) {
      const prompt = scoped + when + "，" + text;
      const task = await ask(prompt);
      assert.equal(task.question, "PI-01");
      assert.equal(task.prompt, prompt);
      assert.deepEqual(task.args, { category_code: "REFRIGERATOR", view: "new_product", market: "厨房",
        channel: "专业电商", weeks: 1, week });
      for (const other of ["美菱冰箱最近有没有新品？", "上新了吗？", "再查美菱502", "26W04"]) {
        for (const mixed of [prompt + other, other + "，" + prompt])
          await assert.rejects(ask(mixed), Clarify, mixed);
      }
    }
    for (const when of ["第3周", "第三周", "26W00", "26W54", "26W03和26W04", "26W03和第4周"])
      await assert.rejects(dispatch(scoped + when + "，" + text, signal,
        { read: assert.fail, classify: assert.fail, pick: assert.fail }),
      e => e instanceof Clarify && e.question === "PI-01" && /周码/.test(e.message), when);
  }
  assert.equal((await ask("美菱冰箱26W03最近有没有新品？")).question, "CR-02");
});

test("PI-01 keeps an open audience question separate from naming an existing audience", async () => {
  const prefix = "专业电商，基础市场「多门冰箱」，请定义一款新冰箱，";
  const ctx = { category:"REFRIGERATOR", models:[], channel:"专业电商", channels:["专业电商"] };
  const expected = (await ask(prefix + "怎么做？")).args;
  for (const tail of ["主要服务哪些人", "面向哪些人群", "服务哪些人群", "针对哪类人群", "目标客群是谁",
    "重点面向什么样的消费者", "应该主攻哪一类用户", "主要服务哪几类家庭", "为哪些人解决什么问题"]) {
    assert.deepEqual(adapter.args({...ctx,prompt:prefix + tail}),expected,tail);
    assert.deepEqual((await ask(prefix.replace("新冰箱","冰箱新品") + tail)).args,expected,tail);
  }
  for (const tail of ["主要服务两口之家","面向小厨房家庭","针对夜班护士","现有客群是谁","容声服务哪些人群",
    "品牌实际服务哪些家庭","我方已有产品服务谁","现款的目标客群是谁","面向什么人群，只看高端"])
    assert.throws(() => adapter.args({...ctx,prompt:prefix + tail}),Clarify,tail);
  assert.equal(adapter.match({...ctx,prompt:"冰箱的目标客群是谁？"}),0);
});

test("PI-01 separates a proposed audience from actual buyers before reading the graph", async () => {
  const design = "请定义一款新冰箱，目标客群是谁？";
  const prefix = "专业电商，基础市场「多门冰箱」，";
  for (const buyer of ["卖给实际购买者？","真实买家是谁？","已购家庭有哪些？","哪些人实际下单？","谁会买单？",
    "为什么买？","购买动机是什么？","真实用户为什么购买？"]) {
    for (const prompt of [prefix + design + buyer, prefix + buyer + design]) {
      const ctx = {prompt,models:[]};
      assert.equal(adapter.match(ctx),2,prompt);
      assert.throws(() => adapter.args(ctx), e => e instanceof Clarify && /实际购买者或购买动机/.test(e.message));
      await assert.rejects(dispatch(prompt,signal,{read:() => assert.fail(prompt), classify:() => assert.fail(prompt)}),
        e => e instanceof Clarify && (e.question === "PI-01" ? /实际购买者或购买动机/.test(e.message) :
          /买单|为什么买|购买动机|为什么购买/.test(buyer) && /产品定义/.test(e.message)),prompt);
    }
  }
  for (const prompt of ["新冰箱怎么购买","消费者为什么买新品","新款冰箱的购买动机是什么","下款冰箱值得买吗"])
    assert.equal(adapter.match({prompt, models:[]}),0,prompt);
});

test("PI-01 stops a named model in a design brief before classification or SKU lookup", async () => {
  const stop = () => assert.fail("no classifier, read or pick");
  for (const model of ["XA-305Z(E)","美菱502"])
    for (const verb of ["定义","设计","规划","开发"])
      for (const tail of ["目标客群是谁","目标人群是谁","服务谁","面向哪些人群","针对哪类人群","主要服务哪些人"]) {
        const question = "新冰箱怎么" + verb + "，" + tail + "？";
        for (const text of [question + model, model + "，" + question]) {
          const prompt = "专业电商，基础市场「多门冰箱」，" + text;
          await assert.rejects(dispatch(prompt,signal,{read:stop, classify:stop, pick:stop}),
            e => e instanceof Clarify && e.question === "PI-01" && /不能指定单款/.test(e.message),prompt);
        }
      }
  assert.equal((await ask("XA-305Z(E)目标客群是谁？")).question,"CI-04");
  assert.equal((await ask("专业电商，跟 XA-305Z(E) 比，AB-505EX 下一代怎么改？")).question,"PI-02");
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
