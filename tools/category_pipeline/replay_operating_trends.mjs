// Internal offline QA only. No model, graph service or network access.
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {recentChange,trendFacts} from "../openclaw/manager-answer/operating-trends.mjs";
import {portfolioFacts} from "../openclaw/manager-answer/operating-portfolio.mjs";
import {portfolioInputs} from "../openclaw/manager-answer/portfolio-input.mjs";
import {verify} from "../openclaw/manager-answer/studies/BA-06-verify.mjs";

if (["portfolio","portfolio-input"].includes(process.argv[2])) {
  const [file,pin]=process.argv.slice(3);
  const raw=readFileSync(file);
  if (createHash("sha256").update(raw).digest("hex")!==pin) throw Error("诊断批次不符");
  const data=raw.toString().trim().split("\n").map(line=>JSON.parse(line).data);
  for (const d of data) verify(d,{args:{view:"diagnosis",lookup:"model",own:d.own.identity.model,
    sibling:d.sibling?.model,version:d.version,category_code:d.scope.category_code}});
  const build=process.argv[2]==="portfolio" ? portfolioFacts : portfolioInputs;
  for (const group of build(data)) console.log(JSON.stringify(group));
} else {
  const {cases,history}=JSON.parse(readFileSync(0,"utf8"));
  const boards=cases.map(({scope,inputs})=>({scope,trends:trendFacts(inputs,scope)}));
  const segments=history.map(({a,b,weeks})=>{
    // Deliberately hide the validation period from the generator.
    const base=a.map((n,i)=>n+b[i]);
    return recentChange(a,base,weeks);
  });
  console.log(JSON.stringify({boards,segments}));
}
