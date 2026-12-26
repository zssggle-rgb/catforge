import { answerPurpose } from "./purpose-answer.mjs";
import { plan, planConfirmed, confirmSubjects, explicitModels, Clarify } from "./task.mjs";
import { answerJoint } from "./joint-study.mjs";
import { answerBrandReview } from "./brand-review.mjs";
import { confirmedOffers } from "./confirmed-offers.mjs";
import { selectionScopes } from "./study.mjs";
import { verifyBrief, renderAnswer } from "./contract.mjs";
import { acceptStudy, resolvePointer } from "./study-receipt.mjs";
import { bindFollowUps, inspectReceipt } from "./follow-binding.mjs";
import { portfolioTicket, pricingTicket, promotionTicket } from "./confirmed-pricing.mjs";

function check(ok) {
  if (!ok) throw Error("inconsistent expert receipt");
}

function checkDimension({ axis, object, value, unit, limit }, sections) {
  const body = sections.find(x => x.label === "尺寸初筛")?.body ?? "";
  const opening = ["柜位", "柜体", "橱柜", "预留", "开口", "空间"].includes(object);
  const expected = (opening ? "柜位" : "机身") + (axis === "宽" ? "宽" : "深");
  check(body.includes(expected));
  if (limit || opening) {
    const prefix = expected + (opening ? "" : "上限");
    const actual = body.match(new RegExp(prefix + "(\\d+(?:\\.\\d+)?)\\s*cm", "i"));
    const cm = Number(value) / (/mm|毫米/iu.test(unit) ? 10 : 1);
    check(actual && Math.abs(Number(actual[1]) - cm) < 0.00001);
  }
}

function selection(task, result) {
  const { field, options } = result;
  check(!result.reply && (!result.question_id || result.question_id === task.question) &&
    ["own", "sku", "competitor", "sibling"].includes(field));
  const requested = task.args[field];
  check(task.models.includes(requested) && (!result.requested || result.requested === requested));
  const normalize = s => s.normalize("NFKC").replace(/\s/gu, "").toUpperCase();
  const [, brand, capacity] = normalize(requested).match(/^(.+?)([1-9]\d{1,3})(?:L|升)?$/u) ?? [];
  check(brand && !explicitModels(requested).length && Array.isArray(options) &&
    options.length >= 2 && options.length <= 12);
  const version = options[0]?.version;
  check(typeof version === "string" && version.trim() && (!task.args.version || version === task.args.version) &&
    (!task.args.category_code || task.args.category_code === "REFRIGERATOR"));
  const models = options.map(item => {
    check(item?.version === version && item.category_code === "REFRIGERATOR" && typeof item.sku === "string" &&
      item.sku.trim() && typeof item.brand === "string" && normalize(item.brand) === brand &&
      typeof item.model === "string" && explicitModels(item.model)[0] === normalize(item.model) &&
      normalize(item.model).match(/^[A-Z]+-(\d+)/)?.[1] === capacity);
    return item.brand + " " + item.model;
  });
  const source = options.map(x => x.sku);
  check(new Set(source).size === source.length && new Set(models.map(normalize)).size === models.length);
  return { question: task.question, source, version, models, field, requested, followUps: [],
    report: "找到多款符合简称的机型，请回复序号，选定后继续回答原问题。",
    choices: ["建议按完整型号核对后缀，若未列出目标款，请带上完整型号重新提问。"] };
}

// Native research and decision briefs use their own evidence_paths and
// analysis_id. Never answer from record.follow_ups or source_analysis_id.
function nativeFollowUps(task, data) {
  const rows = data.follow_ups;
  if (!Array.isArray(rows) || !rows.length || rows.length > 3 ||
      !rows.every(row => typeof row?.question === "string" && row.question.trim() &&
        [...row.question].length <= 500 && typeof row.answer === "string" && row.answer.trim() &&
        [...row.answer].length <= 1200) ||
      new Set(rows.map(x => x.question)).size !== rows.length || !verifyBrief(task.tool, data)) return [];
  if (task.args.with_evidence) {
    try {
      for (const row of rows) {
        for (const ref of row.evidence_refs) resolvePointer(data, data.evidence_paths[ref]);
      }
    } catch { return []; }
  }
  return rows.map(({ question, answer }) => ({ question, answer }));
}

