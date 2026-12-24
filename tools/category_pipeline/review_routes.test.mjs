import { test } from "node:test";
import assert from "node:assert/strict";
import { parseVotes, reviewBatch } from "./review_routes.mjs";

test("reverse review neither sees nor copies the first verdict", async () => {
  let seen = 0;
  const records = await reviewBatch([["x", "续航", "快充", "大容量"], ["y", "提速", "甲", "乙"]],
    async (_, rows) => {
      seen++;
      assert.deepEqual(rows[0], seen === 1 ? [1, "续航", "快充", "大容量"] : [1, "提速", "乙", "甲"]);
      return seen === 1 ? '{"votes":[[1,"部"],[2,"同"]]}' : '{"votes":[[1,"异"],[2,"部"]]}';
    });
  assert.deepEqual(records, { x: ["部", "部"], y: ["同", "异"] });
});

test("duplicate, malformed, missing and out of scope answers are never agreement", async () => {
  const votes = parseVotes('{"votes":[[1,"同"],[1,"同"],[2,"胜"],null,[7,"同"]]}', 3);
  assert.deepEqual([...votes], [[1, "疑"], [2, "疑"]]);
  const result = await reviewBatch([["x", "出行", "a", "b"]], async () => '{"votes":[]}');
  assert.deepEqual(result.x, ["疑", "疑"]);
  assert.throws(() => parseVotes("{}", 1));
});
