// Run on a private, sealed ledger. Plans contain no draft, verdict or expected findings.
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {discoverFacts} from "../manager-answer/important-facts.mjs";
import {checkFacts} from "./fact-check.mjs";

export function replayFacts(plans,graph,books) {
  if (!plans.length) throw Error("empty sample");
  const records=Object.values(graph.responses).filter(r=>r?.decision_inputs);
  return plans.map(plan=>{
    const sku=plan.subjects.find(p=>p.role==="own")?.sku;
    const candidates=records.filter(r=>r.own.identity.sku===sku && plan.subjects.every(s=>
      s.version===r.version && s.category_code===r.scope.category_code && s.edition===r.decision_inputs.edition));
    if (candidates.length!==1) return {status:"review",issues:["binding"]};
    const [receipt]=candidates;
    try {
      const facts=discoverFacts(plan,receipt,books);
      return {...checkFacts(plan,receipt,books,facts),facts};
    } catch {
      return {status:"review",issues:["input"]};
    }
  });
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href===import.meta.url) {
  const [records,graph,books]=process.argv.slice(2);
  const read=file=>JSON.parse(readFileSync(file,"utf8"));
  const rows=replayFacts(read(records).map(r=>r.plan),read(graph),
    books ? readFileSync(books,"utf8").trim().split("\n").map(JSON.parse) : []);
  console.log(JSON.stringify(rows));
  if (rows.some(r=>r.status!=="verified")) process.exitCode=2;
}
