// Offline acceptance. The two readers use different instructions and never share a session.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {prepareDecisions,parseObservation} from "../openclaw/manager-answer/portfolio-decision.mjs";
import {loadPortfolioReader} from "../openclaw/manager-answer/runtime.mjs";

const hash=bytes=>createHash("sha256").update(bytes).digest("hex");
function lines(file,pin) {
  const bytes=readFileSync(file);
  assert.equal(hash(bytes),pin,"输入摘要不符");
  return bytes.toString().trim().split("\n").map(JSON.parse);
}

const [facts,fh,boards,bh,answers,ah,mode,...args]=process.argv.slice(2);
const ctx=prepareDecisions(lines(facts,fh),lines(boards,bh),lines(answers,ah));
const queue=[...[...ctx.sources.values()].map(x=>x.read),...ctx.audits.values()];
if (mode==="assemble") {
  const {organizeDecisions}=await import("../openclaw/manager-answer/portfolio-decision.mjs");
  const results=organizeDecisions(ctx,lines(...args));
  for (const result of results) console.log(JSON.stringify(result));
} else if (mode==="inspect") {
  console.log(JSON.stringify(queue.map(({id,phase,owner,channel})=>({id,phase,owner,channel}))));
} else {
  assert(mode==="live" && args[0]);
  const selected=args.slice(1);
  const jobs=selected.length?queue.filter(q=>selected.includes(q.id)):queue;
  assert(jobs.length && (!selected.length || jobs.length===selected.length));
  const run=await loadPortfolioReader(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",args[0]);
  for (const q of jobs) {
    const attempts=[];
    for (let i=0;i<2;i++) {
      let raw="";
      try {
        raw=await run(q,AbortSignal.timeout(150000));
        parseObservation(q,raw);
        attempts.push(raw);
        break;
      } catch {
        console.error(q.id,"unavailable or invalid reading",i+1);
        attempts.push(raw);
      }
    }
    console.log(JSON.stringify({phase:q.phase,id:q.id,attempts}));
  }
}
