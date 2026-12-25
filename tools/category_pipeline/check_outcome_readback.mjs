// Black-box comparison check. Never pass expected labels into the expert functions.
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
import {compareValues,outcomeTexts} from "../openclaw/manager-answer/value-comparison.mjs";

const {products,axes,directions}=JSON.parse(readFileSync(0,"utf8"));
const result=[];
for (const [s,t,rows] of directions) {
  const raw = [s,t].flatMap(sku=>products[sku].map(r=>({...r,sku})));
  const sources = Object.fromEntries(raw.map((r,i)=>["V"+i,r]));
  const ctx={sources,axes,products,scope:{sku:s}};
  const before=compareValues(ctx,t);
  const after=compareValues({...ctx,outcomes:{[t]:rows}},t);
  const ids=xs=>xs.map(id=>sources[id].evidence_id);
  const render=outcomeTexts(after,sources);
  const found=[];
  for (const r of rows) {
    if (r.axis) {
      const old=before.shared.find(p=>p.code===r.axis);
      assert.deepEqual(ids(old.example),[...r.left,...r.right]);
      const now=after.shared.find(p=>p.code===r.axis);
      assert.equal(Boolean(now),["D","P"].includes(r.match));
      if (now) assert.deepEqual(ids(now.example),ids(old.example));
    } else {
      const i=after.outcomes.findIndex(x=>x.reasons[0]===r.reasons[0] && x.reasons[1]===r.reasons[1]);
      assert.equal(i>=0,r.match!=="S");
      if (i>=0) {
        const line=after.outcomes[i];
        assert.equal(line.match,r.match);
        assert.deepEqual(ids(line.left),r.left);
        assert.deepEqual(ids(line.right),r.right);
        assert.ok(render[i].refs.every(id=>render[i].text.includes(sources[id].value)));
      }
      found.push([r.reasons,r.match,i>=0]);
    }
  }
  result.push([s,t,found,before.shared.filter(r=>r.example).length,after.shared.length]);
}
process.stdout.write(JSON.stringify(result));
