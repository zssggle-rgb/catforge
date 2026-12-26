// Two passes over private inputs. The model never receives record keys or verdict labels.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {audit} from "./business-check.mjs";

/**
 * @param {{records:object[], graph:{responses:object}, rosters?:object[]}} data
 * @param {{digest:string,body:string}[] | undefined} reviews Omit for blind request export.
 */
export async function replay({records,graph,rosters=[]},reviews) {
  const receipts=Object.values(graph.responses).filter(r=>r?.decision_inputs);
  const answers=new Map((reviews??[]).map(({digest,body})=>[digest,body]));
  assert.ok(records.length && answers.size===(reviews?.length??0),"empty sample or duplicate review");
  const requests=new Map(), results=[];
  for (const record of records) {
    const matches=receipts.filter(r=>r.analysis_id===record?.answer?.source);
    const receipt=matches.length===1 ? matches[0] : undefined;
    const roster=rosters.filter(r=>r.sku===receipt?.own?.identity?.sku &&
      r.edition===receipt?.decision_inputs?.edition && (!record.plan?.channel || record.plan.channel===r.channel));
    const result=await audit(record,receipt,roster,req=>{
      requests.set(req.digest,req);
      return answers.get(req.digest);
    });
    results.push(result);
  }
  if (reviews===undefined) return [...requests.values()].sort((a,b)=>a.digest.localeCompare(b.digest));
  assert.ok([...answers.keys()].every(k=>requests.has(k)),"unexpected review digest");
  return results;
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href===import.meta.url) {
  const [records,graph,rosters,reviews]=process.argv.slice(2);
  const read=path=>JSON.parse(readFileSync(path,"utf8"));
  const data={records:read(records),graph:read(graph),rosters:read(rosters)};
  const result=await replay(data,reviews ? read(reviews) : undefined);
  console.log(JSON.stringify(result));
  if (reviews && result.some(row=>row.status==="pending")) process.exitCode=2;
}
