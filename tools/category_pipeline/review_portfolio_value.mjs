// Blindly review frozen plans or independent controls. No proposals or labels in a request.
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {loadReview} from "../openclaw/manager-answer/runtime.mjs";
import {fingerprint} from "../openclaw/manager-answer/operating-case.mjs";
import {comparisonReader} from "../openclaw/manager-answer/portfolio-evidence.mjs";
import {portfolioCase} from "../openclaw/manager-answer/portfolio-judgment.mjs";
import {valueFacts,valueMethod,parseImpact} from "../openclaw/manager-answer/portfolio-value.mjs";

const [root,...args]=process.argv.slice(2);
function pinned(){
  const raw=readFileSync(args.shift());
  if(createHash("sha256").update(raw).digest("hex")!==args.shift()) throw Error("版本不符");
  return raw.toString().trim().split("\n").map(s=>JSON.parse(s));
}
const agenda=pinned(),reader=comparisonReader(pinned().map(v=>v.data),agenda);
const review=await loadReview(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",root);
for(const {result:{input,plan}} of pinned()){
  const row=agenda.find(x=>x.key===input);
  if(!row) throw Error("未知版本");
  const facts=valueFacts(row,portfolioCase(agenda,row),reader);
  if(!facts.total || !plan){
    console.log(JSON.stringify({input,skipped:true}));
    continue;
  }
  const calls=[];
  let verdict=null,invalid;
  for(let attempt=0;attempt<2;attempt++){
    const request={method:valueMethod,phase:"audit",facts,plan,invalid};
    const raw=await review(request,AbortSignal.timeout(150000));
    calls.push({input:fingerprint(request),raw});
    try{
      verdict=parseImpact(JSON.parse(raw.trim().replace(/^```(?:json)?\s*|\s*```$/gu,"")),plan);
      break;
    }catch(e){invalid=e instanceof SyntaxError?"请只输出JSON":e.message;}
  }
  console.log(JSON.stringify({input,source:fingerprint(plan),calls,verdict}));
}
