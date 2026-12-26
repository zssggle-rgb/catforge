import { checkChannelScope, hasUnresolvedVariant, withSubjects, outsideProducts, weeklySubject } from "./study-kit.mjs";

// A goal describes the deliverable. Evidence can serve several goals, and
// does not imply an action, a forecast or authorisation to run an experiment.
const business = ["volume","share","gap","pressure"];
const goals = {
  overview: [...business,"value"], adjust: [...business,"value"], follow: [...business,"value"],
  trial: [...business,"value"], premium: ["gap","claim","value"], monitor: [...business,"value"],
  explain: business, advantage: ["claim","value"], message: ["claim","value"], copy: ["claim","value"],
  compare: ["value"], facts: [],
};
const available = new Set(Object.values(goals).flat());

export function decode(raw) {
  return JSON.parse(raw.trim().replace(/^\x60{3}(?:json)?\s*|\s*\x60{3}$/gu,""));
}

function standard(prompt) {
  if (!weeklySubject(prompt)) return;
  const goal = /威胁/u.test(prompt) ? "monitor" : /价格/u.test(prompt) ? "adjust" :
    /卖点/u.test(prompt) ? "message" : /优势/u.test(prompt) ? "advantage" : "overview";
  if (goal!=="overview") return {goal, anchors:[prompt], facts:[]};
}

// Explicit calculations, store filters, arbitrary periods, selections and
// specialist studies keep their original confirmation/validation paths.
export async function planPurpose(prompt, subjects, route, signal) {
  if (subjects.filter(s=>s.role==="own").length!==1 || subjects.length>2 || !route ||
      withSubjects(subjects,()=>hasUnresolvedVariant(prompt))) return;
  const text=withSubjects(subjects,()=>outsideProducts(prompt));
  const channels=[...new Set(text.match(/(?:平台|专业)电商/gu))];
  if (channels.length>1 || /[%％]|\d|京东|天猫|淘宝|自营|拼多多|抖音|快手|线下|经营五问|经营诊断|(?:只看|仅看|按|限定)(?:上|本|这|前)周/u.test(text)) return;
  try { checkChannelScope(text); } catch { return; }
  const channel=channels[0]??null;
  const fixed=withSubjects(subjects,()=>standard(prompt));
  let choice=fixed;
  if (!choice) {
    try {
      choice=decode(await route({prompt,channel,products:subjects.map(({model,role})=>({model,role})),
        allowedGoals:[...Object.keys(goals),"delegate"],allowedFacts:[...available]},signal));
    } catch {
      signal.throwIfAborted();
      return;
    }
  }
  if (typeof choice?.goal!=="string" || !Object.hasOwn(goals,choice.goal)) return;
  const {anchors,facts=[]}=choice;
  // Choice and strengths share an evidence axis. The authorised comparison
  // scope decides whether this is a pair or a broader market comparison.
  const goal=["compare","advantage"].includes(choice.goal)
    ? (subjects.length===2?"compare":"advantage") : choice.goal;
  if (!Array.isArray(anchors) || !anchors.length || anchors.length>10 ||
      anchors.some(x=>typeof x!=="string" || !x.trim() || !prompt.includes(x)) ||
      !Array.isArray(facts) || !facts.every(k=>available.has(k))) return;
  const needs=[...new Set([...goals[goal],...facts])];
  if (needs.includes("pressure")) {
    for (const key of ["volume","share"]) if (!needs.includes(key)) needs.push(key);
  }
  if (!needs.length) return;
  return {goal,anchors,needs,channel,subjects,via:fixed?"standard":"semantic"};
}
