import { researchView } from "./decision-facts.mjs";
import { counterChecks } from "./counterevidence.mjs";
import { describe } from "./action-options.mjs";
import { comparable } from "./value-comparison.mjs";
import { useEvidence, rationale } from "./operating-brief.mjs";

const priorities = {
  defend:"守住现有优势", recover:"优先解决相对走弱", verify:"先确认变化能否持续",
  test:"准备小范围验证",
};
const outcomes = {keep:"维持", limit:"收窄", change:"改判", pending:"待核"};

const actions = {
  observe: "守住当前方案。下一完整周核实对外份额和组合销额是否保持。",
  terms: "保护组合，按同渠道、同权益验证两款的购买理由。",
  supply: "核查本款与同组的可售天数、库存及活动记录，分清共同波动和本款异常。",
  sample: "等待补齐缺报或下一完整周，用相同名单确认变化能否持续。",
  rival: "核对外部对手同权益下的有效价差及双方份额，确认压力是否持续。",
  message: "只准备同价同权益的单项表达对照。核准客群、原文与实物后再试，转化不升或组合受损就撤回。",
  price: "只评估小范围试价。先核准官方现价、权益、成本及毛利线，组合份额或毛利受损即撤回。",
};

function check(ok, field) {
  if (!ok) throw Error(field);
}

// Evaluate assertions at clause scope. A reviewer must be able to reject
// an exclusivity claim without being rejected for quoting the premise.
function safeInterpretation(text) {
  return text.split(/[，。；！？]/u).every(clause => {
    const claim = /独有|专属优势|独占|不具备|不支持|没有这项|缺少该|足以支撑|(?:已经|导致|造成)转单|必然/u.exec(clause);
    if (!claim) return true;
    return /(?:不能|无法|不可|不应|不足以|不等于|不代表|不写成|未能|并非|撤回|缺乏证据)[^但却而]*$/u
      .test(clause.slice(0,claim.index)) || clause.slice(claim.index).startsWith("足以支撑") &&
      clause[claim.index-1]==="不";
  });
}

function language(p, fields) {
  check(p && typeof p === "object" && !Array.isArray(p),"需要 JSON 对象");
  for (const field of fields) {
    const text = p[field];
    check(typeof text === "string" && text.trim().length >= 4 && text.length <= (field==="reason" ? 400 : 220) &&
      !/[\p{N}a-z<>\r\n\[\]{}]/iu.test(text) &&
      !/证明了|确定是|已经证实|肯定是|唯一原因|直接降价|立即(?:调价|投放|降价|涨价)/u.test(text), field);
    check(!/折价|打折|放量|失血|抢量/u.test(text),"不用折扣推断或模糊量价术语");
    check(safeInterpretation(text),
      "不得断言产品缺失、独有、转单或支付意愿，改为待验证的选购假设");
    check(!/更贵|更便宜|价(?:位|格|序|差)?(?:[高低]于|(?:更|偏|较|由|转)[高低]|反转|倒挂)|[高低]价(?:对手|同门)/u.test(text),
      "对象和价格方向由程序展示，文字只谈经营后果");
  }
}

// Model language is qualitative. Only the verified ledger can introduce numbers, models or quotes.
function references(p, context) {
  const { facts, sources, scope } = context;
  check(p && typeof p === "object" && typeof p.action === "string" && Object.hasOwn(actions,p.action), "action");
  language(p,["issue","reason","switchIf"]);
  for (const k of ["support","counter"]) check(typeof p[k] === "string" && Object.hasOwn(facts,p[k]), k);
  check(p.support !== p.counter, "counter");
  check(p.peer === null || typeof p.peer === "string" && facts[p.peer]?.kind === "peer", "peer");
  check(p.value === null || typeof p.value === "string" && sources[p.value]?.sku === scope.sku, "value");
  const rows = [facts[p.support], facts[p.counter]];
  if (p.action === "terms") check(rows.some(r => r.kind === "sibling"), "terms需要同门依据");
  if (p.action === "rival") check(p.peer, "rival需要外部对照");
  if (p.action === "message") check(p.value && sources[p.value].kind === "claim", "message需要本款厂家原文");
  return Object.fromEntries(["issue","support","counter","peer","value","action","reason","switchIf"].map(k=>[k,p[k]]));
}

