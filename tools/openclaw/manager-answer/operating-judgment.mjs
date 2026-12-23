import {blindLink,assessLink,contrast} from "./decision-link.mjs";
import {observations} from "./operating-priority.mjs";
import {fingerprint,modelCase} from "./operating-case.mjs";
import {reviewWindow} from "./operating-choices.mjs";

const priorities={first:"本周优先",parallel:"并行推进",watch:"有条件观察"};
const effects={keep:"优先原方案",parallel:"建议并行",replace:"优先替代方案",unknown:"证据不足"};
const replies={accept:"采纳",partial:"部分采纳",decline:"不采纳"};
const links={decision:"决定前核实",timing:"核实时机",parallel:"并行排障",context:"补充解释",none:"无需前置核查"};
const trial=w=>["price","message"].includes(w?.action);
const external=w=>trial(w) ? "仅准备受控试验" : "维持价格和页面";
const check=(condition,why)=>{if (!condition) throw Error(why);};
const has=(dict,key)=>typeof key==="string" && Object.hasOwn(dict,key);
function sentences(item,keys) {
  for (const k of keys) {
    const s=item[k];
    check(typeof s==="string" && s.trim().length>=6 && s.length<=300 &&
      !/[<>\r\n]/u.test(s) && !/立即降价|直接调价|已经证实|必然导致|确定转单|消费者愿意多付/u.test(s),
      k+" 用具体短句，不下因果或执行指令");
  }
}

function choose(board,p) {
  const {lead,source,ask}=p;
  const none=p.relation==="none";
  check(has(links,p.relation),"明确核查与经营安排的关系");
  if(none) check([source,ask,p.condition,p.yes,p.no].every(x=>x===null),"无核查时五项均填 null");
  const matches=Object.keys(board.work).filter(k=>board.issues.links[k]===source && board.work[k].action===ask);
  check(none || matches.length===1,"source 和 ask 必须使用同一行提供的范围与核查类型");
  const pick=none?null:matches[0], w=board.work[pick]??board.evidence[lead];
  const own=board.scope.sku;
  check(Array.isArray(p.basis) && p.basis.length<=5 && p.basis.every(id=>has(board.evidence,id)),
    "basis 最多五个已有证据");
  const basis=[...new Set([lead,...(none?[]:[source]),...p.basis])];
  const proof=basis.map(id=>board.evidence[id]);
  if (w.action==="value" || w.action==="message") {
    check(proof.some(e=>e.sku===w.sku && e.keys?.length &&
      (!e.applicable || e.applicable.some(v=>v.channel===w.channel))),"请引用所选对照适用的具体购买理由");
  }
  for (const e of proof) if (e.kind==="premium") {
    const channels=e.sku===w.sku ? [w.channel] :
      [...basis,p.other,p.cross].map(id=>board.evidence[id]).filter(v=>v?.kind==="pair" && v.sku===e.sku).map(v=>v.channel);
    check(e.applicable?.some(p=>channels.includes(p.channel)),"升级假设须对应引用的配对及适用渠道");
  }
  if (trial(w)) check(w.sku!==own && proof.some(e=>e.sku===w.sku && e.status==="双边线索待核" &&
    e.kind===(w.action==="price" ? "premium":"choice") &&
    (w.action!=="price" || e.applicable.some(a=>a.channel===w.channel && a.side==="A"))),
    "试验需要同一对照的适用双边取舍或本款升级依据，证据不足先核查");
  sentences(p,["issue","reason"]);
  return {lead,source,ask,pick,basis,relation:p.relation,issue:p.issue,reason:p.reason};
}

// Comparison is mandatory when another scope exists. Agreement is allowed.
function compareScope(board,lead,other,cross,challenge=false) {
  const rows=observations(board);
  const chosen=rows.find(r=>r.id===lead);
  check(chosen,"首选须用 issues 中的 id，可选 "+rows.map(r=>r.id).join("、"));
  const rivals=rows.filter(r=>r.id!==lead);
  check(challenge && (other===null || other===lead) || (rivals.length ? rivals.some(r=>r.id===other) : other===null),
    "备选须是不同的经营问题或渠道。可选 "+(rivals.map(r=>r.id).join("、") || "null"));
  const outside=rows.filter(r=>r.channel!==chosen.channel);
  check(challenge && cross===null || (outside.length ? outside.some(r=>r.id===cross) : cross===null),
    "cross 用另一渠道的 id，可与备选相同。可选 "+outside.map(r=>r.id).join("、"));
}

