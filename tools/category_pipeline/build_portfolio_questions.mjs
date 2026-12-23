// Read facts only. Original judgments and any audit labels stay out of the index.
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {portfolioQuestions} from "../openclaw/manager-answer/portfolio-questions.mjs";

const args=process.argv.slice(2);
function pinned() {
  const raw=readFileSync(args.shift());
  if(createHash("sha256").update(raw).digest("hex")!==args.shift()) throw Error("输入摘要不符");
  return raw.toString().trim().split("\n").map(line=>JSON.parse(line));
}
const inputs=pinned().map(r=>r.data),agenda=pinned(),candidates=pinned();
for(const book of portfolioQuestions(inputs,agenda,candidates,args.shift())) console.log(JSON.stringify(book));
