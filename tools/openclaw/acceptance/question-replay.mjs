// Sealed-file adapter. Only prepare and score see file paths. Inference
// processes read filtered inputs through stdin and receive no MCP credentials.
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {isDeepStrictEqual as same} from "node:util";
import {questionBrief,judgeQuestion,questionAnswer,digest} from "../manager-answer/question-judgment.mjs";
import {checkMarketView,checkSides,inspectJudgment,isReviewRequest,reviewRequest,reviewResult} from "./question-check.mjs";
import {offlineModel} from "./business-judge.mjs";
import {replayChoices} from "./choice-replay.mjs";

export function prepareQuestions(questions,discovery,graph,books,choices) {
  const checks=replayChoices(questions,discovery,graph,books);
  return questions.map(({prompt,plan},i)=>{
    const {candidate,status}=checks[i];
    if (status!=="verified" || !choices.some(c=>c.status==="verified" && same(c.candidate,candidate)))
      throw Error("unverified choice");
    const ledger=discovery.find(d=>d.facts && digest(d.facts)===candidate.ledger).facts;
    const receipt=Object.values(graph.responses).find(r=>r?.analysis_id===candidate.problem.scope.source && r.decision_inputs);
    const brief=questionBrief(candidate,ledger,plan.subjects,receipt);
    if (!checkMarketView(brief,receipt,books)) throw Error("market binding");
    if (!checkSides(brief,candidate)) throw Error("comparison binding");
    if (brief.prompt!==prompt) throw Error("question");
    return {brief,scope:candidate.problem.scope,token:digest(candidate)};
  });
}

export async function writeQuestion({brief,scope,token,prior=[]},run) {
  const events=[];
  const saved=new Map(prior.map(e=>[e.phase,e]));
  if (saved.size!==prior.length) throw Error("duplicate turn");
  const result=await judgeQuestion(brief,async request=>{
    const sealed=saved.get(request.phase);
    if (sealed && sealed.digest!==request.digest) throw Error("stale turn");
    const reply=sealed??await run(request);
    events.push({phase:request.phase,...reply});
    return reply;
  });
  if (prior.some(e=>!events.some(x=>same(x,e)))) throw Error("stale turn");
  const issues=inspectJudgment(brief,result);
  const answer=result.verdict?questionAnswer({problem:{scope,mode:brief.mode}},result):null;
  return {token,result,issues,answer,events};
}

// A transport failure can be resumed without resampling any prior opinion.
// A completed turn with an unusable response remains available for audit.
export function resumeInputs(inputs,rows) {
  if (inputs.length!==rows.length) throw Error("sample");
  return inputs.map((task,i)=>{
    const row=rows[i];
    if (row.index!==i || row.token!==task.token) throw Error("crossed");
    return {...task,prior:row.events};
  });
}

// Rebind to the exact sealed question, including duplicate occurrences.
export function assembleReviews(inputs,written,baseline) {
  if (inputs.length!==written.length || inputs.length!==baseline.length) throw Error("sample");
  return inputs.map(({brief,token},i)=>{
    const {answer,result,issues}=written[i],old=baseline[i];
    if (token!==written[i].token || !same(issues,inspectJudgment(brief,result)) ||
        old.prompt!==brief.prompt || old.plan.goal!==brief.goal ||
        old.answer.source!==inputs[i].scope.source || old.answer.version!==inputs[i].scope.version ||
        (old.plan.channel??null)!==brief.channel || old.plan.subjects.find(s=>s.role==="own")?.sku!==brief.sku ||
        (old.plan.subjects.find(s=>s.role==="competitor")?.sku??null)!==brief.peer) throw Error("crossed");
    if (answer && !same(answer,questionAnswer({problem:{scope:inputs[i].scope,mode:brief.mode}},result)))
      throw Error("answer");
    return {previous:reviewRequest(brief,old.answer),current:answer?reviewRequest(brief,answer):null,issues};
  });
}

const read=path=>JSON.parse(readFileSync(path,"utf8"));
const lines=path=>readFileSync(path,"utf8").trim().split("\n").filter(Boolean).map(s=>JSON.parse(s));
const send=x=>console.log(JSON.stringify(x));

async function batch(mode,root) {
  const run=await offlineModel(root);
  const jobs=read(0).map((task,index)=>({task,index}));
  async function worker() {
    while (jobs.length) {
      const {task,index}=jobs.shift();
      try {
        if (mode==="review" && !isReviewRequest(task)) throw Error("review binding");
        const item=mode==="write"?await writeQuestion(task,run):await run(task);
        send({index,...item});
      } catch { send({index,status:"pending"}); }
    }
  }
  // A writing job has up to two simultaneous independent turns.
  await Promise.all(Array.from({length:mode==="write"?2:4},worker));
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href===import.meta.url) {
  const [mode,...files]=process.argv.slice(2);
  if (mode==="prepare") {
    const [questions,discovery,graph,books,choices]=files;
    send(prepareQuestions(read(questions),read(discovery),read(graph),lines(books),read(choices)));
  } else if (mode==="resume") {
    send(resumeInputs(read(files[0]),lines(files[1]).sort((a,b)=>a.index-b.index)));
  } else if (mode==="write" || mode==="review") await batch(mode,files[0]);
  else if (mode==="requests" || mode==="score") {
    const [inputs,written,old,replies]=files;
    const packets=read(inputs),completed=lines(written).sort((a,b)=>a.index-b.index);
    for (const [i,task] of resumeInputs(packets,completed).entries()) {
      const replay=await writeQuestion(task,()=>{throw Error("missing");});
      if (!same(replay.result,completed[i].result)) throw Error("unreproducible turn");
    }
    const rows=assembleReviews(packets,completed,read(old));
    const jobs=rows.flatMap(r=>[r.previous,r.current]).filter(Boolean);
    if (mode==="requests") send(jobs.sort((a,b)=>a.digest.localeCompare(b.digest)));
    else {
      const results=lines(replies).sort((a,b)=>a.index-b.index);
      const tasks=jobs.slice().sort((a,b)=>a.digest.localeCompare(b.digest));
      if (results.length!==tasks.length || results.some((r,i)=>r.index!==i)) throw Error("reviews");
      const lookup=new Map(tasks.map((task,i)=>[task,reviewResult(task,results[i])]));
      send(rows.map(r=>({previous:lookup.get(r.previous),current:r.issues.length?{status:"pending"}:
        lookup.get(r.current)??{status:"pending"},issues:r.issues})));
    }
  } else throw Error("mode");
}
