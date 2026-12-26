import test from "node:test";
import assert from "node:assert/strict";
import { managerCard } from "../feishu-expert/card.mjs";
import { accept, dispatch } from "./dispatch.mjs";
import { plan } from "./task.mjs";
import { captureReceipt, followEvidence, inspectReceipt, resolveFollow, restoreReceipt } from "./follow-binding.mjs";

test("diagnosis stays intact and the private roster cannot transfer to a copy", () => {
  const task={tool:"analyze_key_product_performance",args:{view:"diagnosis"},id:"one",question:"BA-06"};
  const rows=[{sku:"A"}], original={analysis_id:"unchanged"};
  const input=captureReceipt(task.tool,task.args,original,rows);
  rows[0].sku="B";
  const {data,cohorts}=inspectReceipt(task,input);
  assert.deepEqual(data,{analysis_id:"unchanged"});
  assert.deepEqual(cohorts,[{sku:"A"}]);
  assert.equal(inspectReceipt(task,data).cohorts,undefined);
});

const prompt = "冰箱基础市场怎么分？";
const signal = new AbortController().signal;
const tool = "get_market_map";
const args = { category_code: "REFRIGERATOR", offset: 0 };
const pin = { version: "v1", analysis_id: "map" };
const selection = { number: 1, question: "如何复查？" };
const expected = { question: selection.question, answer: "沿用原版。" };
const serialized = input => JSON.parse(JSON.stringify(input));

function receipt() {
  const findings = ["甲场覆盖两款。", "乙场覆盖三款。"].map((detail, i) =>
    ({ label: "同名组", detail, confidence: "observed", evidence_refs: ["E" + i] }));
  return { ...pin, schema_version: "1.2", generation: "rules", summary: "按市场看覆盖。", gaps: [],
    market_map: { question_id: "MR-03", version: pin.version, offset: 0, next_offset: 2,
      scope: { category_code: args.category_code, snapshot: "private-snapshot" },
      markets: [{ name: "甲", current: 2, previous: 3 }, { name: "乙", current: 3, previous: 2 }] },
    provenance: { snapshot_id: "private-snapshot", evidence: findings.map((row, i) => ({
      evidence_id: "E" + i, excerpt: row.detail, field_path: "/market_map/markets/" + i, source: "private-row" })) },
    report: { title: "范围", context: "授权样本", focus: "建议核对范围。", findings },
    follow_ups: [{ question: "甲场呢？", answer: "两款。", evidence_refs: ["E0"] },
      { question: "乙场呢？", answer: "三款。", evidence_refs: ["E1"] },
      { ...expected, evidence_refs: ["E1", "E0"] }] };
}

function modules(extra = {}) {
  return new Map([["MR-03", { match: () => 2, args: () => ({ ...args }),
    present: data => ({ subjects: [], primary: data.report.findings }), ...extra }]]);
}
// The mock performs the same explicit capture as runtime.read. Returning a
// plain object from an arbitrary page cache must never create a worker binding.
const transport = read => (name, query) => captureReceipt(name, query, read(name, query));
const run = (read = receipt, extra, pick = () => "PICK 0 1 3") =>
  dispatch(prompt, signal, { modules: modules(extra), read: transport(read), pick });
const reply = () => {
  const data = receipt();
  return { ...data, reply: structuredClone(data.follow_ups[2]) };
};

const changeRows = [
  d => { const [a, b] = d.provenance.evidence; [a.field_path, b.field_path] = [b.field_path, a.field_path]; },
  d => { const row = d.market_map.markets[0]; [row.current, row.previous] = [row.previous, row.current]; },
  d => d.report.findings.reverse(),
  d => d.market_map.markets.reverse(),
  d => d.market_map.offset = 2,
  d => d.market_map.question_id = "MR-04",
  d => d.provenance.evidence[0].excerpt = "擅改",
  d => d.version = "v2",
  d => d.analysis_id = "another",
];
const changeGroup = [
  d => d.follow_ups[0].evidence_refs[0] = "E1",
  d => d.follow_ups[2].evidence_refs.reverse(),
  d => d.follow_ups[2].answer = "擅改",
  d => d.follow_ups[2].question = "换题？",
  d => d.follow_ups.reverse(),
  d => d.follow_ups.pop(),
];