export function auditProposal(item, context) {
  const {pick,priority,counter} = item;
  const {options,facts,sources} = context;
  check(typeof pick==="string" && Object.hasOwn(options,pick),"pick 只能选提供的核查编号");
  const {action,ref,trend} = options[pick];
  check(item.support===undefined || item.support===ref,"依据必须属于所选核查");
  check(item.action===undefined || item.action===action,"动作与核查依据不符");
  check(typeof priority === "string" && Object.hasOwn(priorities,priority),"priority");
  check(priority!=="recover" || trend==="持续弱","恢复需所选渠道固定组持续弱");
  check(priority!=="defend" || ["持续强","持平"].includes(trend),"守住需所选渠道有稳定依据");
  check((priority==="test")===["price","message"].includes(action),"试验限定");
  const support = ref;
  const peer = facts[ref].kind==="peer" ? ref : null;
  const value = item.quotes?.[0] ?? null;
  if (context.axes && (item.quotes?.length || action==="message")) {
    const pair = item.quotes;
    check(Array.isArray(pair) && pair.length===2 && sources[pair[0]]?.sku===context.scope.sku &&
      sources[pair[1]]?.sku===options[pick].sku && comparable(sources[pair[0]],sources[pair[1]],context.axes,
        context.outcomes?.[options[pick].sku]),
      "同题引文必须来自所选双方的共同价值方向");
  }
  check(item.peer===undefined || item.peer===peer,"引用对手错误");
  check(item.value===undefined || item.value===value,"原文引用错误");
  const p = references({...item,action,support,counter,peer,value,
    switchIf:item.switchIf ?? item.premise},context);
  return {...p,priority,pick};
}

function disposition(item) {
  check(typeof item.outcome === "string" && Object.hasOwn(outcomes,item.outcome),"outcome");
  return item.outcome;
}

function objection(item, tests) {
  language(item,["reason"]);
  check(typeof item.ref === "string" && Object.hasOwn(tests,item.ref),"ref 必须指向 checks 中的一项");
  return {outcome:disposition(item), ref:item.ref, reason:item.reason};
}

function adjudicate(item, context, first, challenge) {
  language(item,["whyFirst","ifYes","ifNo","response"]);
  check(item.ifYes!==item.ifNo,"两种核查结果应改变后续决定");
  const final = auditProposal({...item,switchIf:item.ifYes+"。"+item.ifNo},context);
  const {pick,action} = final;
  const {options,sources} = context;
  const {instead,whyFirst,ifYes,ifNo} = item;
  check(Object.keys(options).length===1 ? instead===null :
    typeof instead==="string" && Object.hasOwn(options,instead) && pick!==instead,"instead 应为另一可选项");
  const quotes = item.quotes ?? [];
  check(Array.isArray(quotes) && (quotes.length===0 || quotes.length===2),"双方原文需成对");
  if (quotes.length) {
    const subjects = [context.scope.sku,options[pick].sku];
    check(subjects[0]!==subjects[1] && quotes.every((id,i)=>typeof id==="string" &&
      sources[id]?.sku===subjects[i] && sources[id].kind==="claim"),"原文与本款或所选对象不匹配");
  }
  check(action!=="message" || quotes.length===2,"卖点试验需双方厂家原文");
  const outcome = disposition(item);
  check(item.ref === challenge.ref,"ref 必须保留反方原编号");
  const changed = first.priority !== final.priority || first.pick !== final.pick;
  if (outcome === "keep") check(!changed,"改变经营重点或核查请使用 change 或 limit");
  if (outcome === "change") check(changed,"经营重点和核查均不变时只能维持、收窄或待核");
  if (outcome === "pending") check(final.priority === "verify" &&
    !["message","price"].includes(final.action),"待核时先核实，不做试验");
  return {...final,outcome,response:item.response,ref:item.ref,instead,whyFirst,ifYes,ifNo,quotes,basis:item.basis};
}

function bindEvidence(item, context) {
  const option = context.options[item.pick];
  if (!context.brief || !option) return item;
  const record = context.brief.records[option.ref];
  const bound = useEvidence(record,item.basis ?? []);
  if (item.quotes?.length) check(JSON.stringify(item.quotes)===JSON.stringify(bound.quotes),"引文须来自 basis");
  return {...item,...bound};
}

function nextDecision(item) {
  check(!/(?:内部占比|销量占比|内部比重|双方占比)(?:上升|下降|下滑|回落|提升|提高)/u.test(item.reason),
    "双款内部方向由程序展示，请只解释选购任务或经营含义");
  for (const field of ["issue","whyFirst","ifYes","ifNo","reason"]) {
    check(!/(?:确认|复核|核实|验证|检查|核查|若|如果).{0,22}(?:去周|剔除.{0,6}周|剔除对照后|逐周复算)/u.test(item[field]),
      "去周和剔除对照已经复算，请给出尚未知的验证条件");
  }
}

function checksFor(context, proposal) {
  return counterChecks(context.stress,context.facts,proposal);
}

