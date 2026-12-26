import test from "node:test";
import assert from "node:assert/strict";
import { expected, score, suite } from "../identity-check.mjs";

const a = {sku:"p", model:"1A23", category_code:"X", brand:"样品", role:"own", version:"v"};
const b = {...a, sku:"q", model:"1A23-PRO", role:"competitor"};
const c = {...a, sku:"r", category_code:"Y", model:"TT-12/Y", category:"模拟"};
const sample = {want:[a,b], channel:"平台电商"};
const actual = {entered:true, subjects:[a,b], task: {models:[a.model,b.model],
  args:{channel:sample.channel, category_code:"X", version:"v"}}};

test("gold uses whole authorised literals, never a known prefix or ambiguous match", () => {
  assert.deepEqual(expected("１ａ２３－ＰＲＯ和TT-12/Y", [a,b,c]), [b,c]);
  assert.throws(() => expected("1A23-X", [a,b]));
  assert.throws(() => expected("1A23", [a,{...a, sku:"a2"}]));
  assert.throws(() => suite([a,b,c],{p:"absent"},["a"]));
  assert.ok(suite([a,b,c],{p:a.model},["1A23和1A23-PRO"]).length > 5);
});

test("mutations of subject, version, role, channel or route never pass", () => {
  assert.ok(score(sample,actual));
  for (const mutation of [{entered:false}, {subjects:[a]}, {subjects:[b,a]},
    ...["category_code","role","sku","model","version"].map(k => ({subjects:[a,{...b,[k]:"wrong"}]})),
    {task:{...actual.task,models:[a.model]}}, {task:{...actual.task,args:{...actual.task.args,channel:"其他"}}}])
    assert.equal(score(sample,{...actual,...mutation}),false);
  assert.equal(score({stop:"unknown"},actual),false);
  assert.equal(score({stop:"unknown"},{entered:true, stop:"unknown"}),true);
  assert.equal(score({stop:"ambiguous"},{entered:true, stop:"unknown"}),false);
  assert.equal(score({skip:true},{entered:true}),false);
});
