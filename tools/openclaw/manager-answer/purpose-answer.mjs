import { decode, planPurpose } from "./purpose.mjs";
import { readPurpose } from "./purpose-evidence.mjs";

export const questions = {
  overview:"BA-06", explain:"BA-06", monitor:"CR-07", adjust:"PS-01", follow:"PS-01",
  trial:"PS-01", premium:"CS-01", message:"CS-01", copy:"CS-03",
  advantage:"PR-06", compare:"CR-06", facts:"BA-05",
};

const quantities=text=>text.match(/(?<![\w.-])\d+(?:\.\d+)?(?:[a-zA-Z]+|[%％℃])(?!\w)/gu)??[];

// Supplement a missed citation only when the literal quantity with its unit
// has exactly one source, on the subject, in the supplied product material.
// Transactions and peer claims require the model's explicit references.
function citedFacts(verdict,evidence) {
  const selected=verdict.refs.map(id=>evidence.find(f=>f.id===id));
  if (!selected.every(Boolean)) return [];
  const prose=[verdict.answer,verdict.reason,verdict.caution,verdict.next].join(" ");
  for (const term of new Set(quantities(prose))) {
    const exact=f=>quantities(f.text).includes(term);
    if (selected.some(exact)) continue;
    const matches=evidence.filter(exact);
    if (matches.length===1 && !matches[0].peer && !matches[0].channel && matches[0].kinds.includes("claim"))
      selected.push(matches[0]);
  }
  return selected;
}

function grounded(verdict,plan,{evidence,scope}) {
  if (verdict?.goal!==plan.goal || !Array.isArray(verdict.refs) ||
      !verdict.refs.length || verdict.refs.length>6) return false;
  if (verdict.refs.some(id=>typeof id!=="string")) return false;
  const selected=citedFacts(verdict,evidence);
  const peer=plan.subjects.find(x=>x.role==="competitor");
  if (!selected.length || (peer && !selected.some(f=>f.peer===peer.sku))) return false;
  const lines=[verdict.answer,verdict.reason,verdict.caution,verdict.next];
  if (!lines.every(s=>typeof s==="string" && s.trim() && s.length<=500 &&
      !/https?:\/\/|[\u0000-\u001f]/iu.test(s))) return false;
  // Inline reference groups are metadata, not market figures. Remove only
  // whole, verified citation groups, never substrings of a product code.
  const fields=["answer","reason","caution","next"];
  const inline=id=>verdict.refs.includes(id) && !plan.subjects.some(s=>s.model===id);
  const clean=lines.map(line=>line.replace(/[（(](F\d+(?:[、,， ]+F\d+)*)[)）]/gu,
    (group,ids)=>ids.match(/F\d+/g).every(inline)?"":group)
    .replace(/(?<![\w./-])F\d+(?![\w./-])/gu,id=>inline(id)?"引用资料":id).trim());
  if (clean.some(line=>!line)) return false;
  // Identical displayed values can have different trailing zeros. Reject
  // substrings (e.g. 19 inside 190) and numbers from uncited alternatives.
  const numbers=s=>(s.match(/\d+(?:\.\d+)?/g)??[]).map(Number);
  const known=new Set([scope,...selected.map(f=>f.text),...plan.subjects.map(s=>s.model)].flatMap(numbers));
  const technical=new Set(selected.filter(f=>!f.channel).flatMap(f=>quantities(f.text)));
  function supported(prose) {
    if (!numbers(prose).every(x=>known.has(x)) ||
        quantities(prose).some(q=>!/[％%]$/.test(q) && !technical.has(q))) return false;
    for (const [,value,unit] of prose.matchAll(/(\d+(?:\.\d+)?)\s*(元|台|%|％)/gu)) {
      if (!selected.some(f=>f.measures?.[unit.normalize("NFKC")]?.includes(Number(value)) ||
          (!f.channel && f.text.includes(value+unit)))) return false;
    }
    return true;
  }
  if (!supported(clean[0]) || !supported(clean[1])) return false;
  // Preserve the supported comparison when only a secondary field is unsafe.
  const omitted=fields.slice(2).filter((_,i)=>!supported(clean[i+2]));
  return {...Object.fromEntries(fields.map((name,i)=>[name,omitted.includes(name)?null:clean[i]])),
    goal:plan.goal,refs:selected.map(f=>f.id),omitted};
}

