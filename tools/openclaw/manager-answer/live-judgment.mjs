// The live path and replay share the decision and checks, not file readers,
// prompt labels, reviewers' notes, baseline answers or application credentials.
import {discoverFacts} from "./important-facts.mjs";
import {prepareChoice} from "./choice-input.mjs";
import {interpretPurpose} from "./purpose-answer.mjs";
import {judgeQuestion,judgmentMethod,questionAnswer,questionBrief} from "./question-judgment.mjs";
import {checkFacts} from "../acceptance/fact-check.mjs";
import {checkChoice} from "../acceptance/choice-check.mjs";
import {checkMarketView,checkSides,inspectJudgment,reviewRequest,reviewResult} from "../acceptance/question-check.mjs";

async function reviewed(prompt,identity,{receipt,cohorts:books=[]},run) {
  // The catalogue pins the snapshot version. Only the verified diagnosis
  // supplies its graph edition. Never overwrite a previously pinned edition.
  const plan={...identity,subjects:identity.subjects.map(s=>({edition:receipt.decision_inputs.edition,...s}))};
  const request={prompt,plan,receipt};
  const facts=discoverFacts(plan,receipt,books);
  if (checkFacts(plan,receipt,books,facts).status!=="verified") return;
  const choice=prepareChoice(request,facts);
  if (checkChoice(request,facts,choice).status!=="verified") return;
  const brief=questionBrief(choice,facts,plan.subjects,receipt);
  if (!checkMarketView(brief,receipt,books) || !checkSides(brief,choice)) return;
  const result=await judgeQuestion(brief,run);
  if (inspectJudgment(brief,result).length) return;
  const answer=questionAnswer(choice,result);
  const audit=reviewRequest(brief,answer);
  const review=reviewResult(audit,await run(audit));
  return {answer,review,rosters:facts.channels.map(c=>c.roster)};
}

export function liveJudgment(turn) {
  return async (prompt,plan,pack,signal)=>{
    let checked;
    try {
      checked=await reviewed(prompt,plan,pack,job=>turn(job,signal));
    } catch {
      // Do not retry a different question or expose a draft after failure.
      signal.throwIfAborted();
    }
    signal.throwIfAborted();
    const review=checked?.review.status??"pending";
    if (!["usable","qualify"].includes(review)) {
      const safe=await interpretPurpose(prompt,plan,pack,signal,async()=>"{}");
      safe.decision={...safe.decision,method:judgmentMethod,review};
      return safe;
    }
    const {answer,rosters}=checked;
    const subjects=plan.subjects.map(s=>s.model),sections=[...answer.sections];
    const gaps=rosters.some(x=>!["verified","out-of-scope"].includes(x));
    const limited=review==="qualify" || gaps || !!pack.missing.length;
    if (gaps) sections.push({label:"比较范围",body:"全组材料未能核齐，仅比较已核实的对象。"});
    if (pack.missing.length) sections.push({label:"资料范围",body:"部分所需依据缺失，结论只适用于已列出的材料。"});
    const headline=subjects.join(" 与 ")+" · "+(limited?"【有条件参考】":"")+answer.headline;
    const report=[headline,...sections.map(s=>s.label+"　"+s.body)].join("\n\n");
    const action=answer.action??"仅按上述条件使用。";
    return {...answer,headline,action,sections,report,subjects,models:[],followUps:[],
      text:report+"\n\n"+action,decision:{...answer.decision,review,rosters,status:limited?"limited":"reviewed"}};
  };
}
