import assert from "node:assert/strict";
import test from "node:test";
import {plan, Clarify} from "./task.mjs";
import {dispatch} from "./dispatch.mjs";
import {verifyParticipants} from "./study-participants.mjs";
const {default:adapter} = await import("./studies/PS-02.mjs");

const category = "REFRIGERATOR", channel = "专业电商", question = "PS-02", version = "graph";
const common = {category_code:category, channel, view:"promotion_plan", weeks:4, version};
const scope = {category_code:category, snapshot:"s", instance:"i", project_id:"p", source_id:"f", fact_manifest_hash:"a".repeat(64)};
const weeks = ["26W47", "26W48", "26W49", "26W50"];
const prompt = "甲牌冰箱专业电商做促销，目标冲量，选哪几款？";
const names = ["XA-305Z(E)", "XB-400X", "XY-900Z"];
const roster = names.map((model,i) => ({brand:"甲牌",model,sku:"sku-"+i}));
const trial = "甲牌冰箱专业电商 XY-900Z、XA-305Z(E) 参加，XB-400X 作对照，试算两周促销";
function context(picking, single=false) {
  const members = picking ? [] : roster.slice(0,single ? 2 : 3).map(m => ({...m,role:"own",requested:m.model}));
  const items = members.filter(m => m !== members[1]).map(m => ({sku:m.sku, sibling:"sku-1",
    page_price_cny:"130", regular_hand_price_cny:"100", can_stack:true, discounts:[
      {mechanism:"shop_coupon",amount_cny:"10",seller_cny:"8",brand_cny:"2"},
      {mechanism:"platform_coupon",amount_cny:"5",seller_cny:"0",platform_cny:"5"}]}));
  const request = {...common,...(picking ? {promotion_selection:{brand:"甲牌",objective:"volume"}} :
    {promotion_brief:{items,objective:"volume",duration_weeks:2,seller_budget_cny:"0"}})};
  return {category, channel, channels:[channel], question, models:members.map(m=>m.model),
    prompt:picking ? prompt : single ? trial.replace("XY-900Z、","") : trial,
    participants:{scope,version,weekly_version:"weekly",question,request,weeks,roster,members}};
}

test("PS-02 original question and missing grant clarify without querying or guessing a trial", async () => {
  const original = "容声冰箱做促销选哪几款，补贴由谁承担？";
  await assert.rejects(plan(original,assert.fail),e=>e instanceof Clarify && e.question===question && /渠道|目标/u.test(e.message));
  for (const q of [original,prompt,trial,prompt.replace("目标冲量，",""),"甲牌冰箱专业电商发券，谁承担补贴？"]) {
    await assert.rejects(dispatch(q,new AbortController().signal,{read(){assert.fail(q);}}), Clarify,q);
  }
  for (const q of ["XY-505A 降5%要多卖几台才能保额？","冰箱近四周店铺最低价",
    "甲牌冰箱上次活动补贴谁承担？","同门促销后价格倒挂吗？","甲牌促销效果复盘",
    "冰箱基础市场「促销补贴谁承担」近四周多少台？"]) assert.equal(adapter.match({prompt:q}),0,q);
});

test("selection binds one explicit business objective and never widens a filtered request", () => {
  for (const [name,objective] of [["冲量","volume"],["清库存","inventory"],["获客","traffic"]]) {
    const ctx = context(true);
    ctx.prompt = prompt.replace("冲量",name) + "补贴由谁承担？";
    ctx.participants.request.promotion_selection.objective=objective;
    assert.equal(adapter.match(ctx),2);
    assert.deepEqual({...adapter.args(ctx),version},ctx.participants.request);
  }
  const ctx = context(true);
  for (const q of [prompt.replace("甲牌","乙牌"),prompt+"改成获客",prompt.replace("冲量",""),
    prompt.replace("冲量","清库存"),prompt+"不要选款",prompt+"京东自营店",prompt+"3000元以上",
    prompt+"上周",prompt+"排除XY-900Z",prompt+"按渠道",prompt+"另加补贴"]) {
    assert.throws(()=>adapter.args({...ctx,prompt:q}),Clarify,q);
  }
  ctx.participants.roster=[];
  assert.throws(()=>adapter.args(ctx),Clarify);
});

