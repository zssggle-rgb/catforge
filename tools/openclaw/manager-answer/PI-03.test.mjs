import test from "node:test";
import assert from "node:assert/strict";
import {plan, Clarify} from "./task.mjs";
import {dispatch} from "./dispatch.mjs";
const {default:adapter} = await import("./studies/PI-03.mjs");

const channel="专业电商", category_code="REFRIGERATOR", question="PI-03";
const request={category_code,channel,view:"portfolio_plan",weeks:4};
const full={...request,market:"多门冰箱",brand:"甲牌"};
const signal=new AbortController().signal;
const context=prompt=>({prompt,question,channel,channels:[channel],category:category_code,models:[]});

test("PI-03 original asks for the missing channel, then retains brand, market and windows", async()=>{
  await assert.rejects(plan("容声冰箱哪些要补位，哪些要合并或保留？",assert.fail),
    e=>e instanceof Clarify && e.question===question && /渠道/.test(e.message));
  for(const [prompt,expected] of [
    ["容声冰箱专业电商哪些要补位，哪些要合并或保留？",{...request,brand:"容声"}],
    ["专业电商查下美的冰箱产品线怎么安排？",{...request,brand:"美的"}],
    ["甲牌多门冰箱专业电商最近四周哪些型号需要替换？",full],
    ["冰箱专业电商品牌「甲牌」，基础市场「多门冰箱」产品线怎样安排？",full],
    ["冰箱专业电商品牌「SAMPLE ONE」，怎么安排产品线？",{...request,brand:"SAMPLE ONE"}],
    ["容声冰箱专业电商产品线该撤哪款？",{...request,brand:"容声"}],
    ["冰箱专业电商，哪些型号负责主销、升级或补位，哪些应当合并或退出？",request],
    ["冰箱平台电商最近两周对比前两周，哪些型号需要合并？",{...request,channel:"平台电商",weeks:2}],
    ["冰箱专业电商截至26W50最近4周产品线如何安排？",{...request,week:"26W50"}],
    ["最近4周容声冰箱专业电商产品线怎么安排？",{...request,brand:"容声"}],
    ["最近四周容声冰箱专业电商，产品线怎么排，哪些款是主销，升级款有哪些？",{...request,brand:"容声"}],
    ["冰箱专业电商26W50对比26W49，哪些同档型号可以合并，哪些绝对不能撤？",
      {...request,week:"26W50",compare_week:"26W49",weeks:1}],
    ["冰箱专业电商26W50对比26W46，各四周，产品线怎么安排？",
      {...request,week:"26W50",compare_week:"26W46"}],
  ]){
    const job=await plan(prompt,assert.fail);
    assert.equal(job.question,question,prompt);
    assert.deepEqual(job.args,expected,prompt);
  }
  const prompt="容声冰箱专业电商，一个品类的产品线怎么安排？哪些客群、价位和价值战场需要覆盖？哪些型号负责主销、升级或补位，哪些应当合并或退出？";
  assert.equal(adapter.match(context(prompt)),2);
  assert.deepEqual(adapter.args(context(prompt)),{...request,brand:"容声"});
});

test("PI-03 leaves adjacent questions alone and refuses scope widening",()=>{
  for(const prompt of ["现在覆盖哪些需求？","哪款拖累销量？","下代这款怎么改？","定义一款新品",
    "竞品主销款布局在哪些价位？","哪些功能要保留？","如何合并两条渠道的销量？","撤回调价","新品定义有哪些？"]){
    assert.equal(adapter.match(context(prompt)),0,prompt);
  }
  for(const limit of ["美的和容声","品牌「甲牌」和品牌「乙牌」","去年","2026年","近0周","近十四周",
    "近四周对比前两周","26W54","26W50对比26W49各四周","26W46至26W50",
    "华东地区","京东自营店","五千元档","3000至低于4000","仅看对开门","排除甲牌","海尔某系列"]){
    const prompt="专业电商"+limit+"冰箱产品线如何安排？";
    assert.throws(()=>adapter.args(context(prompt)),Clarify,prompt);
  }
  const query=context("专业电商平台电商容声冰箱产品线如何安排？");
  assert.throws(()=>adapter.args({...query,channels:[channel,"平台电商"]}),Clarify);
});