function verifyNativeSources(task, result, brief) {
  const { record, records, events, scope, category_code: category } = result;
  check(category && scope?.category_code === category);
  if (["BA-05", "CR-07"].includes(task.question)) {
    // make_decision orders own studies first. A BA-05 comparison can name a
    // reference model without a competitor event log. CR-07 can have no own hits.
    const reverse = task.question === "CR-07";
    const peers = reverse || task.args.reference_model ? 1 : 0;
    check(Array.isArray(records) && records.length === brief.subjects.length - peers &&
      records.every((row, index) => row?.identity?.model === brief.subjects[index]) &&
      (reverse ? events?.competitor?.model === brief.subjects.at(-1) : events == null));
  } else {
    check(record?.analysis_id === result.source_analysis_id && record?.version === result.version &&
      record.scope && ["category_code", "instance", "source_id", "project_id", "snapshot", "fact_manifest_hash"]
        .every(key => record.scope[key] === scope[key]));
  }
  for (const row of [...brief.sections, ...brief.options]) {
    for (const ref of row.evidence_refs) resolvePointer(result, result.evidence_paths[ref]);
  }
}

export function accept(task, input) {
  if (task.study && input?.status !== "choose_model") return acceptStudy(task, input);
  const { data: result, verify, authorized } = inspectReceipt(task, input);
  if (task.study) return selection(task, result);
  const preview = result.status === "choose_model";
  const brief = verifyBrief(task.tool, preview ? result : { ...result, follow_ups: [] });
  check(brief && brief.question === task.question && (!task.args.version || brief.version === task.args.version));
  if (brief.models.length) {
    const requested = task.args[brief.field];
    const normalize = s => s?.replace(/\s/gu, "").toUpperCase();
    check(brief.requested && normalize(requested) === normalize(brief.requested) && task.models.includes(requested));
    return { ...brief, requested };
  }
  check(brief.sections && (!task.args.focus || brief.focus === task.args.focus));
  if ((authorized && task.args.with_evidence) || result.record != null || result.records != null || result.events != null) {
    verifyNativeSources(task, result, brief);
  }
  const subjects = brief.subjects.map(x => x.toUpperCase());
  const exact = task.subjects?.map(x => x.model.toUpperCase()) ?? explicitModels(task.prompt);
  check(exact.every(x => subjects.includes(x)) && new Set(subjects).size === subjects.length);
  const remaining = subjects.filter(s => !exact.includes(s));
  for (const model of task.models.filter(m => !exact.includes(m))) {
    const [, brand, capacity] = model.toUpperCase().match(/^(.+?)\s*(\d{2,4})/) ?? [];
    const matches = remaining.filter(s => capacity && s.match(/^[A-Z]+-(\d+)/)?.[1] === capacity &&
      brief.report.toUpperCase().includes(brand + " " + s));
    check(matches.length === 1);
    remaining.splice(remaining.indexOf(matches[0]), 1);
  }
  if (task.question !== "CR-07" || task.models.length > 1) check(subjects.length === task.models.length);
  if (task.required.includes("成交")) check(["comparison", "transactions"].includes(brief.focus));
  if (task.required.includes("选购")) check(["comparison", "selection"].includes(brief.focus));
  if (task.conditions.channels.length === 1 && (task.question === "CR-05" || task.required.includes("成交"))) {
    check(brief.report.includes(task.conditions.channels[0]));
  }
  if (task.required.includes("原榜")) check(["rankings", "coverage"].includes(brief.focus));
  if (task.required.includes("尺寸")) checkDimension(task.conditions.dimension, brief.sections);
  if (verify()) brief.followUps = nativeFollowUps(task, result);
  return brief;
}

export function continueWith(prior, selected) {
  if (!prior.binding) return;
  check(prior.models.includes(selected) && prior.binding.models.includes(prior.requested));
  const [model] = explicitModels(selected);
  const resume = { id: prior.binding.id, question: prior.question, version: prior.version,
    models: prior.binding.models.map(x => x === prior.requested ? model || selected : x) };
  if (prior.binding.studyPicks) {
    check(model && Array.isArray(prior.source) && prior.source.length === prior.models.length);
    resume.studySequence = prior.binding.studySequence;
    resume.studyScopes = prior.binding.studyScopes;
    resume.studyPicks = [...prior.binding.studyPicks, { field: prior.field, model, label: selected,
      sku: prior.source[prior.models.indexOf(selected)] }];
  }
  return resume;
}

