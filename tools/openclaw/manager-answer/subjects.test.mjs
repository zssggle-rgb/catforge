import assert from "node:assert/strict";
import test from "node:test";
import { confirmSubjects, planConfirmed, Clarify } from "./task.mjs";
import { dispatch } from "./dispatch.mjs";
import { explicitModels } from "./study-kit.mjs";

const home = {model:"71FX0-M", sku:"a", category_code:"EXAMPLE", brand:"甲牌", role:"own", version:"v1"};
const peer = {...home, sku:"b", role:"competitor", brand:"乙牌", model:"Q7/X12(A)"};
const lookup = (...matches) => async () => ({matches, brands:["甲牌","乙牌"]});
const routes = async (text, ...rows) =>
  planConfirmed(text, await confirmSubjects(text, lookup(...rows)), () => assert.fail("classified"));

test("directory preserves complete codes, exclusions, role and order", async () => {
  const text = "比较 乙牌 Q7/X12(A) 和甲牌 ７１ＦＸ０－Ｍ 在专业电商的价格和销量表现";
  const task = await routes(text, home, peer, {...home,model:"71FX0"});
  assert.equal(task.prompt,text);
  assert.deepEqual(task.subjects,[peer,home]);
  assert.equal(task.args.own,home.model);
  assert.equal(task.args.competitor,peer.model);
  assert.equal(task.args.category_code,home.category_code);
  assert.equal(task.args.channel,"专业电商");
  assert.equal(task.args.version,"v1");
  assert.deepEqual(explicitModels("26W51 430mm 1.5KG 90cm"),[]);
});

test("role collisions need a brand and unknown variants cannot fall back", async () => {
  const other = {...peer,model:home.model};
  await assert.rejects(routes(home.model + " 销量",home,other),{identity:"ambiguous"});
  assert.equal((await routes("甲牌 " + home.model + " 销量",home,other)).subjects[0].sku,home.sku);
  for (const extra of ["-NEW","/NEW","_R2","(A)"," +旗舰版","和X9-0000"])
    await assert.rejects(routes(home.model + extra + " 销量",home),Clarify);
  await assert.rejects(routes("乙牌 " + home.model + " 销量",home),{identity:"conflict"});
  await assert.rejects(routes(home.model+"和"+peer.model+"如何选",home,{...peer,version:"v2"}),{identity:"changed"});
  await assert.rejects(routes(home.model+"和"+peer.model+"如何选",home,{...peer,category_code:"OTHER"}),{identity:"conflict"});
});

test("catalogue scopes cannot bleed between parallel planners or override a selected edition", async () => {
  const text = "专业电商，" + home.model + " 价格是否需要调整？";
  const tasks = await Promise.all(["a","b"].map(version => routes(text,{...home,version})));
  assert.deepEqual(tasks.map(t=>t.args.version),["a","b"]);
  await assert.rejects(planConfirmed(text,[home],null,{...tasks[0],version:"stale"}),Clarify);
});

test("an unconfirmed participant blocks reads, even when the other side exists", async () => {
  await assert.rejects(dispatch(home.model+"和"+peer.model+"怎么选",AbortSignal.timeout(500),{
    lookup:lookup(home), read:()=>assert.fail("read"), classify:()=>assert.fail("classified")
  }),{identity:"unknown"});
  await assert.rejects(confirmSubjects(home.model, async()=>({matches:[{}]})), /invalid identity/);
  assert.deepEqual(await confirmSubjects("甲牌 300",()=>assert.fail("lookup")),[]);
});

test("a shop term inside a registered brand is not a channel filter", async () => {
  const row = {...home,brand:"苏宁样牌",model:"A型 72 PRO"};
  const text = row.brand + " " + row.model + " 的产品定位是什么？";
  assert.deepEqual((await routes(text,row)).models,[row.model]);
  await assert.rejects(routes("只看苏宁，"+text,row),Clarify);
});

test("two distinct names sharing a prefix remain separate", async () => {
  const other = {...peer,model:home.model+"-XF"};
  const text = home.model+" 和 "+other.model+" 怎么选？";
  assert.deepEqual((await routes(text,home,other)).models,[home.model,other.model]);
});
