import assert from "node:assert/strict";
import test from "node:test";
import { continueWith, dispatch } from "./dispatch.mjs";
import { Clarify, plan } from "./task.mjs";
import { hasStudyIntent } from "./study.mjs";

const question = "针对同一项消费需求，已有产品能否解决？应调整卖点、迭代现款还是补一款新品？";
const signal = new AbortController().signal;
const ask = prompt => plan(prompt, assert.fail);
const unexpected = () => assert.fail("unexpected classification, read or pick");
const stop = prompt => dispatch(prompt,signal,{read:unexpected,classify:unexpected,pick:unexpected});

test("wave 6 asks for the task and current product, never requires a challenger to start", async () => {
  for (const prompt of [question, "应调整卖点、迭代现款还是补一款新品？", "小厨房齐平嵌装，" + question]) {
    assert.equal(hasStudyIntent(prompt),true);
    await assert.rejects(stop(prompt),e=>e instanceof Clarify && e.question==="CS-01" && /型号/.test(e.message));
  }
  await assert.rejects(stop("容声505，"+question),e=>e instanceof Clarify && /任务/.test(e.message));
  const t = await ask("专业电商，容声505针对小厨房齐平嵌装，"+question);
  assert.equal(t.question,"CS-01");
  assert.deepEqual(t.args.message_focus.topics,["小厨房","嵌入"]);
  assert.equal(t.args.channel,"专业电商");
  assert.ok(t.args.need_choice && !t.args.competitor);
  const kitchen = await ask("小厨房家庭想让冰箱和橱柜齐平，容声505，"+question);
  assert.deepEqual(kitchen.args.message_focus.terms,["小厨房","橱柜齐平"]);
  for(const sku of ["容声505","美菱502","XY-506X"]) {
    const t = await ask(sku+"解决串味，应该改产品、补产品还是换一种讲法？");
    assert.equal(t.args.sku,sku);
    assert.deepEqual(t.args.message_focus.topics,["串味"]);
  }
  const opening = (await ask("容声505针对小厨房，柜位净宽70cm，"+question)).args;
  assert.deepEqual(opening.need_choice.opening,{axis:"宽",value:"70",unit:"cm"});
  assert.equal(opening.conditions,undefined);
});

test("wave 6 preserves narrow scope and disallows implicit trials", async () => {
  const prefix = "冰箱，专业电商，基础市场「厨房」，品牌「样牌」全线，需求键task:b，";
  const answer = await ask(prefix+"截至26W08最近四周，价带「高」，"+question);
  assert.equal(answer.question,"PI-03");
  assert.deepEqual(answer.args,{category_code:"REFRIGERATOR",view:"portfolio_plan",brand:"样牌",market:"厨房",
    channel:"专业电商",weeks:4,week:"26W08",line_need:"task:b",line_band:"高"});
  for(const extra of ["试算移除两款","Q1","平台电商","华南区","品牌「另牌」","需求键task:c","上周","排除一款","只看母婴家庭"])
    await assert.rejects(stop(prefix+extra+question),Clarify,extra);
  for(const extra of ["机身宽60cm","柜位深一米","不考虑小厨房","只查华南地区","竞品美菱502、竞品容声505",
    "专业电商和平台电商","目标家庭是露营用户","Q1和Q2","开门能拉出抽屉","取屉","酒店用户","日均耗电不超过1度"])
    await assert.rejects(stop("容声505，面向小厨房，"+extra+"，"+question),Clarify,extra);
});

test("wave 6 binds only channels outside the market, brand and tier, also in a nested request", async () => {
  for (const subject of ["品牌「样牌」全线，需求键task:b","XY-505A，Q1"]) {
    const q = "冰箱，基础市场「专业电商专属冰箱」，"+subject+"，"+question;
    for (const prompt of [q, "专业电商、平台电商，"+q, "专业电商，"+q.replace("专业电商专属冰箱","专业电商"),
      q.replace("专业电商专属冰箱","厨房").replace(subject,"品牌「专业电商样牌」全线，需求键task:b"),
      q.replace("专业电商专属冰箱","厨房")+"，价带「专业电商专属」"])
      await assert.rejects(stop(prompt),Clarify,prompt);
    for (const channel of ["平台电商","专业电商"]) {
      const t = await ask(channel+"，"+q);
      assert.equal(t.args.channel,channel);
      assert.deepEqual(t.conditions.channels,[channel]);
      assert.equal((t.args.need_choice ?? t.args).market,"专业电商专属冰箱");
    }
  }
});

test("wave 6 asks about channel lists before reading either market scope", async () => {
  for (const subject of ["品牌「样牌」全线，需求键task:b","XY-505A，Q1"]) {
    const request = name => "冰箱，专业电商，基础市场「"+name+"」，"+subject+"，"+question;
    for (const name of ["专业电商、平台电商","专业 电商","专业电商和平台电商","平台电商 / 专业电商",
      "专业电商或者平台电商","平台电商以及专业电商"]) {
      for (const prompt of [request(name),request("厨房")+"，价带「"+name+"」",
        request("厨房").replace("品牌「样牌」","")+"，品牌「"+name+"」"])
        await assert.rejects(stop(prompt),e=>e instanceof Clarify && /完整登记名/.test(e.message),prompt);
    }
    const market = "专业 电商、平台电商专属冰箱";
    const t = await ask(request(market));
    assert.equal((t.args.need_choice ?? t.args).market,market);
    assert.deepEqual(t.conditions.channels,["专业电商"]);
  }
});

