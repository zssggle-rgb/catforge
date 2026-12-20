import { plan, explicitModels, Clarify } from "./task.mjs";
import { verifyBrief, renderAnswer } from "./contract.mjs";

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

export function accept(task, result) {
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
export async function dispatch(prompt, signal, { classify, read, pick }, resume) {
  const task = await plan(prompt, classify, resume);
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
      draft = await pick(task.skill, { prompt, report: bound.report, choices: data.selection_hint }, signal);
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
