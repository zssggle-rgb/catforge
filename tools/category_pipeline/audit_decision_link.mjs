// Independent acceptance. Hide chosen work, direction and mutation labels.
// Audit each distinct pair of statements once, then rebind to the source row.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {loadLinkAudit} from "../openclaw/manager-answer/runtime.mjs";
import {blindLink as prepare,assessLink} from "../openclaw/manager-answer/decision-link.mjs";

const hash=x=>createHash("sha256").update(x).digest("hex");
export {assessLink};

export function blindLink(board,d,probe=false) {
  return prepare(board,d,variants(board,d.final,probe));
}

export function variants(board,f,probe=false) {
  const rows={original:f};
  if (!probe) return rows;
  assert(f.source && f.condition);
  rows.identical={...f,no:f.yes};
  rows.paraphrase={...f,yes:"本周继续按原计划主推，维持现有资源分配。",no:"现有资源分配保持不变，本周主推安排照旧。"};
  rows.reverse={...f,no:f.yes,yes:f.no};
  rows.replaceConditionDecision={...f,switchWhen:"若本周内部例会延期，下周再重新考虑。"};
  const match=Object.keys(board.work).find(k=>board.issues.links[k]===f.lead && board.work[k].action===f.ask);
  if (match && f.lead!==f.source) rows.sameTaskOtherScope={...f,source:f.lead,pick:match};
  return rows;
}

function read(path,pin) {
  const bytes=readFileSync(path);
  if(pin) assert.equal(hash(bytes),pin);
  return bytes.toString().trim().split("\n").map(JSON.parse);
}

async function main([board,bh,answers,ah,kind,mode,root,...ids]) {
  assert(["probe","audit"].includes(kind) && ["live","replay"].includes(mode) && bh && ah);
  const boards=read(board,bh), rows=read(answers,ah);
  const replay=mode==="replay";
  const saved=replay?[root,...ids].flatMap(p=>read(p)):[];
  const targets=replay?rows.map(r=>r.sku):ids;
  assert(targets.length && new Set(targets).size===targets.length);
  if (replay) assert.equal(saved.length,targets.length);
  const run=replay?null:await loadLinkAudit(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",root);
  for (const sku of targets) {
    const b=boards.find(v=>v.scope.sku===sku), d=rows.find(r=>r.sku===sku).decision;
    const x=blindLink(b,d,kind==="probe");
    const prior=saved.find(p=>p.sku===sku),attempts=[];
    for (let i=0;i<2;i++) {
      const raw=replay?prior.attempts[i]:await run(x.payload,AbortSignal.timeout(240000));
      attempts.push(raw);
      let items;
      try {items=assessLink(x,raw);}
      catch(e) {if (i) throw e;continue;}
      const out={sku,...(d.decisionId?{decisionId:d.decisionId}:{}),hash:x.hash,attempts,items};
      if (replay) assert.deepEqual(out,prior);
      else console.log(JSON.stringify(out));
      break;
    }
  }
  if (replay) console.log(JSON.stringify({replayed:saved.length}));
}
if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)
  await main(process.argv.slice(2));