export function initial(board,p) {
  const {lead,instead,cross,issue,premise,impact,urgency,reason}=p;
  compareScope(board,lead,instead,cross);
  sentences(p,["defaultPlan","issue","premise","impact","urgency","reason"]);
  return {lead,instead,cross,issue,premise,impact,urgency,reason,defaultPlan:p.defaultPlan};
}

export function oppose(board,first,c) {
  const {effect,test,reason,rival,cross,proposal,delay}=c;
  compareScope(board,first.lead,rival,cross,true);
  check(has(effects,effect) && has(board.evidence,test),"请选择已有 test 和 effect");
  check(effect!=="replace" || rival && rival!==first.lead,"替换主问题需要不同的备选依据");
  check(effect!=="parallel" || cross || rival && rival!==first.lead,"并行须指出另一渠道或另一问题");
  sentences(c,["proposal","delay","reason","boundary"]);
  return {effect,test,reason,proposal,delay,rival,cross,boundary:c.boundary,
    target:fingerprint([board.key,first,board.evidence[test]])};
}

export function resolve(board,first,c,r) {
  const {lead,other,cross,order,tradeoff,test,response,resolution,condition,yes,no,switchWhen}=r;
  compareScope(board,lead,other,cross);
  const f=choose(board,r);
  check(has(priorities,order) && (order!=="parallel" || other),"请明确主次或观察状态");
  check(has(replies,response) && test===c.test,"请回应原反查编号，选择采纳方式");
  sentences(r,["defaultPlan","resolution","tradeoff","switchWhen"]);
  const window=reviewWindow(board,r.watch);
  const watch=window ? {id:window.id,metric:r.watch.metric,direction:r.watch.direction} : null;
  if(f.pick) {
    sentences(r,["condition","yes","no"]);
    check(!/[<>≤≥]|\d\s*(?:[%％]|元|台|个百分点)/u.test(condition),"只核事实，不能自定数值目标");
    check(yes.trim()!==no.trim(),"核实两种结果的经营含义不能完全相同");
  }
  const selected=board.work[f.pick];
  if (trial(selected)) check(f.relation==="decision" && order==="first" && c.effect!=="unknown" && lead===f.source,
    "试验须有同一问题下的证据和撤回方案，否则仅作核查");
  return {...f,defaultPlan:r.defaultPlan,other,cross,order,tradeoff,test,response,resolution,condition,yes,no,switchWhen,watch,
    target:fingerprint([board.key,first,c])};
}

export function decide(board,diagnosis,challenge,final,audit) {
  const w=board.work[final.pick]??null;
  const original=board.evidence[diagnosis.lead],main=board.evidence[final.lead];
  const changes={problem:original.sku!==main.sku,channel:original.channel!==main.channel};
  const priority=priorities[final.order];
  const pending=!audit || audit.flags.length>0;
  const next=pending?"核查关系待核，不据此改变安排":links[final.relation]+(w?" · "+w.label:"");
  const plan=!audit || audit.flags.includes("default-unconfirmed")?"经营建议待核，维持现状":final.defaultPlan;
  const outside=external(pending?null:w);
  const action=[priority+"，"+plan,next,outside].map(s=>s.replace(/[。]+$/u,"")).join("。")+"。";
  return {method:board.method,key:board.key,scope:board.scope,diagnosis,challenge,final,changes,
    window:reviewWindow(board,final.watch),
    priority,plan,next,external:outside,action,selected:w,audit,disposition:replies[final.response],
    decisionId:fingerprint([board.key,diagnosis,challenge,final,audit])};
}