test("wave 6 keeps explicit weeks distinct from spans and from model or market codes", async () => {
  for (const subject of ["品牌「样牌」全线，需求键task:b","XY-526W03A，Q1"]) {
    const q = "冰箱，专业电商，基础市场「厨房26W05」，"+subject+"，"+question;
    for (const period of ["第3周","第３周","第三周","W03","26W03和最新"])
      await assert.rejects(stop(period+"，"+q),e=>e instanceof Clarify && /年份/.test(e.message),period);
    for (const [term,weeks,week] of [["最近三周",3],["26W03",1,"26W03"],["截至26W08最近四周",4,"26W08"]]) {
      const {args} = await ask(term+"，"+q);
      const choice = args.need_choice ?? args;
      assert.equal(choice.market,"厨房26W05");
      assert.equal(choice.weeks,weeks);
      assert.equal(choice.week,week);
      if (args.need_choice) assert.equal(args.sku,"XY-526W03A");
    }
  }
  const {args} = await ask("冰箱，XY-526W03A，Q1，"+question);
  assert.equal(args.need_choice.week,undefined);
});

test("wave 6 retains ownership and scope through both model picks", async () => {
  const choose = (field,brand,prefix) => ({read:()=>({status:"choose_model",field,options:["A","B"].map(s=>({
    brand,model:prefix+s,sku:prefix+s,category_code:"REFRIGERATOR",version:"v1"}))})});
  const text = "美菱502做对标款，容声505小厨房，专业电商，机身宽度不超过60cm，"+question;
  const first = await dispatch(text,signal,choose("competitor","美菱","XY-502"));
  const next = text.replace(first.requested,first.models[1]);
  const second = await dispatch(next,signal,choose("sku","容声","AB-505"),continueWith(first,first.models[1]));
  const selected = next.replace(second.requested,second.models[0]);
  const resume = continueWith(second,second.models[0]);
  const t = await plan(selected,assert.fail,resume);
  assert.equal(t.args.sku,"AB-505A");
  assert.equal(t.args.competitor,"XY-502B");
  assert.equal(t.args.version,"v1");
  assert.equal(t.args.conditions[0].maximum,"60");
  for (const [before,after] of [["专业电商","平台电商"],["60cm","59cm"],["小厨房","串味"]])
    await assert.rejects(plan(selected.replace(before,after),assert.fail,resume),Clarify);
});

test("wave 6 separates the choice from marketing while retaining all licence qualifiers", async () => {
  for (const prefix of ["冰箱，",""]) for (const request of ["另写短视频脚本","写短视频脚本","宣传方案怎么做"]) {
    const q = prefix+"XY-505A，Q1，"+question+request+"，目标是完成比较，短视频可用，有同款样机和素材许可";
    const choice = (await ask(q)).args.need_choice;
    assert.deepEqual(choice.campaign.channels[0].resources,["同款样机","素材许可"]);
    assert.equal(!!choice.script,request.includes("脚本"));
    await assert.rejects(stop(q.replace("素材许可","专业电商素材许可")),Clarify);
    for (const extra of ["，但许可仅限内审","，权属未知","，仅用于直播","，尚未获批","，但用途改为门店"])
      await assert.rejects(stop(q+extra),Clarify,extra);
  }
});

test("wave 6 keeps channel corrections distinct from the sales channel and asset grants", async () => {
  for (const request of ["另写短视频脚本","宣传方案怎么做"]) {
    const q = "冰箱，专业电商，XY-505A，Q1，"+question+request+"，目标是完成比较，短视频可用，";
    const assets = "，有同款样机和素材许可";
    for (const [change,status] of [["已撤回","unavailable"],["已失效","unavailable"],
      ["待确认","unknown"],["还未确认","unknown"]]) {
      const {args} = await ask(q+change+assets);
      assert.equal(args.channel,"专业电商");
      const [medium] = args.need_choice.campaign.channels;
      assert.equal(medium.channel,"short_video");
      assert.equal(medium.availability,status);
      assert.deepEqual(medium.resources,["同款样机","素材许可"]);
      await assert.rejects(stop(q+change+"，短视频可用"+assets),
        e=>e instanceof Clarify && /短视频.*能否使用/.test(e.message),change);
    }
  }
});

test("wave 6 carries script permission withdrawal, regular questions keep their native research", async () => {
  const q = "冰箱，XY-505A，Q1，"+question+"另写短视频脚本，目标是完成比较，短视频可用，有同款样机和素材许可";
  const available = (await ask(q)).args.need_choice;
  const removed = (await ask(q+"，但许可已撤回")).args.need_choice;
  assert.deepEqual(available.campaign.channels[0].resources,["同款样机","素材许可"]);
  assert.deepEqual(removed.campaign.channels[0].withdrawn,["素材许可"]);
  assert.equal(removed.script.channel,"short_video");
  for (const extra of ["，只用西南门店素材","，素材许可或者样机待定","，但不允许实拍","，撤下后拍摄效果"])
    await assert.rejects(stop(q+extra),Clarify,extra);
  for (const [prompt,id] of [["容声505面对小厨房，首要卖点是什么？","CS-01"],["容声505主卖点是什么？","PR-05"],
    ["容声505面对母婴家庭，首要卖点是什么？","CS-01"],["容声505首要卖点是什么？","PR-05"],
    ["容声505主卖点怎么调？","CS-01"],["给容声505写短视频脚本","CS-03"],["容声505短视频宣传方案怎么做？","CS-02"],
    ["专业电商，跟美菱502比，容声505下一代怎么改？","PI-02"],["专业电商，多门冰箱新品怎么定义？","PI-01"],
    ["专业电商，容声冰箱哪些要补位，哪些要合并或保留？","PI-03"]])
    assert.equal((await ask(prompt)).question,id,prompt);
});