test("compare the whole authorized page before and inside each adapter, even for legal sibling paths", async () => {
  for (const change of changeRows) {
    const owned = captureReceipt(tool, args, receipt());
    change(owned);
    await assert.rejects(run(() => owned, { present: () => assert.fail("reached adapter") }), /inconsistent/);
    for (const stage of ["verify", "present"]) {
      const raw = receipt();
      await assert.rejects(run(() => raw, { [stage]: data => {
        change(data);
        return stage === "verify" || { subjects: [], primary: data.report.findings };
      } }), /inconsistent/);
      assert.deepEqual(raw, receipt());
    }
  }
});

test("a changed recommendation removes only the group before PICK, including changes in verify", async () => {
  for (const change of changeGroup) {
    for (const stage of ["transport", "verify", "present"]) {
      const owned = captureReceipt(tool, args, receipt());
      if (stage === "transport") change(owned);
      const result = await run(() => owned, {
        verify: data => { if (stage === "verify") change(data); return true; },
        present: data => {
          assert.deepEqual(data.follow_ups, receipt().follow_ups);
          if (stage === "present") change(data);
          return { subjects: [], primary: data.report.findings };
        },
      }, (_, payload) => { assert.deepEqual(payload.questions, []); return "PICK 0 1 0"; });
      assert.deepEqual(result.followUps, []);
      assert.equal(followEvidence(result), undefined);
      assert.match(result.report, /甲场覆盖两款/);
      assert.doesNotMatch(JSON.stringify(managerCard(result)), /还想问|擅改|换题/);
    }
  }
});