// Reject a single bad round locally. No cascading re-analysis or new sources.
export async function judgeCase(board,sources,complete,signal) {
  const calls=[];
  const materials=modelCase(board,sources);
  async function ask(phase,input,parse) {
    let invalid;
    for(let i=0;i<2;i++){
      signal.throwIfAborted();
      const request={method:board.method,phase,...materials,...input,invalid};
      const raw=await complete(request,signal);
      calls.push({phase,input:fingerprint(request)});
      try {
        return parse(JSON.parse(raw.trim().replace(/^```(?:json)?\s*|\s*```$/gu,"")));
      } catch (e) {
        invalid=e instanceof SyntaxError ? "仅返回合法 JSON" : e.message;
      }
    }
    throw Object.assign(Error("经营审查待核"),{stage:phase,invalid});
  }
  const diagnosis=await ask("diagnose",{},p=>initial(board,p));
  const {lead,issue,defaultPlan,premise}=diagnosis;
  const challenge=await ask("challenge",{claim:{lead,issue,defaultPlan,premise}},
    p=>oppose(board,diagnosis,p));
  const tasks={};
  for(const [id,w] of Object.entries(board.work)) (tasks[board.issues.links[id]]??=[]).push(w.action);
  const final=await ask("decide",{diagnosis,challenge,tasks},p=>resolve(board,diagnosis,challenge,p));
  const input=blindLink(board,{key:board.key,scope:board.scope,final});
  const request={method:board.method,phase:"audit",...input.payload};
  const raw=await complete(request,signal);
  calls.push({phase:"audit",input:fingerprint(request)});
  let audit;
  try {audit=assessLink(input,raw).original;}
  catch {audit={flags:["audit-unavailable","default-unconfirmed"],prerequisite:false};}
  if (audit.prerequisite) {
    const narrow={method:board.method,phase:"contrast",decision:final.issue,outcomes:input.payload.branches[0]};
    const answer=await complete(narrow,signal);
    calls.push({phase:narrow.phase,input:fingerprint(narrow)});
    try {audit=contrast(audit,answer);}
    catch {audit={...audit,flags:["link-unconfirmed"],prerequisite:false};}
  }
  return {...decide(board,diagnosis,challenge,final,audit),calls};
}

