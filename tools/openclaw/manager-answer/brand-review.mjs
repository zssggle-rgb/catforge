import { inspectReceipt } from "./follow-binding.mjs";
import { Clarify } from "./study-kit.mjs";
import { namedPrice } from "./studies/PS-03-verify.mjs";
import { verifyJoin } from "./brand-review-verify.mjs";

const labels = {"BA-01":"品牌影响","BA-02":"首查与反证","BA-03":"同期市场","PS-03":"常态价序","PS-02":"活动条件"};
const note = (label,body,importance="核查") => ({label,body,importance});
const check = value => { if (!value) throw Error("无法核对经营复盘原件。"); };

function receipt(result, task, data) {
  const scope = data.pricing_ladder ?? data;
  return {question:task.question, source:data.analysis_id, version:data.version, weekly:scope.weekly_edition.version,
    market:scope.market_edition, method:scope.method_version, schema:data.schema_version,
    revision:scope.driver_version ?? scope.change_version ?? scope.decision_version ?? data.pricing_review?.method_version,
    windows:scope.windows ?? {current:[scope.week]}, earlier:scope.earlier_window, args:task.args,
    selection:result.actionSource, retried:result.retried, presentationFailure:result.presentationFailure};
}

function priceExamples(data, risk) {
  const item = risk?.operating_review.checks[0];
  if (!item) return [];
  const group = item.reason === "persistent" && item.group_losses.length;
  const targets = group ? item.group_losses : item.losses;
  // A literal excerpt for the same SKU, never a price inferred from a
  // four-week brand average or a new authorization to run a trial.
  return targets.filter(t=>t.own).slice(0,2).map(t=>{
    const row = namedPrice(data,t.sku);
    check(row?.detail.includes(t.model));
    return {label:data.pricing_ladder.week+" 单周成交参照",body:row.detail,importance:"详情",
      evidence_refs:[...row.evidence_refs]};
  });
}

function project(id, result, examples=[]) {
  const keep = result.sections.filter(s => {
    if (["研究口径","资料与限制"].includes(s.label)) return true;
    if (id === "BA-03") return /全范围$/u.test(s.label);
    if (id === "PS-03") return s.label !== "观察缺档";
    return !["品牌范围","授权范围"].includes(s.label);
  });
  keep.push(...examples);
  const rows = keep.map(s=>({...s, importance:
    /首查与改判$|大盘与份额$/u.test(s.label) ? "重点" : "详情"}));
  if (id !== "BA-01") rows.unshift(note(labels[id],result.headline,id === "PS-03" ? "核查" : "详情"));
  const details = rows.filter(s=>s.importance === "详情");
  return [...rows.filter(s=>s.importance !== "详情"), {
    ...note(labels[id]+" · 依据与限制",details.map(s=>s.label+"　"+s.body).join("\n"),"详情"),
    evidence_refs:details.flatMap(s=>s.evidence_refs ?? []),
  }].map(row=>({...row,study:id}));
}

function compose(first, records, gaps, activity) {
  const blocks = [];
  const sources = [];
  const statuses = [...gaps];
  const checkItems = activity ? [note("活动前暂停",
    "暂不建议仅凭业绩变化发券。先核可售与库存。活动团队需另确认目标、渠道、起止日、参加与对照款、常规到手、优惠叠加、各方承担及商家预算。"
    + "促销基线固定最新四周，核价只看一个业务周。无两份相符确认，不能判断活动后倒挂或试算保额台数。"
    + "权益、毛利或供货未核、超预算、同门同价或反转均暂停。留存实付、核销与同期动作，下一等长窗口复核同款和组合净变，无反馈不判效果。")] : [];
  // Reserve enough space for all missing-goal explanations. Never clip a
  // finding or its conditions, or count an omitted study as delivered.
  for (const id of ["BA-01","BA-02","PS-03","BA-03"]) {
    const part = records.get(id);
    if (!part) continue;
    // A price excerpt selected by risk must not outlive the supporting
    // risk record if it did not fit. Standalone market prices can still fit.
    const rows = part.independent && !sources.some(s=>s.question==="BA-02") ? part.independent : part.rows;
    const next = [...blocks, ...rows];
    const bytes = Buffer.byteLength(JSON.stringify([first.headline,first.action,next.map(r=>[r.label,r.body]),checkItems,
      first.followUps.map(q=>q.question)]));
    if (id !== "BA-01" && (bytes > 15100 || next.length + checkItems.length > 22)) {
      statuses.push({question:id, status:"space", clarification:"完整依据和限制无法同卡展示，请单独核对。"});
      continue;
    }
    blocks.push(...rows);
    sources.push(part.receipt);
  }
  const sections = [...blocks.filter(r=>r.label.endsWith("首查与改判")),
    ...blocks.filter(r=>r.label.endsWith("大盘与份额")), ...checkItems,
    ...statuses.map(s=>note(labels[s.question],s.clarification)),
    ...blocks.filter(r=>r.importance === "核查"), ...blocks.filter(r=>r.importance === "详情")];
  const report = [first.headline,...sections.map(r=>r.label + "　" + r.body)].join("\n\n");
  // Do not reconstruct this object. The worker binds follow-ups by identity.
  first.binding.studies = [...records.values()].filter(r=>sources.includes(r.receipt)).map(r=>r.receipt);
  first.binding.additional = statuses;
  return {...first,sections,report,text:report+"\n\n"+first.action};
}

export async function answerBrandReview(primary, signal, ops, runOne) {
  const {intent, parts} = primary.review;
  const records = new Map(), gaps = [];
  const page = id => records.get(id)?.data;
  async function execute(task) {
    const brand = page("BA-01");
    const args = brand ? Object.freeze({...task.args,version:brand.version}) : task.args;
    const planned = {...task,args,study:{...task.study,ctx:Object.freeze({...task.study.ctx,args})}};
    let raw;
    const read = async (...params)=>{
      const input = await ops.read(...params);
      signal.throwIfAborted();
      const inspected = inspectReceipt(planned,input);
      check(inspected.authorized && inspected.verify());
      raw = inspected.data;
      if (brand) verifyJoin(brand,raw,task.question,page("BA-03"));
      return input;
    };
    const result = await runOne(planned,signal,{read,pick:ops.pick});
    signal.throwIfAborted();
    check(!result.models.length && result.source === raw.analysis_id && result.version === raw.version &&
      result.question === task.question && !result.subjects.length);
    const examples = task.question === "PS-03" ? priceExamples(raw,page("BA-02")) : [];
    records.set(task.question,{data:raw,receipt:receipt(result,planned,raw),
      rows:project(task.question,result,examples),independent:examples.length ? project(task.question,result) : null});
    return result;
  }
  const first = await execute(primary);
  for (const {id,task,missing} of parts) {
    signal.throwIfAborted();
    if (missing) {
      gaps.push({question:id,status:"missing",clarification:missing});
      continue;
    }
    try { await execute(task); }
    catch (error) {
      signal.throwIfAborted();
      gaps.push({question:id,status:"unverified",clarification:error instanceof Clarify ? error.message :
        "未取得同版同范围、证据一致的原件，只保留已核实的独立结论。"});
    }
  }
  if (intent.activity) gaps.push({question:"PS-02",status:"pending",
    clarification:(intent.duration ? "拟"+intent.duration+"，不改经营周窗。" : "")+
      "未获独立选款与活动简报确认，未计算优惠或资金。"});
  if (intent.trial) gaps.push({question:"PS-03",status:"pending",
    clarification:"未获独立试价确认，不以单周观察代替试算。"});
  return compose(first,records,gaps,intent.activity);
}
