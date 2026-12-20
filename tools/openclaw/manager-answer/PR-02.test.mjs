import assert from "node:assert/strict";
import test from "node:test";
import adapter from "./studies/PR-02.mjs";
import { Clarify, plan } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";

const original = "容声冰箱和美菱冰箱相比，哪些能力更突出？";
const route = s => plan(s, () => assert.fail("unrouted " + s));
const base = {brand:"容声",category_code:"REFRIGERATOR",view:"capabilities",capability_insights:true,channel:"专业电商"};
const pair = {...base, compare_brand:"美菱"};

test("brand order and single-brand full cohorts stay distinct in the installed planner", async () => {
  await assert.rejects(route(original), /渠道/u);
  for (const s of [original+"专业电商", "专业电商容声和美菱冰箱谁更强？", "冰箱专业电商容声和美菱相比，哪些能力更突出？",
    "容声冰箱在专业电商跟美菱冰箱比，哪些能力更突出？", "专业电商容声冰箱与美菱相比，有哪些产品优势和短板？"]) {
    const task = await route(s);
    assert.equal(task.question,"PR-02");
    assert.equal(task.tool,"get_product_value_map");
    assert.deepEqual(task.args,pair,s);
  }
  assert.deepEqual((await route("美的冰箱在平台电商和容声比，哪些能力更突出？")).args,
    {...base,brand:"美的",compare_brand:"容声",channel:"平台电商"});
  for (const s of ["容声冰箱与同类产品相比，哪些能力在多个系列都领先？哪些只集中在少数旗舰款？专业电商",
    "专业电商容声冰箱有哪些优势和短板？", "容声冰箱在专业电商的产品能力如何？"]) {
    assert.deepEqual((await route(s)).args,base,s);
  }
});

test("explicit limits, axes, drawer and configuration reach the MCP request", async () => {
  for (const [s,limit] of [["机身宽度最多600mm",{metric:"body_width",maximum:"600",unit:"mm"}],
    ["整机深度不超过60厘米",{metric:"body_depth",maximum:"60",unit:"cm"}],
    ["机身厚度上限为60.2 cm",{metric:"body_depth",maximum:"60.2",unit:"cm"}],
    ["开门90°完整取出抽屉",{metric:"drawer_removal_90"}]]) {
    const text = "专业电商容声冰箱和美菱冰箱，"+s+"谁更强？";
    assert.deepEqual((await route(text)).args,{...pair,conditions:[limit]},text);
  }
  assert.deepEqual((await route("冰箱专业电商容声品牌和美菱品牌，制冷方式哪家强？")).args,
    {...pair,configuration:"refrigeration"});
  assert.deepEqual((await route("专业电商容声冰箱和美菱冰箱，机身宽度不超过600毫米、开门90°能完整取出抽屉，谁更强？")).args,
    {...pair,conditions:[{metric:"body_width",maximum:"600",unit:"mm"},{metric:"drawer_removal_90"}]});
});

test("keep exact brand endings and distinguish concentration from a flagship-only roster", async () => {
  for (const text of ["专业电商的容声和美菱冰箱，产品优势和短板分别是什么？",
    "专业电商容声冰箱相比美菱冰箱哪些能力更强？","专业电商容声冰箱比较美菱冰箱，谁强？",
    "专业电商容声冰箱对比美菱，长处和不足是什么？","专业电商容声冰箱和美菱冰箱相比，少数旗舰支撑了优势吗？"])
    assert.deepEqual((await route(text)).args,pair,text);
  for (const other of ["美的","海尔"]) {
    assert.deepEqual((await route("专业电商冰箱容声和"+other+"哪个品牌更强？")).args,
      {...pair,compare_brand:other});
  }
  for (const text of ["有哪些能力只有少数旗舰款才有？","是全系领先还是少数旗舰款占优？"])
    assert.deepEqual((await route("专业电商容声冰箱"+text)).args,base,text);
  for (const text of ["的旗舰款谁更强？","旗舰款哪家强？","哪个系列更强？","只比旗舰谁占优？"])
    await assert.rejects(route("专业电商容声和美菱冰箱"+text), /旗舰/u, text);
});

test("do not broaden a named subgroup or change the opponent", async () => {
  for (const s of ["专业电商容声冰箱和容声冰箱相比谁更强","两家冰箱在专业电商哪家强？",
    "专业电商容声冰箱和美菱冰箱及海尔冰箱谁更强？","专业电商容声冰箱哪个品牌强？",
    ...["平台电商","市场：「甲」","排除对开门","18W52","今年","只有旗舰款","柜位宽度最多600毫米",
      "机身深度60厘米","三千元以上","主品牌改为海尔","只看除菌","机身高度190厘米","机身宽度最多60厘米或65厘米",
      "开门95°取出抽屉","只看海尔","指定系列","保鲜效果","近四周","机身深度至少60厘米","不含高端"].map(x=>original+"专业电商，"+x),
    ...["今年以来","华东","只看","上月","线下","在售的","自营","美菱和","仅限","排除","对开门","这台"].map(x=>"专业电商"+x+original)]) {
    let reads = 0;
    await assert.rejects(dispatch(s,new AbortController().signal,{
      classify:()=>{throw new Clarify("未指定品牌范围");},read(){reads++;},
    }),Clarify,s);
    assert.equal(reads,0,s);
  }
});

