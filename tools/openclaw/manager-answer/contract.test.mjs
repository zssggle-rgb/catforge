import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import plugin from "./index.mjs";
import { bindAnswer, candidateKey, renderAnswer } from "./contract.mjs";

const user = { role: "user" };
const impact = "analyze_new_competitor_impact";
const report = "电商 A 对 B，近四周销量 51→40 台。\n末三周无法判定。";
const checks = ["建议补证。", "建议核对报价。"];
function result(fields = {}, tool = impact, direct = false) {
  const details = {
    mcpServer: "catforge", mcpTool: tool, structuredContent: {
      compact: true, question_id: "CR-07", version: "v", analysis_id: "a",
      manager_report: report, next_checks: checks, ...fields,
    },
  };
  const id = "catforge__" + tool;
  return direct ? { role: "toolResult", toolName: id, details } : {
    role: "toolResult", toolName: "dispatch_action",
    details: { tool: { id: "mcp:catforge:" + id }, result: { details } },
  };
}
const bind = (...rows) => bindAnswer({ messages: [user, ...rows] });

test("attributed choice keeps the original profile and the ambiguous field", () => {
  const options = ["A", "B"].map(s => ({category_code:"REFRIGERATOR", brand:"品牌", version:"v",
    sku:s, model:"BCD-505" + s}));
  const selection = { status:"choose_model", requested:"品牌505", field:"sku", question_id:"CI-04", options };
  const choose = x => bind(result(x, "get_sku_profile"));
  const answer = renderAnswer(choose(selection), "a free-form guess");
  assert.equal(answer.question, "CI-04");
  assert.equal(answer.requested, "品牌505");
  assert.equal(answer.field, "sku");
  assert.deepEqual(answer.models, ["品牌 BCD-505A", "品牌 BCD-505B"]);
  assert.equal(choose({...selection, field:"competitor"}), undefined);
  assert.equal(choose({...selection, options:[options[0], {...options[1], model:options[0].model}]}), undefined);
});

test("research receipts bind full model suffixes, scope, tool and evidence", () => {
  const card = {question_id:"PR-05", headline:"厂家主张", method_version:"1.3", source_analysis_id:"raw",
    focus:"claim", subjects:["BCD-500XY(E)"], category_code:"REFRIGERATOR", scope:{category_code:"REFRIGERATOR"},
    sections:[{label:"宽度", body:"需要核对。", evidence_refs:["/definition/points"]}], options:[],
    follow_ups:[], manager_report:"厂家主张\n\n宽度　需要核对。",
    evidence_paths:{"/definition/points":"/record/definition/points"}};
  const read = (d, model="BCD-500XY(E)") => bindAnswer({messages:[
    {role:"user", content:model+"的宽度"}, result(d,"get_sku_profile")]});
  assert.ok(read(card));
  assert.equal(read(card, "BCD-500XY"), undefined);
  assert.equal(read({...card, source_analysis_id:null}), undefined);
  assert.equal(read({...card, scope:{category_code:"TV"}}), undefined);
  assert.equal(read({...card, evidence_paths:{"/definition/points":"/record/demand"}}), undefined);
  assert.equal(read({...card, manager_report:card.manager_report+"能装下"}), undefined);
  assert.equal(renderAnswer(read(card), "PICK 1 1 0").actionSource, "default");
  assert.equal(renderAnswer(read(card), "PICK 0 1 0").actionSource, "agent");
});