const visible = checks => Object.fromEntries(Object.entries(checks).map(([id,row])=>[id,row.text]));

export async function reviewDecision(context, complete, signal) {
  const {options,products,scope} = context;
  const explain = o => describe(o,o.sku===scope.sku ? null : products[o.sku],scope.goal);
  const choices = Object.fromEntries(Object.entries(options).map(([id,o])=>{
    const problem = context.brief?.records[o.ref]?.question;
    return [id,problem ? problem+" "+explain(o) : explain(o)];
  }));
  const input = {...researchView(context),choices};
  const calls = [];
  async function ask(phase, payload, validate) {
    let invalid;
    for (let attempt = 0; attempt < 2; attempt++) {
      signal.throwIfAborted();
      const start = Date.now();
      const call = {phase};
      calls.push(call);
      const body = await complete({phase,...payload,invalid},signal);
      call.durationMs = Date.now() - start;
      try {
        const parsed = JSON.parse(body.replace(/^```(?:json)?\s*|\s*```$/gu,""));
        return validate(parsed);
      } catch (err) {
      invalid = "只修复本轮选择、格式和引用。每项中文一至两句，不用数字、英文与型号。检查 " +
          (err instanceof SyntaxError ? "JSON" : err.message);
      }
    }
    throw Object.assign(Error("经营审查未通过校验"), {stage: phase});
  }

  const diagnosis = await ask("diagnose",input,item => {
    item = bindEvidence(item,context);
    const p = auditProposal(item,context);
    language(item,["premise"]);
    return {...p,premise:item.premise,basis:item.basis};
  });
  const initial = checksFor(context,diagnosis);
  const {priority,premise,support,counter,peer} = diagnosis;
  // No rationale, confidence, user prose or self-evaluation goes to the challenger.
  const {subject,market,objective,weeks,facts,comparisons,values} = input;
  const record = context.brief?.records[support];
  const challenge = await ask("challenge",{subject,market,objective,weeks,facts,comparisons,values,
    claim:{priority,premise,support,counter,peer,basis:diagnosis.basis}, checks:visible(initial)},
    item => {
      const reply = objection(item,initial);
      const test = item.test ?? null;
      const target = record ?? context.brief?.records[reply.ref];
      if (test!==null || record?.items.C1)
        check(typeof test==="string" && Object.hasOwn(target?.items ?? {},test),
          "test 用初判对照的价值编号，观察可用反查对象的价值编号或 null");
      return context.brief ? {...reply,test} : reply;
    });
  const final = await ask("decide",{...input,diagnosis,challenge,checks:visible(initial)},
    item => {
      nextDecision(item);
      return adjudicate(bindEvidence(item,context),context,diagnosis,challenge);
    });
  const combined = {...checksFor(context,final),...initial};
  const cited = new Set([support,counter,peer,final.support,final.counter,final.peer,challenge.ref]
    .filter(Boolean).map(id=>context.facts[id].sku));
  const limits = Object.entries(combined).filter(([id,row]) => id === challenge.ref || row.anchor ||
    row.sku === context.scope.sku || cited.has(row.sku) && (row.kind === "timing" || row.kind === "missing" ||
      [support,counter,peer,final.support,final.counter,final.peer].includes(id)))
    .map(([id,row])=>({id,...row}));
  const selected = options[final.pick], other = options[final.instead];
  const external = final.priority==="test" ? "仅准备受控试验" : "维持价格和页面";
  const focus = explain(selected);
  const comparison = other ? explain(other) : null;
  const quotes = final.quotes.map(id=>({id,...context.sources[id]}));
  const references = [...new Set([selected.ref,other?.ref].filter(Boolean))].map(id=>({id,...context.facts[id]}));
  const chosen = context.brief?.records[final.support];
  const reasoning = rationale(chosen,final.basis);
  // A challenger may question an observation using a real alternate pair.
  const testedRef = !record && challenge.test ? challenge.ref : support;
  const tested = context.brief?.records[testedRef];
  const objectionSource = challenge.test ? {ref:testedRef,id:challenge.test,...tested.items[challenge.test]} : null;
  return {method:"action-review-v4", diagnosis, challenge, final, calls, limits,reasoning,objectionSource,
    ...(tested?.pair && tested.pair.peer!==selected.sku ? {testedComparison:tested.pair} : {}),
    follow:chosen?.follow ?? null, valueComparison:chosen?.pair ?? null,
    selected, other, external, focus, comparison, quotes, references,
    disposition:outcomes[final.outcome], priority:priorities[final.priority],
    action:[priorities[final.priority],external,focus.split("。")[0]].join("。")+"。"+actions[final.action]};
}