test("request verbs are complete on both brands and an exclusion never reaches read", async () => {
  const cases = [["容声","美菱"],["海尔","海信"],["美的","松下"]];
  for (const [brand,compare_brand] of cases) {
    for (const channel of ["专业电商","平台电商"]) {
      for (const link of ["和","与","跟","对比","比"]) {
        const question = (left,right) => channel+left+brand+"冰箱"+link+right+compare_brand+"冰箱相比，哪些能力更突出？";
        for (const verb of ["看下","查询","核查","检查","请查询","先看","请确认","帮我查一下","比较一下"]) {
          for (const text of [question(verb,""),question("",verb)])
            assert.deepEqual((await route(text)).args,{...pair,brand,compare_brand,channel},text);
        }
        for (const prefix of ["不看","不查","不选","不要","除","除了","别查","仅看","排除","不考虑"]) {
          for (const text of [question(prefix,""),question("",prefix)])
            await assert.rejects(dispatch(text,new AbortController().signal,{
              classify:()=>assert.fail(text),read:()=>assert.fail(text)
            }),Clarify,text);
        }
      }
    }
  }
  assert.deepEqual((await route("请先查看专业电商美的冰箱与同类产品相比，哪些能力更突出？")).args,
    {...base,brand:"美的"});
});

test("origin, rank or negation on either brand cannot become part of a name", async () => {
  for (const prefix of ["非","头部","国产","进口","原装进口","合资","海外","国内","尾部","前两名","热卖",
    "外销","主销","中端","活跃","现货","上架","长尾","一线","高配","指定","入门","同门","柜位"]) {
    for (const text of ["专业电商"+prefix+"容声冰箱和美菱冰箱相比，哪些能力更突出？",
      "平台电商核查海信冰箱和"+prefix+"美的冰箱谁更强？"]) {
      await assert.rejects(dispatch(text,new AbortController().signal,{
        classify:()=>assert.fail(text),read:()=>assert.fail(text)
      }),Clarify,text);
    }
  }
  for (const verb of ["请帮忙比较","查看","核实","先查一查","再看下","对一下","想知道"]) {
    const task = await route("专业电商"+verb+"卡萨帝冰箱和西门子冰箱相比，哪些能力更突出？");
    assert.deepEqual(task.args,{...pair,brand:"卡萨帝",compare_brand:"西门子"});
  }
});

test("leave authorized portfolio comparisons to CR-04 without losing named same-tier questions", async () => {
  for (const prompt of [
    "冰箱在哪些价值、价位和产品组合上，我方或对手有明显优势？哪些位置缺少有力产品？",
    "冰箱哪些价位上我们占优？","对手在哪些冰箱价值上有优势？","专业电商冰箱我方和竞品同档谁更强？",
    "冰箱的竞争优势与薄弱点","我品在同价位冰箱有哪些优势？","冰箱哪些产品组合优势明显？"
  ]) assert.equal(adapter.match({prompt,models:[]}),0,prompt);
  for (const ref of ["同档","同价位"]) {
    const prompt = "专业电商容声冰箱和对手在"+ref+"产品上有什么优势和短板？";
    assert.equal(adapter.match({prompt,models:[]}),2);
    await assert.rejects(route(prompt),Clarify);
    assert.deepEqual((await route("专业电商容声冰箱和美菱冰箱在"+ref+"产品上有什么优势和短板？")).args,pair);
    assert.deepEqual((await route("专业电商容声冰箱在"+ref+"有什么优势和短板？")).args,base);
    await assert.rejects(route("容声冰箱和美菱冰箱在"+ref+"机身宽度最多600毫米谁占优？"),/渠道/u);
  }
});

test("neighboring studies and a market label are not brand strength", () => {
  for (const prompt of ["容声冰箱的产品价值画像","容声冰箱主打什么产品价值？","冰箱有哪些价值需求我们没有合适的产品覆盖？",
    "容声冰箱的市场份额如何","容声冰箱在哪些市场最有优势，哪些市场偏弱？","冰箱市场：「产品能力」的规模",
    "容声冰箱主要服务谁？","冰箱哪个战场有优势？","容声冰箱和美菱冰箱有什么竞争压力？"]) {
    assert.equal(adapter.match({prompt,models:[]}),0,prompt);
  }
  assert.equal(adapter.match({prompt:"冰箱容声505同档有什么优势",models:["容声505"]}),0);
  assert.throws(()=>adapter.verify({question_id:"PR-02",method_version:"1.0"},{args:pair}));
});
