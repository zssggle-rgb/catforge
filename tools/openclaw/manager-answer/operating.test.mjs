import test from "node:test";
import assert from "node:assert/strict";
import { bindAnswer, renderAnswer } from "./contract.mjs";
import { managerCard } from "../feishu-expert/card.mjs";

const facts = { label: "BCD-200X", body: "甲渠道回升，乙渠道缺报。", evidence_refs: ["own"] };
const other = { label: "BCD-201C", body: "尚不能确定转单。", evidence_refs: ["other"] };
const a = {
  compact: true, question_id: "CR-07", analysis_id: "id", version: "v", method_version: "1.3",
  focus: "impact", headline: "同批同渠道", subjects: [facts.label, other.label],
  sections: [facts, other], options: [{ ...facts, label: "补充", body: "峰值周在末周。" }],
  evidence_paths: { own: "/records/0", other: "/events" },
  manager_report: "同批同渠道\n\nBCD-200X　甲渠道回升，乙渠道缺报。\n\nBCD-201C　尚不能确定转单。",
  next_checks: ["建议先补证。", "建议核对本周。"],
  follow_ups: ["甲渠道？", "乙渠道？", "范围？"].map(question => ({question, answer: "本周。", evidence_refs:["own"]})),
};
const user = { role: "user", content: [{text: a.subjects.join(" 对 ")}] };
const result = data => ({
  role: "toolResult", toolName: "catforge__analyze_new_competitor_impact",
  details: { mcpServer: "catforge", mcpTool: "analyze_new_competitor_impact", structuredContent: data }
});
const bind = data => bindAnswer({ messages: [user, result(data)] });

test("only select an allowed combination, keep the countercase in text and card", () => {
  const answer = renderAnswer(bind(a), "PICK 1 2 3");
  assert.equal(answer.actionSource, "agent");
  assert.equal(answer.action, a.next_checks[1]);
  assert.equal(answer.followUps[0].question, "范围？");
  assert.equal(answer.followUps.length, 3);
  const card = JSON.stringify(managerCard(answer));
  for (const item of [facts.body, other.body, a.options[0].body, answer.action]) {
    assert.ok(card.includes(item) && answer.text.includes(item));
  }
  assert.ok(!card.includes("PICK"));
  assert.throws(() => managerCard({...answer, sections: [facts]}), /inconsistent/);
  assert.throws(() => managerCard({...answer, report: answer.report.slice(0, -2)}), /inconsistent/);
});
test("empty, spliced and out of range plans use the original scoped answer", () => {
  for (const choice of ["", "PICK 0 0 1", "PICK 1 1 4", "PICK 3 2 2", "PICK 1 1 1\n已转单"]) {
    const answer = renderAnswer(bind(a), choice);
    assert.equal(answer.actionSource, "default");
    assert.equal(answer.text, a.manager_report + "\n\n" + a.next_checks[0]);
  }
});
test("reject mismatched suffix, missing child and conflicting analysis, even with a valid pick", () => {
  for (const overrides of [{subjects:["BCD-200Y",other.label]}, {subjects:[other.label]},
    {subjects:[...a.subjects,"BCD-200Y"]}, {sections:[facts]}, {evidence_paths:{own:"/records/0"}},
    {manager_report:a.manager_report.replace("甲渠道","乙渠道")}, {version:""}]) {
    assert.equal(bind({...a, ...overrides}), undefined);
  }
  assert.equal(bindAnswer({messages:[user, result(a), result({...a, analysis_id:"id2"})]}), undefined);
  assert.equal(bindAnswer({messages:[user, result(a), result({...a, version:"v2"})]}), undefined);
});