test("trial checks each named participant, shared control, duration and zero budget against the grant", () => {
  const ctx = context(false);
  const copy = structuredClone(ctx);
  assert.equal(adapter.match(ctx),2);
  assert.deepEqual({...adapter.args(ctx),version},ctx.participants.request);
  assert.deepEqual(ctx,copy);
  assert.deepEqual({...adapter.args({...ctx,prompt:trial+"，目标冲量，商家预算0元"}),version},ctx.participants.request);
  for (const q of [trial+"，预算1元",trial+"，目标获客",trial.replace("两周","三周"),trial.replace("两周",""),
    trial.replace("XY-900Z、",""),trial.replace("XY-900Z","XY-900Z(A)"),trial.replace("XA-305Z(E)","XA-305Z"),
    trial.replace("XY-900Z","XB-400X").replace("XB-400X 作","XY-900Z 作"),trial.replace("参加","不参加"),
    trial.replace("甲牌","乙牌"),trial+"另加5元",trial+"撤销",trial+"，之前三周",trial+"仅看直营店",
    trial.replace("XY-900Z、","XY-900Z参加，")]) {
    assert.throws(()=>adapter.args({...ctx,prompt:q}),Clarify,q);
  }
  const [a,b] = ctx.participants.request.promotion_brief.items;
  b.sibling=a.sku;
  ctx.prompt=trial.replace("XY-900Z、","XY-900Z参加，XA-305Z(E)作对照，");
  assert.deepEqual({...adapter.args(ctx),version},ctx.participants.request);
  assert.throws(()=>adapter.args({...ctx,prompt:trial}),Clarify);
});

test("a single explicit offer binds each price and the stacking decision, funding cannot exceed face value", () => {
  const ctx = context(false,true);
  ctx.prompt+="，标价130元，常规到手价100元，店铺券10元，平台券5元，可叠加";
  assert.deepEqual({...adapter.args(ctx),version},ctx.participants.request);
  for (const q of [ctx.prompt.replace("100元","90元"),ctx.prompt.replace("可叠加","不可叠加"),
    ctx.prompt.replace("店铺券10元，平台券5元","平台券10元，店铺券5元"),ctx.prompt+"，商家承担0元"]) {
    assert.throws(()=>adapter.args({...ctx,prompt:q}),Clarify,q);
  }
  const [d] = ctx.participants.request.promotion_brief.items[0].discounts;
  for (const changes of [{other_cny:"0.01"},{brand_cny:false},{platform_cny:"-1"},{other_cny:"0.001"}]) {
    const copy = structuredClone(ctx);
    Object.assign(copy.participants.request.promotion_brief.items[0].discounts[0],changes);
    assert.throws(()=>adapter.args(copy), /participants/u);
  }
  d.brand_cny=null;
  d.other_cny="2";
  assert.deepEqual({...adapter.args(ctx),version},ctx.participants.request);
});

test("promotion_review cannot be returned on selection or with a switched trial role", () => {
  for (const picking of [true,false]) {
    const ctx=context(picking), args=ctx.participants.request;
    const task={question,models:ctx.models,args,tool:"get_market_size",study:{ctx}};
    const header={question_id:question,channel,scope,version,weekly_edition:{weeks,version:"weekly"}};
    const promotion_review={version,method_version:"1.0",channel,weekly_version:"weekly",items:[{sku:"sku-1"}]};
    const data={version,promotion_review,...(picking ? {promotion_selection:header} : {promotion_plan:header})};
    assert.throws(()=>verifyParticipants(task,data),/participants/u);
    data.promotion_review.items={};
    assert.throws(()=>verifyParticipants(task,data),/participants/u);
  }
});