test("only the registered tool and view may supply each report", () => {
  for (const [question_id, tool] of [
    ["CR-05", impact], ["CR-07", impact], ["CI-04", "get_sku_profile"],
    ["PR-05", "get_sku_profile"], ["BA-05", "analyze_key_product_performance"],
    ["CR-06", "compare_products"],
  ]) {
    for (const direct of [true, false]) {
      assert.equal(bind(result({ question_id }, tool, direct)).question, question_id);
      assert.equal(bind(result({ question_id }, "other", direct)), undefined);
    }
  }
});
test("reject stale, foreign, erroneous and untyped chat content", () => {
  const bad = result();
  bad.details.tool.id = "another";
  const other = result({}, impact, true);
  other.details.mcpServer = "another";
  const error = result();
  error.details.result.isError = true;
  for (const x of [bad, other, error, { ...result(), role: "assistant" },
    { ...result(), isError: true }, result({ reply: {} }), result({ next_checks: [] }),
    result({ next_checks: ["建议补证。\n确定转单。"] }), result({ compact: false }),
    result({ manager_report: "" }), result({ analysis_id: "" }), result({ version: "" })]) {
    assert.equal(bind(x), undefined);
  }
  assert.equal(bind(result(), user), undefined);
  assert.equal(bindAnswer({ messages: [result()] }), undefined);
  assert.equal(bindAnswer({}), undefined);
});
test("keep distinct model suffixes together only in one same-version preview", () => {
  const x = { category_code: "REFRIGERATOR", version: "v", sku: "x" };
  const y = { ...x, sku: "y" };
  const preview = options => bind(result({ status: "choose_model", field: "competitor", options }));
  assert.deepEqual(preview([x, y]).source, ["x", "y"]);
  for (const xs of [[x], [x,x], [x, { ...y, version: "w" }], [x, { ...y, category_code: "TV" }]]) {
    assert.equal(preview(xs), undefined);
  }
  assert.equal(bind(result(), result({ analysis_id: "b" })), undefined);
  assert.equal(bind(result(), result({ question_id: "CR-05", version: "w" })), undefined);
  assert.equal(bind(result(), result({ question_id: "CR-05" })).question, "CR-07");
});
test("never repeat changed numbers, attribution, model or unsupported advice", () => {
  const bound = bind(result());
  const original = report + "\n\n" + checks[1];
  assert.equal(renderAnswer(bound, original).exact, true);
  for (const raw of [original.replace("40", "401"), original.replace("四周", "三周"),
    original.replace("B", "C"), original.replace("无法判定", "已确认抢走销量")]) {
    const r = renderAnswer(bound, raw);
    assert.equal(r.text, original);
    assert.equal(r.actionSource, "agent");
    assert.equal(r.exact, false);
  }
  const r = renderAnswer(bound, report + "\n建议立刻调价。");
  assert.equal(r.actionSource, "default");
  assert.equal(r.text, report + "\n\n" + checks[0]);
});
test("local receipt is bound to the session and draft, conflicting retries invalidate it", () => {
  const dir = mkdtempSync(join(tmpdir(), "cf-bind-test-"));
  const old = [process.env.CATFORGE_HANDOFF_DIR, process.env.CATFORGE_HANDOFF_SESSION];
  try {
    process.env.CATFORGE_HANDOFF_DIR = dir;
    process.env.CATFORGE_HANDOFF_SESSION = "s";
    let finalize;
    plugin.register({ on(name, fn) {
      if (name === "before_prompt_build") assert.match(fn().prependSystemContext, /PICK/);
      else { assert.equal(name, "before_agent_finalize"); finalize = fn; }
    } });
    const e = { sessionId: "s", lastAssistantMessage: report, messages: [user, result()] };
    const read = draft => JSON.parse(readFileSync(join(dir, candidateKey(draft) + ".json"), "utf8"));
    finalize({ ...e, sessionId: "unrelated" });
    assert.throws(() => read(report), /ENOENT/);
    finalize(e);
    assert.equal(read(report).report, report);
    assert.throws(() => read("另一次回答"), /ENOENT/);
    finalize({ ...e, messages: [user, result({ analysis_id: "different" })] });
    assert.equal(read(report), null);
  } finally {
    rmSync(dir, { recursive: true, force: true });
    ["CATFORGE_HANDOFF_DIR", "CATFORGE_HANDOFF_SESSION"].forEach((k, i) => {
      if (old[i] === undefined) delete process.env[k];
      else process.env[k] = old[i];
    });
  }
});
