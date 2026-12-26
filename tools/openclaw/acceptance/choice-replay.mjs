// Only offline. Bind by the confirmed scope and analysis receipt, never row number.
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {isDeepStrictEqual as same} from "node:util";
import {prepareChoice} from "../manager-answer/choice-input.mjs";
import {checkFacts} from "./fact-check.mjs";
import {checkChoice} from "./choice-check.mjs";
import {probeChoice} from "./choice-probes.mjs";

export function replayChoices(records,discovery,graph,books=[],probe=false) {
  if (!records.length) throw Error("empty sample");
  const receipts=Object.values(graph.responses).filter(x=>x?.decision_inputs);
  const review=issue=>({method:"choice-check-v1",status:"review",issues:[issue]});
  return records.map(record=>{
    try {
      const {prompt,plan}=record;
      const sku=plan.subjects.find(s=>s.role==="own").sku;
      const peer=plan.subjects.find(s=>s.role==="competitor")?.sku??null;
      const matches=receipts.filter(r=>r.own.identity.sku===sku && plan.subjects.every(s=>
        s.version===r.version && s.edition===r.decision_inputs.edition && s.category_code===r.scope.category_code));
      if (matches.length!==1) return review("binding");
      const [receipt]=matches;
      const request={prompt,plan,receipt};
      const ledgers=discovery.filter(x=>{
        const s=x?.facts?.scope;
        return s && s.source===receipt.analysis_id && s.sku===sku && s.peer===peer &&
          s.channel===(plan.channel??null) && s.goal===plan.goal;
      });
      const facts=ledgers[0]?.facts;
      if (!facts || ledgers.some(x=>x.status!=="verified" || x.issues.length || !same(facts,x.facts)))
        return review("ambiguous-ledger");
      const source=checkFacts(plan,receipt,books,facts);
      if (source.status!=="verified") return {...review("source"),source};
      const candidate=prepareChoice(request,facts);
      const check=checkChoice(request,facts,candidate);
      if (check.status!=="verified") return check;
      if (!probe) return {...check,candidate};
      const probes=probeChoice(request,facts,candidate);
      return {...(probes.every(p=>p.pass)?check:review("probe")),candidate,probes};
    } catch {
      return review("input");
    }
  });
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href===import.meta.url) {
  const [records,discovery,graph,books]=process.argv.slice(2).filter(x=>x!=="--probe");
  const read=file=>JSON.parse(readFileSync(file,"utf8"));
  const rows=replayChoices(read(records),read(discovery),read(graph),
    books ? readFileSync(books,"utf8").trim().split("\n").map(JSON.parse) : [],process.argv.includes("--probe"));
  console.log(JSON.stringify(rows));
  if (rows.some(r=>r.status!=="verified")) process.exitCode=2;
}