function named(joint){
  const clause=joint?"一起撤下甲牌 XA-305Z(E) 和 XB-400X":"撤下 XA-305Z(E)";
  const ctx=context("甲牌多门冰箱专业电商，"+clause+"，会丢掉哪些覆盖？");
  const roster=["XA-305Z(E)","XB-400X","CC-901"].map((model,i)=>({sku:"sku-"+i,model,brand:"甲牌",market:"多门冰箱"}));
  const members=roster.slice(0,joint?2:1).map(m=>({...m,requested:m.model,role:"own"}));
  const scope={category_code,project_id:"p",instance:"i",source_id:"s",snapshot:"graph",fact_manifest_hash:"edition"};
  const weeks=["26W47","26W48","26W49","26W50"],version="v1";
  const auth={question,version,scope,weekly_version:"w",prompt:ctx.prompt,roster,members,weeks,
    windows:{current:weeks,previous:[]},request:{...full,version}};
  if(joint) auth.request.portfolio_trial={remove_skus:["sku-1","sku-0"]};
  else auth.remove_skus=["sku-0"];
  return {...ctx,participants:auth,models:members.map(m=>m.model)};
}

test("PI-03 normal chat has no authority to simulate withdrawal or pick a product",async()=>{
  for(const prompt of [named(false).prompt,named(true).prompt,"甲牌冰箱专业电商，撤下甲牌305，会丢掉哪些覆盖？",
    "甲牌冰箱专业电商，单撤 XA-305Z(E)，会缺哪些覆盖？"]){
    let calls=0;
    await assert.rejects(dispatch(prompt,signal,{read:()=>calls++,pick:assert.fail,classify:assert.fail}),Clarify);
    assert.equal(calls,0);
  }
});

test("PI-03 distinguishes a withdrawn product from a withdrawn campaign resource",()=>{
  for(const verb of ["撤掉","撤下","移除","下架","停卖"]){
    for(const asset of ["展机","这台展机","样机","素材许可","页面位","安装图","直播间","档期"]){
      for(const prompt of ["容声505宣传方案怎么做，有同款展机和素材许可，但已"+verb+asset,
        "甲牌 XA-305Z(E) 的"+asset+"已"+verb,"有同款展机的容声505宣传方案怎么做，但已"+verb]){
        assert.equal(adapter.match({prompt,models:[prompt.includes("505")?"容声505":"XA-305Z(E)"]}),0,prompt);
      }
    }
    for(const action of [verb+"甲牌 XA-305Z(E)","XA-305Z(E)"+verb+"后"]){
      const prompt="甲牌冰箱专业电商，"+action+"，会丢掉哪些覆盖？";
      assert.equal(adapter.match({prompt,models:["XA-305Z(E)"]}),2,prompt);
    }
  }
});

test("PI-03 single is a row selection, simultaneous withdrawal is one correlated request",()=>{
  for(const joint of [false,true]){
    const ctx=named(joint);
    const {version,...args}=ctx.participants.request;
    assert.deepEqual(adapter.args(ctx),args);
    for(const edit of [
      c=>c.participants.members[0].role="competitor",
      c=>c.participants.members[0].model="XA-305Z",
      c=>c.participants.roster.shift(),
      c=>c.participants.request.channel="平台电商",
      c=>c.participants.request.market="单门冰箱",
      c=>c.participants.request.brand="乙牌",
      c=>c.prompt=c.prompt.replace("甲牌多门","乙牌多门"),
      c=>c.prompt=c.prompt.replace("撤下","不撤下"),
      c=>c.prompt=c.prompt.replace("撤下","实际下架"),
      c=>c.prompt=c.prompt.replace("撤下","上周撤下"),
      c=>c.prompt=c.prompt.replace("撤下","近三周撤下"),
      c=>c.prompt=c.prompt.replace("XA-305Z(E)","XA-305Z(E)+"),
      c=>c.prompt+="，换成 DD-902",
    ]){
      const wrong=named(joint);
      edit(wrong);
      assert.throws(()=>adapter.args(wrong),edit.toString());
    }
  }
  for(const modifier of ["","分别","依次","不要一起","取消一起"]){
    const ctx=named(true);
    ctx.prompt=ctx.prompt.replace("一起",modifier);
    assert.throws(()=>adapter.args(ctx),Clarify);
  }
});