// One immutable primary read per decision. A timeout, an invalid answer or a data
// gap must not cause a second question to take its place.
export async function dispatch(prompt, signal, ops, resume) {
  const subjects = ops.lookup ? await confirmSubjects(prompt, ops.lookup) : [];
  if (ops.purpose && !resume && !ops.modules) {
    const brief=await answerPurpose(prompt,subjects,signal,ops);
    if (brief) return brief;
  }
  const task = await planConfirmed(prompt, subjects, ops.classify, resume, ops.modules);
  if (task.review) return answerBrandReview(task, signal, ops, runOne);
  if (task.additional) return answerJoint(task, signal, ops, runOne);
  return runOne(task, signal, ops);
}

// Internal only. Chat dispatch and selection continuations cannot opt in.
async function confirmed(prompt, signal, ops, confirmation, authorize) {
  const { read, modules, pick } = ops;
  const ticket = await authorize(prompt, signal, read, confirmation);
  const task = await plan(prompt, undefined, undefined, modules, ticket);
  return runOne(task, signal, { read, pick });
}

export function dispatchConfirmedPricing(prompt, signal, ops, confirmation) {
  return confirmed(prompt, signal, ops, confirmation, pricingTicket);
}

export function dispatchConfirmedPromotion(prompt, signal, ops, confirmation) {
  return confirmed(prompt, signal, ops, confirmation, promotionTicket);
}

// Internal caller supplies two independent approvals. Chat never invokes this.
export function dispatchConfirmedOffers(signal, ops, confirmations) {
  return confirmedOffers(confirmations, signal, ops, dispatchConfirmedPromotion, dispatchConfirmedPricing);
}

export function dispatchConfirmedPortfolio(prompt, signal, ops, confirmation) {
  return confirmed(prompt, signal, ops, confirmation, portfolioTicket);
}

async function runOne(planned, signal, { read, pick, decision }) {
  const task = { ...planned, args: structuredClone(planned.args) };
  if (!task.study) task.args.with_evidence = true;
  const { prompt } = task;
  signal.throwIfAborted();
  // read is the authorized transport, never a derived page cache. Preserve
  // the request across retries, even when the transport mutates its argument.
  const fetchReceipt = () => read(task.tool, structuredClone(task.args), signal);
  let data, retried = false;
  try {
    data = await fetchReceipt();
  } catch (error) {
    signal.throwIfAborted();
    if (!["ECONNRESET", "EPIPE"].includes(error.cause?.code ?? error.code)) throw error;
    retried = true;
    data = await fetchReceipt();
  }
  signal.throwIfAborted();
  const bound = accept(task, data);
  let draft = "", presentationFailure;
  if (!bound.models.length && !(decision && task.weekly)) {
    try {
      const payload = task.study ? {
        prompt, study: task.question, report: bound.report,
        options: bound.options.map(x => x.label + "　" + x.body),
        actions: [...bound.choices], questions: bound.followUps.map(x => x.question),
      } : { prompt, report: bound.report, choices: typeof data.selection_hint === "string" &&
        (bound.followUps.length || !data.follow_ups?.length) ? data.selection_hint : "" };
      draft = await pick(task.skill, payload, signal);
    } catch (error) {
      // The study has passed all checks. A failed optional choice may use
      // the existing default order, never substitute another study or text.
      if (!error.stage) throw error;
      presentationFailure = error.stage;
    }
    signal.throwIfAborted();
  }
  const answer = renderAnswer(bound, draft);
  const result = { ...answer, retried, presentationFailure, binding: { id: task.id, models: task.models, via: task.via,
    tool: task.tool, skill: task.skill, required: task.required } };
  if (task.study && answer.models.length) {
    result.binding.studyPicks = task.study.picks;
    result.binding.studySequence = task.study.sequence;
    result.binding.studyScopes = selectionScopes(task, answer.version);
  }
  const reviewed = decision ? await decision(task, data, result, signal) : result;
  return bindFollowUps(task, data, bound, reviewed);
}

export function classifier(complete) {
  return async prompt => {
    const json = await complete("catforge-expert-routing", { prompt });
    try { return JSON.parse(json.replace(/^```(?:json)?\s*|\s*```$/gu, "")); }
    catch { throw new Clarify("请补充完整型号，并说明需要分析的内容。"); }
  };
}
