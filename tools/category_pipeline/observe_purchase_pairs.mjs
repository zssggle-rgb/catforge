// Read the deployed comparison functions without changing their input or rankings.
import {readFileSync} from "node:fs";
import {compareValues} from "../openclaw/manager-answer/value-comparison.mjs";
import {profileFor} from "../openclaw/manager-answer/purchase-index.mjs";

const {products, axes, pairs} = JSON.parse(readFileSync(0, "utf8"));
const reasons = new Map(Object.entries(products).map(([sku,p]) =>
  [sku, Object.keys(profileFor(p,"")?.uses ?? {})]));

const results = pairs.map(([s,t]) => {
  const rows = [s,t].flatMap(sku => products[sku].sources.map(row => ({...row,sku})));
  const sources = Object.fromEntries(rows.map((v,i) => ["V"+(i+1),v]));
  const pair = compareValues({sources, axes, products, scope:{sku:s}}, t);
  const shared = pair.shared.filter(x => x.example).map(x => ({
    code:x.code, refs:x.example.map((id,i) => {
      if (sources[id].sku !== [s,t][i]) throw Error("citation changed sides");
      return sources[id].evidence_id;
    })
  }));
  return {s,t,shared, hints:pair.recheck.map(r => [r.left,r.right])};
});
process.stdout.write(JSON.stringify({reasons:Object.fromEntries(reasons),results}));
