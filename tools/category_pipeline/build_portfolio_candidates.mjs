// Read only the pinned SKU facts. No agenda, model answer or graph write.
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {portfolioCandidates} from "../openclaw/manager-answer/portfolio-candidates.mjs";

const [path,digest,goal]=process.argv.slice(2);
const raw=readFileSync(path);
if (createHash("sha256").update(raw).digest("hex")!==digest) throw Error("原始资料版本不符");
const cases=raw.toString().trim().split("\n").map(line=>JSON.parse(line).data);
for (const row of portfolioCandidates(cases,goal)) console.log(JSON.stringify(row));