function exhibit(evidence,refs,plan) {
  const selected=evidence.filter(f=>refs.includes(f.id));
  const add=entry=>{ if (entry && !selected.includes(entry)) selected.push(entry); };
  // Always display the underlying comparison even when interpretation fails.
  if (plan.needs.some(k=>["volume","share","gap"].includes(k))) {
    for (const f of evidence) if (f.channel && (!f.peer || plan.subjects.length===2)) add(f);
  }
  // When the judgment cannot be published, retain one linked comparison
  // per peer rather than displaying unrelated isolated claims as the answer.
  if (!refs.length && plan.needs.includes("value")) {
    const shown=new Set();
    for (const f of evidence) {
      if (!f.peer || shown.has(f.peer) || !f.kinds.includes("claim") || !f.kinds.includes("value")) continue;
      add(f);
      shown.add(f.peer);
    }
  }
  for (const k of plan.needs)
    if (!selected.some(f=>f.kinds.includes(k))) add(evidence.find(f=>f.kinds.includes(k)));
  return selected;
}

export async function interpretPurpose(prompt,plan,pack,signal,complete) {
  const {subjects}=plan;
  const {scope,evidence,missing,version,source}=pack;
  const {goal,channel,anchors}=plan;
  let verdict;
  try {
    const raw=await complete({prompt,goal,channel,anchors,scope,missing,
      facts:evidence.map(({id,text})=>({id,text}))},signal);
    const candidate=decode(raw);
    verdict=grounded(candidate,plan,pack);
  } catch {
    signal.throwIfAborted();
  }
  signal.throwIfAborted();
  const chosen=exhibit(evidence,verdict?.refs??[],plan);
  const names=subjects.map(s=>s.model);
  const headline=names.join(" 与 ")+" · "+(verdict?.answer??"目前只能核对以下事实，原问的综合判断待复核。");
  const sections=[];
  if (verdict) sections.push({label:"判断依据",body:verdict.reason},{label:"适用边界",
    body:verdict.caution??"补充条件中的数值无法核实，仅保留已核对的比较。"});
  const channels=chosen.some(x=>x.channel);
  if (chosen.some(x=>!x.channel))
    sections.push({label:"产品口径",body:"只比较已收录的产品主张。未提及的能力仍待核，同一主题也可能有不同测试条件。",importance:"详情"});
  if (missing.length) {
    const gaps={share:"可比份额",volume:"销量",pressure:"竞争变化",gap:"价格",value:"购买理由",claim:"宣传证据"};
    sections.push({label:"尚缺",body:missing.map(k=>gaps[k]).join("、")+"。这部分暂无法判断。"});
  }
  if (channels) sections.push({label:"成交口径",body:scope+"。各列按上述三组时间依次对照。对手优先级仅限已比较的对象。成交均价不代表官方调价。"});
  for (const f of chosen) sections.push({label:f.channel?"交易对照":"产品资料",body:f.text,importance:"详情"});
  const report=[headline,...sections.map(s=>s.label+"　"+s.body)].join("\n\n");
  const action=verdict?.next??"保留原问题和比较范围，待判断依据核实后再决定。";
  return {question:questions[goal],version,source,models:[],subjects:names,followUps:[],headline,sections,report,
    action,text:report+"\n\n"+action,decision:{method:"business-purpose-v1",goal,refs:verdict?.refs??[],
      omitted:verdict?.omitted??[],status:verdict && !missing.length && !verdict.omitted.length?"reviewed":"limited"}};
}

export async function answerPurpose(prompt,subjects,signal,ops) {
  const plan=await planPurpose(prompt,subjects,ops.purpose,signal);
  if (!plan) return;
  signal.throwIfAborted();
  const pack=await readPurpose(plan,ops.read,signal,!!ops.judgment);
  // Let a specialist answer pairs outside the tracked pool. Never silently
  // replace an explicitly requested product with a default comparator.
  if (!pack || pack.unmatched || !pack.evidence.length) return;
  if (ops.judgment) return ops.judgment(prompt,plan,pack,signal);
  return interpretPurpose(prompt,plan,pack,signal,ops.verdict);
}
