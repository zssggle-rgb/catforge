import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { dispatch } from "./dispatch.mjs";
import { clarificationReply, toolFailure } from "./runtime.mjs";
import { Clarify } from "./task.mjs";

const brandMiss = "未找到授权主品牌。";
const competitorMiss = "请指定授权竞品中可核对的主品牌名称。";
const marketMiss = "未找到授权市场或战场，请先查询市场地图。";
const combinationMiss = "该品牌在所选市场没有授权机型。";
const result = text => ({ isError: true, content: [{type: "text", text}] });
const readFailure = (args, text) => toolFailure("get_market_size", args, result(text));
const studies = [
  ["BA-01", "brand_performance", "容声", "增长靠大盘、份额还是产品结构？"],
  ["BA-02", "brand_risk", "容声", "最值得先处理的风险和机会有哪些？"],
  ["CR-01", "competitor_profile", "美菱", "在哪些价带和战场重点布局？"],
  ["CR-02", "competitor_strategy", "美菱", "近期的产品和价格策略变了吗？"],
];

for (const [id, view, brand, ask] of studies) {
  const competitor = id.startsWith("CR-");
  const args = { category_code: "REFRIGERATOR", brand, view, market: "多门冰箱" };
  const misses = [[competitor ? competitorMiss : brandMiss, competitor ? /竞争品牌全名/ : /品牌全名/],
    [marketMiss, /市场地图/]];
  if (competitor) misses.push([combinationMiss, /不足以判断.*品牌.*市场.*核对/]);

  test(id + " only recognizes a matching branded request and its exact routing failure", () => {
    for (const [message, expected] of misses) {
      for (const prefix of ["", "tool error: ", "Error executing tool get_market_size: "]) {
        const failure = readFailure(args, prefix + message);
        assert.ok(failure instanceof Clarify);
        assert.match(failure.message, expected);
        assert.doesNotMatch(failure.message, /型号|机型|容声|美菱|多门冰箱/);
      }
      const bad = [{view: "size"}, {brand: " "}, {brand: true}, {category_code: ""}, {category_code: null}];
      if (message === marketMiss || message === combinationMiss) bad.push({market: ""}, {market: 1});
      for (const patch of bad)
        assert.equal(readFailure({...args, ...patch}, message).message, "unavailable expert data");
      assert.equal(toolFailure("get_sku_profile", args, result(message)).message, "unavailable expert data");
    }
    for (const text of ["数据版本已切换", "请求超出授权范围", "当前数据或参数不可用", "请核对机型",
      "请求超出授权范围 " + combinationMiss, marketMiss + " private", competitor ? brandMiss : competitorMiss]) {
      assert.equal(readFailure(args, text).message, "unavailable expert data");
    }
    if (!competitor) assert.equal(readFailure(args, combinationMiss).message, "unavailable expert data");
    assert.ok(readFailure({...args, market: undefined}, misses[0][0]) instanceof Clarify);
    const fixed = result(misses[0][0]);
    for (const invalid of [{ ...fixed, isError: false }, { ...fixed, content: [] },
      { ...fixed, content: [...fixed.content, ...result("请求超出授权范围").content] }, result(12)]) {
      assert.equal(toolFailure("get_market_size", args, invalid).message, "unavailable expert data");
    }
  });

  if (!existsSync(new URL("./studies/" + id + ".mjs", import.meta.url))) continue;
  test(id + " keeps the original scope on a miss and never retries a broader read", async () => {
    const question = brand + "冰箱专业电商市场「多门冰箱」" + ask;
    for (const [message, expected] of misses) {
      let calls = 0;
      const unexpected = () => assert.fail("unexpected model call");
      const run = dispatch(question, new AbortController().signal, {
        classify: unexpected, pick: unexpected,
        read(name, input) {
          calls++;
          assert.equal(name, "get_market_size");
          assert.deepEqual(input, {...args, channel: "专业电商", weeks: id === "CR-01" ? 1 : 4});
          throw toolFailure(name, input, result(message));
        },
      });
      const error = await run.then(() => assert.fail("missing clarification"), failure => failure);
      assert.ok(error instanceof Clarify, String(error));
      assert.match(error.message, expected);
      assert.deepEqual(await clarificationReply(error, question), {clarification: error.message});
      assert.equal(calls, 1);
    }
  });
}