export function judgmentSections(board,d) {
  const {diagnosis:i,challenge:c,final:f}=d;
  const rows=[];
  const row=(label,body,importance="重点")=>rows.push({label,body,importance});
  const show=id=>{
    const e=board.evidence[id];
    const fields=e.common?.length ? "。共同依据 "+e.common.join("、") : "";
    return [e.channel,board.products[e.sku],e.text,e.status].filter(Boolean).join(" · ")+fields;
  };
  // Keep grounded comparisons separate from the model's interpretation. A
  // pressure reference and a claim reference may point to different products.
  const opinion=text=>text.replace(/\b[EW]\d+\b/gu,k=>{
    const e=board.evidence[k];
    if (e) return [e.channel,board.products[e.sku],"的证据"].filter(Boolean).join("");
    return board.work[k]?.label ?? "待核引用";
  });
  const name=k=>k && [board.evidence[k].channel,board.products[board.evidence[k].sku]].join(" · ");
  row("本周决定",d.priority+" · "+name(f.lead)+"。"+d.external+"。");
  row("当前安排",opinion(d.plan));
  const choice=board.choices.find(v=>v.channel===board.evidence[f.lead].channel);
  const portfolio=choice.portfolio;
  if (portfolio.recent?.direction!=null) {
    const r=portfolio.recent;
    row("组合位置",choice.channel+"。本细分市场授权同品牌名单中 "+portfolio.members.length+"/"+portfolio.roster.length+
      " 款进入固定组。近四周前后两段合计份额 "+r.early+"%→"+r.late+"%。"+
      (r.sensitive.length?"剔除 "+r.sensitive.join(" 或 ")+" 会改变方向。":""),"详情");
  }
  // Keep material outside shifts visible even when the chosen action is about
  // the internal line-up. Only separated and scope-consistent pairs qualify.
  for (const ch of board.trends.channels) {
    const share=sku=>{
      const {early,late}=ch.products[sku].result.market.recent;
      return early+"%→"+late+"%";
    };
    for (const pair of ch.pairs) {
      if (pair.role!=="peer" || !["relative_pressure","relative_gain"].includes(pair.signal)) continue;
      row("近期对外变化",ch.channel+"。近四周前后两段固定组份额，本款"+share(board.scope.sku)+
        "，"+board.products[pair.sku]+share(pair.sku)+"。本款相对"+
        (pair.signal==="relative_pressure"?"承压":"走强")+"，不能据此认定转单。","详情");
    }
  }
  if (d.window) {
    const t=d.window;
    const state={met:"已达到，当前即应复评，不自动变更安排",unmet:"尚未达到",unknown:"证据不足，保留待核"};
    row("复评信号",t.channel+" · "+t.product+" · "+t.metric+t.direction+"，截至"+t.through+
      "，"+state[t.state]+"。",t.state==="met"?"重点":"详情");
  }
  const pending=!d.audit || d.audit.flags.length>0;
  const target=d.selected??board.evidence[f.lead];
  if (d.audit?.flags.includes("default-unconfirmed")) {
    row("判断待核","现有证据不足以核准安排。保留本款和对照款的原有分工，不采用候选方案。","核查");
    for (const id of f.basis) row("核对依据",show(id),"详情");
    row("范围",[board.scope.segment,board.scope.weeks[0]+"至"+board.scope.weeks.at(-1),board.scope.goal].join(" · "),"详情");
    return rows;
  }
  row("核查用途",d.next+(!pending && f.condition?"。"+opinion(f.condition):""),pending?"核查":"重点");
  if (d.audit?.flags.length===1 && d.audit.flags[0]==="role-mismatch")
    row("备查问题",opinion(f.condition)+" 这项核查能改变的安排尚有分歧，不作为前置工作。","详情");
  if (f.other) row(f.order==="parallel"?"同步关注":"另一经营问题",name(f.other)+" · "+
    (board.evidence[f.other].relation??"本款与市场"));
  row("优先级取舍",opinion(f.tradeoff));
  if (f.cross) row("另一渠道对照",show(f.cross));
  const anchor=f.source??f.lead;
  const relevant=new Set([board.evidence[f.lead].channel,target.channel]);
  for (const local of observations(board)) {
    if (!relevant.has(local.channel) || !local.sensitivity) continue;
    const t=local.sensitivity;
    const pct=x=>x==null?"待核":x+"%";
    row("末周参照",local.channel+"。末周占各自本期的比例，本品"+pct(local.lastWeight)+
      "，固定组"+pct(t.groupLastPct)+"，剔除本品后"+pct(t.restLastPct)+
      "。去掉末周本品份额"+pct(t.omitLastShare)+"。分别沿用本期前两周合计份额和倒数第二周份额，"+
      "按末周全组规模折算为"+(t.byEarly??"待核")+"、"+(t.byPrevious??"待核")+
      "，实际"+(local.recent[1].own??"待核")+"。折算差不能视为损失。","详情");
    const actual=local.recent[1].own;
    if ([t.byEarly,t.byPrevious,actual].every(Number.isFinite) && (actual-t.byEarly)*(actual-t.byPrevious)<0)
      row("基准敏感",local.channel+"。换参照周后，相对高低反转。仅凭末周不能判断失速或排除可售异常。","核查");
    if (!local.coverage) continue;
    row("可比范围",local.channel+"。固定组占已报"+(board.scope.goal==="销额"?"销额":"销量")+
      "的比例为"+local.coverage.join("%→")+"%，未报部分未知。","详情");
    if (!local.reportedShare) continue;
    row("两种分母",local.channel+"。固定组份额 "+local.fixedShare.join("%→")+"%，全已报份额 "+
      local.reportedShare.join("%→")+"%。未报量未知。","详情");
    const last=local.recent.map(v=>(v.own??"未知")+"/"+(v.total??"未知")+"（"+(v.share==null?"未知":v.share+"%")+"）");
    row("末两周",local.channel+"。本品与固定组 "+last.join(" → ")+"。","详情");
  }
  // Show comparable periods for both sides of the decision, including a
  // market-level decision supported by a pair. Never mix single weeks with halves.
  const cited=new Set([anchor,f.lead,f.other,f.cross,c.test,...f.basis]);
  const peers=new Set([...cited].filter(Boolean).map(id=>board.evidence[id].sku));
  for (const focus of observations(board)) {
    const ref=board.evidence[focus.id];
    if (!focus.halves || !peers.has(ref.sku)) continue;
    const [before,now,a,b]=[focus.before,focus.now,...focus.halves].map(v=>v.peer);
    if ([before,now,a,b].every(Number.isFinite) && (now-before)*(b-a)<0)
      row("对照时段",name(focus.id)+"。对照款前期至本期 "+before+"→"+now+"，本期前半至后半 "+
        a+"→"+b+"。两个时段方向相反。","详情");
    const path=k=>focus.halves.map(r=>r[k]??"未知").join("→");
    row("本期前后半段",name(focus.id)+"。本款在双款内部占比（%）"+path("mix")+
      "，本款减对照成交均价（元）"+path("gap")+"。去末周后本款内部占比（%）"+
      (focus.omitLast.mix??"未知")+"，价差（元）"+(focus.omitLast.gap??"未知")+
      (focus.inGroup?"。":"。对照不在固定组内。"),focus.id===anchor?"重点":"详情");
  }
  for (const focus of observations(board)) {
    if (![anchor,f.lead].includes(focus.id) || !focus.last) continue;
    const {own,peer,gap}=focus.last;
    row("末周对照",name(focus.id)+"。本款与对照"+(board.scope.goal==="销额"?"销额":"销量")+"分别为"+
      (own??"未知")+"、"+(peer??"未知")+"，本款减对照成交均价（元）"+(gap??"未知")+"。","详情");
    if (focus.stronger?.length) row("备选复核",focus.stronger.map(name).join("、")+
      "的同向结构变化更大，去周后也更稳定。核实短期情况时，仍应比较这项变化对本周安排的影响。","核查");
  }
  if(f.source!==f.lead) row("主问题依据",show(f.lead));
  const market=Object.values(board.evidence).find(e=>e.kind==="market" && e.channel===target.channel);
  const panel=Object.values(board.evidence).filter(e=>e.kind==="pair" && e.channel===target.channel);
  row("渠道表现",market.text);
  for (const e of panel.filter(e=>e.focus || e.sku===target.sku)) {
    const lead=e.focus ? e.relation+"压力参照" : "核查对照";
    const gap=e.gap?.[1];
    const price=!Number.isFinite(gap) ? "本期成交均价差待核" : gap===0 ? "本期成交均价相同" :
      "本期本款成交均价比对照"+(gap>0?"高":"低")+Math.abs(gap)+"元";
    row(lead,board.products[e.sku]+"。"+price+"。"+
      (e.higher ? "去周方向稳定。" : "去周方向不稳或资料不足，价格解释待核。")+e.text+"。");
  }
  row("经营依据（待验证）",opinion(f.reason));
  if (!f.basis.some(id=>board.evidence[id].keys?.length))
    row("判断边界","本次裁决没有引用具体购买理由，仅供排查经营信号。产品分工与升级理由待核。","核查");
  row("初判与备选",[name(i.lead),name(i.instead)].filter(Boolean).join(" 对照 ")+"。"+opinion(i.premise),"详情");
  row("初判依据",opinion([i.impact,i.urgency,i.reason].join(" ")),"详情");
  row("反方依据",show(c.test));
  const finish=s=>/[。！？]$/u.test(s)?s:s+"。";
  row("替代方案",(name(c.rival)??"当前范围")+"。"+finish(opinion(c.proposal))+opinion(c.delay));
  row("反方判断",effects[c.effect]+"。"+opinion(c.reason));
  row("改判边界",opinion(c.boundary),"详情");
  row("裁决",d.disposition+"。"+opinion(f.resolution));
  for (const id of f.basis) row("判断依据",show(id),"详情");
  for (const e of Object.values(board.evidence)) {
    if (e.channel!==target.channel || e.kind!=="period" || e.sku!==target.sku) continue;
    if (e!==board.evidence[c.test] && !f.basis.some(k=>e===board.evidence[k]))
      row("逐周反查",e.text,"详情");
  }
  if (!pending && f.condition) row("核验后的取舍","成立时，"+finish(opinion(f.yes))+"不成立时，"+opinion(f.no),"核查");
  if (!pending) row("改判条件",(d.window?.state==="met"?"本期复评，后续从"+d.window.through+"之后另计。":"")+opinion(f.switchWhen));
  else row("待核事项","核实对象、分支或改判依据尚未确认，暂不作为行动前提。","核查");
  row("资料不足时","缺记录保留未知，不能按否定分支处理。维持现有价格与页面。","详情");
  row("范围",[board.scope.segment,board.scope.weeks[0]+"至"+board.scope.weeks.at(-1),board.scope.goal].join(" · ")+
    "。各渠道按连续可比样本分别计算。成交均价不代表官方调价，宣传差异与结构差不能证明购买原因、转单或愿付金额。","详情");
  if (board.withheld.length) row("资料限制","部分配对缺少同版比较，仅保留本款原文与市场线索。","详情");
  return rows;
}
