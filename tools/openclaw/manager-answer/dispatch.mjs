import { plan, explicitModels, Clarify } from "./task.mjs";
import { answerJoint } from "./joint-study.mjs";
import { verifyBrief, renderAnswer } from "./contract.mjs";
import { acceptStudy } from "./study-receipt.mjs";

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

export function accept(task, result) {
  if (task.study) return result?.status === "choose_model" ? selection(task, result) : acceptStudy(task, result);
  const brief = verifyBrief(task.tool, result);
  check(brief && brief.question === task.question && (!task.args.version || brief.version === task.args.version));
  if (brief.models.length) {
    const requested = task.args[brief.field];
    const normalize = s => s?.replace(/\s/gu, "").toUpperCase();
    check(brief.requested && normalize(requested) === normalize(brief.requested) && task.models.includes(requested));
    return { ...brief, requested };
  }
  check(brief.sections && (!task.args.focus || brief.focus === task.args.focus));
  const subjects = brief.subjects.map(x => x.toUpperCase());
  const exact = explicitModels(task.prompt);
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
  return brief;
}

export function continueWith(prior, selected) {
  if (!prior.binding) return;
  check(prior.models.includes(selected) && prior.binding.models.includes(prior.requested));
  const [model] = explicitModels(selected);
  return { id: prior.binding.id, question: prior.question, version: prior.version,
    models: prior.binding.models.map(x => x === prior.requested ? model || selected : x) };
}

// One immutable primary read per decision. A timeout, an invalid answer or a data
// gap must not cause a second question to take its place.
export async function dispatch(prompt, signal, ops, resume) {
  const task = await plan(prompt, ops.classify, resume, ops.modules);
  if (task.additional) return answerJoint(task, signal, ops, runOne);
  return runOne(task, signal, ops);
}

async function runOne(task, signal, { read, pick }) {
  const { prompt } = task;
  signal.throwIfAborted();
  let data, retried = false;
  try {
    data = await read(task.tool, task.args, signal);
  } catch (error) {
    signal.throwIfAborted();
    if (!["ECONNRESET", "EPIPE"].includes(error.cause?.code ?? error.code)) throw error;
    retried = true;
    data = await read(task.tool, task.args, signal);
  }
  signal.throwIfAborted();
  const bound = accept(task, data);
  let draft = "", presentationFailure;
  if (!bound.models.length) {
    try {
      const payload = task.study ? {
        prompt, study: task.question, report: bound.report,
        options: bound.options.map(x => x.label + "　" + x.body),
        actions: bound.choices, questions: bound.followUps.map(x => x.question),
      } : { prompt, report: bound.report, choices: data.selection_hint };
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
  return { ...answer, retried, presentationFailure, binding: { id: task.id, models: task.models, via: task.via,
    tool: task.tool, skill: task.skill, required: task.required } };
}

export function classifier(complete) {
  return async prompt => {
    const json = await complete("catforge-expert-routing", { prompt });
    try { return JSON.parse(json.replace(/^```(?:json)?\s*|\s*```$/gu, "")); }
    catch { throw new Clarify("请补充完整型号，并说明需要分析的内容。"); }
  };
}