test("PICK keeps original ordinals. Local selection needs no second read or card-provided answer", async () => {
  let reads = 0;
  const result = await run(() => { reads++; return receipt(); }, {}, (_, payload) => {
    assert.doesNotMatch(JSON.stringify(payload), /private-|field_path|evidence_refs|沿用原版/);
    payload.actions[0] = "改写";
    return "PICK 0 1 3";
  });
  assert.deepEqual(result.binding.followOrder, [3, 1, 2]);
  assert.equal(result.action, receipt().report.focus);
  const evidence = followEvidence(result);
  assert.doesNotMatch(JSON.stringify(result), /private-|field_path|market_map":|digest/);
  assert.doesNotMatch(JSON.stringify(managerCard(result)), /digest|followOrder|沿用原版|evidence_refs/);
  assert.doesNotMatch(JSON.stringify(evidence), /private-|field_path|沿用原版/);
  for (const [i, item] of result.followUps.entries()) {
    assert.deepEqual(await resolveFollow(evidence, { number: i + 1, question: item.question }, signal), item);
  }
  assert.equal(reads, 1);
  result.followUps[0].answer = "改写";
  assert.equal(followEvidence(result), undefined);
  assert.deepEqual(await resolveFollow(evidence, { ...selection, answer: "改写" }, signal), expected);
  assert.equal(followEvidence(serialized(result)), undefined);
});

test("a detached page is reread once with a server-owned pin. A verified page needs no reread", async () => {
  const task = await plan(prompt, undefined, undefined, modules());
  let reads = 0;
  const read = transport((name, query) => {
    reads++;
    assert.equal(name, tool);
    assert.deepEqual(query, { ...args, version: pin.version, ai: false });
    return receipt();
  });
  const copy = receipt();
  const unbound = await dispatch(prompt, signal, { modules: modules(), read: () => copy, pick: () => "" });
  assert.equal(followEvidence(unbound), undefined);
  await assert.rejects(restoreReceipt(task, copy, pin, () => copy, signal), /inconsistent/);
  const restored = await restoreReceipt(task, copy, pin, read, signal);
  assert.equal(accept(task, restored).followUps.length, 3);
  await restoreReceipt(task, restored, pin, read, signal);
  assert.equal(reads, 1);
  for (const change of changeGroup) {
    const bad = receipt();
    change(bad);
    assert.deepEqual(accept(task, await restoreReceipt(task, bad, pin, read, signal)).followUps, []);
  }
  for (const change of changeRows) {
    const bad = receipt();
    change(bad);
    await assert.rejects(restoreReceipt(task, bad, pin, read, signal), /inconsistent/);
  }
  for (const patch of [{ tool: "compare_products" }, { args: { ...args, offset: 2 } }, { question: "MR-04" }])
    assert.throws(() => accept({ ...task, ...patch }, restored), /inconsistent/);
  const page = { ...receipt(), analysis_id: "next" };
  Object.assign(page.market_map, { offset: 2, next_offset: null });
  const next = await plan(prompt, undefined, undefined, modules({ args: () => ({ ...args, offset: 2 }) }));
  const nextPin = { ...pin, analysis_id: "next" };
  const valid = await restoreReceipt(next, serialized(page), nextPin, transport(() => page), signal);
  assert.equal(accept(next, valid).followUps.length, 3);
});

test("native research replays its own analysis, exact prompt and nested record, never the underlying ID", async () => {
  const question = "AB-459XYZ 和 XY-620B 怎么选？";
  const section = { label: "选购", body: "继续核对。", evidence_refs: ["/comparison"] };
  const data = { question_id: "CR-06", category_code: args.category_code, scope: { category_code: args.category_code },
    version: "v1", analysis_id: "brief", source_analysis_id: "underlying", method_version: "1.3", compact: true,
    headline: "双品", subjects: ["AB-459XYZ", "XY-620B"], focus: "selection",
    manager_report: "双品\n\n选购　继续核对。", sections: [section], options: [], selection_hint: "选择一项",
    next_checks: ["建议核查。"], follow_ups: [{ ...expected, evidence_refs: ["/comparison"] }],
    record: { analysis_id: "underlying", version: "v1", scope: { category_code: args.category_code },
      comparison: { name: "private-study" } },
    evidence_paths: { "/comparison": "/record/comparison" } };
  const native = input => dispatch(question, signal, {
    read: transport((name, query) => {
      assert.equal(name, "compare_products");
      assert.equal(query.with_evidence, true);
      return input;
    }),
    pick: (_, payload) => {
      assert.doesNotMatch(JSON.stringify(payload), /private-|underlying|沿用原版/);
      return "PICK 0 1 1";
    },
  });
  const first = await native(data);
  const evidence = serialized(followEvidence(first));
  const response = { ...data, selection_hint: "", reply: data.follow_ups[0] };
  let query;
  const selected = await resolveFollow(evidence, selection, signal, transport((_, args) => { query = args; return response; }));
  assert.deepEqual(selected, expected);
  assert.equal(query.prompt, question);
  assert.equal(query.ai, false);
  assert.deepEqual(query.follow_up, { question: selection.question, analysis_id: "brief" });
  for (const change of [d => d.analysis_id = "underlying", d => d.source_analysis_id = "brief",
    d => d.record.comparison.name = "changed", d => d.question_id = "PR-05"]) {
    const bad = serialized(response);
    change(bad);
    const failed = await resolveFollow(serialized(evidence), selection, signal, transport(() => bad));
    assert.match(failed.clarification, /原分析不可用/);
  }
  for (const change of [d => d.record.analysis_id = "other", d => d.record.scope.category_code = "TV",
    d => d.record = null, d => delete d.record, d => delete d.record.comparison]) {
    const detached = serialized(data);
    change(detached);
    await assert.rejects(native(detached), /inconsistent/);
  }
  const missing = serialized(data);
  missing.follow_ups[0].evidence_refs = ["/missing"];
  missing.evidence_paths["/missing"] = "/record/missing";
  assert.deepEqual((await native(missing)).followUps, []);
});

test("operating briefs require the source type and every main pointer, without requiring BA-05 events", async () => {
  for (const reverse of [false, true]) {
    const question = reverse ? "AB-459XYZ 对我品有什么冲击？" : "AB-459XYZ 销量如何？";
    const identity = { model: "AB-459XYZ" };
    const data = { question_id: reverse ? "CR-07" : "BA-05", category_code: args.category_code,
      scope: { category_code: args.category_code }, version: "v1", analysis_id: "decision", method_version: "1.3",
      compact: true, headline: "本期", subjects: [identity.model], focus: reverse ? "impact" : "review",
      manager_report: "本期\n\n对照　核实口径。", options: [], next_checks: ["建议复查。"],
      sections: [{ label: "对照", body: "核实口径。", evidence_refs: ["R"] }],
      records: reverse ? [] : [{ identity }], events: reverse ? { competitor: identity } : null,
      follow_ups: [{ ...expected, evidence_refs: ["R"] }],
      evidence_paths: { R: reverse ? "/events" : "/records/0" } };
    const native = input => dispatch(question, signal, { read: transport((_, query) => {
      assert.equal(query.with_evidence, true);
      return input;
    }), pick: () => "PICK 0 1 1" });
    const valid = await native(data);
    assert.equal(valid.report, data.manager_report);
    assert.deepEqual(await resolveFollow(followEvidence(valid), selection, signal), expected);
    for (const change of [d => d.records = null, d => delete d.records, d => d.scope.category_code = "TV",
      d => d.evidence_paths.R = "/records/3", d => {
        if (reverse) d.events = null;
        else d.records[0].identity.model = "XY-620B";
      }]) {
      const bad = serialized(data);
      change(bad);
      await assert.rejects(native(bad), /inconsistent/);
    }
    const missing = serialized(data);
    missing.follow_ups[0].evidence_refs = ["missing"];
    missing.evidence_paths.missing = "/records/9";
    const primary = await native(missing);
    assert.equal(primary.report, data.manager_report);
    assert.deepEqual(primary.followUps, []);
  }
});

test("a worker restart verifies the original question, full list, records and exact reply in one read", async () => {
  const saved = serialized(followEvidence(await run()));
  let reads = 0;
  const result = await resolveFollow(saved, selection, signal, transport((name, query) => {
    reads++;
    assert.equal(name, tool);
    assert.deepEqual(query, { ...args, version: pin.version, ai: false,
      follow_up: { analysis_id: pin.analysis_id, question: expected.question } });
    return reply();
  }));
  assert.deepEqual(result, expected);
  assert.deepEqual(await resolveFollow(saved, { number: 2, question: "甲场呢？" }, signal),
    { question: "甲场呢？", answer: "两款。" });
  assert.equal(reads, 1);
  for (const change of [...changeRows, ...changeGroup, d => d.reply.answer = "没有可核验的回答",
    d => d.reply.evidence_refs.reverse(), d => d.reply = null, d => d.generation = "fallback",
    d => d.generation = "client_ai", d => d.reply = d.follow_ups[0],
    d => { d.reply.answer = d.follow_ups[2].answer = "同时改写"; }]) {
    const bad = reply();
    change(bad);
    let count = 0;
    const failure = await resolveFollow(serialized(saved), selection, signal, transport(() => { count++; return bad; }));
    assert.match(failure.clarification, /原分析不可用/);
    assert.equal(count, 1);
    assert.equal(failure.answer, undefined);
  }
  for (const patch of [{ number: 2 }, { number: 0 }, { number: "1" }, { question: "随便问" }]) {
    const failure = await resolveFollow(saved, { ...selection, ...patch }, signal, () => { reads++; return reply(); });
    assert.match(failure.clarification, /原分析不可用/);
  }
  assert.equal(reads, 1);
  const unavailable = await resolveFollow(serialized(saved), selection, signal, () => {
    reads++;
    throw Object.assign(Error("internal"), { code: "EPIPE" });
  });
  assert.equal(reads, 2);
  assert.match(unavailable.clarification, /原分析不可用/);
  const controller = new AbortController();
  await assert.rejects(resolveFollow(serialized(saved), selection, controller.signal, () => {
    controller.abort();
    return reply();
  }), { name: "AbortError" });
});
