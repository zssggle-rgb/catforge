// An optional, runtime-local batch. Never mix callers, data revisions or independently voted plans.
import {isDeepStrictEqual} from "node:util";
import {portfolioInputs} from "./portfolio-input.mjs";
import {portfolioAnswer} from "./portfolio-judgment.mjs";
import {choiceMethod} from "./portfolio-choice.mjs";

// Only use after the offline receipt and independent audit checks. There is no
// global cache or lookup by bare SKU. A stale grant must not fall back to a new vote.
export function portfolioBook(cases,agenda,results) {
  if (!agenda.length || !isDeepStrictEqual(portfolioInputs(cases,agenda[0].facts.scope.goal),agenda))
    throw Error("共同输入已变化");
  if(new Set(results.map(r=>r.method)).size>1) throw Error("不能混用不同方法的组合裁决");
  const pending=new Set(agenda.map(r=>r.key)),bySku=new Map();
  for(const decision of results){
    if(!pending.delete(decision.input)) throw Error("重复或未知裁决");
    const row=agenda.find(r=>r.key===decision.input);
    for(const entry of row.facts.entries) {
      const answer=portfolioAnswer(agenda,decision,entry.sku);
      if(!bySku.has(entry.sku)) bySku.set(entry.sku,[]);
      bySku.get(entry.sku).push(answer);
    }
  }
  const records=new Map(cases.map(d=>[d.own.identity.sku,structuredClone(d)]));
  if(pending.size || records.size!==cases.length) throw Error("组合裁决缺失或批次重复");
  return (ledger,goal)=>{
    const sku=ledger.own.identity.sku,source=records.get(sku);
    if(!source || goal!==agenda[0].facts.scope.goal ||
       !["version","scope","own","weekly_edition","decision_inputs"].every(k=>isDeepStrictEqual(ledger[k],source[k])))
      throw Error("本品不在该经营范围或输入已更新");
    return structuredClone(bySku.get(sku)).sort((a,b)=>a.channel.localeCompare(b.channel));
  };
}

export function renderPortfolio(result,ledger,answers) {
  const sections=[];
  for(const a of answers){
    const risk=a.risks.map(r=>r.model+"（"+r.delta+" 个百分点"+
      (r.also.length?"，"+r.also.join("、")+"也走弱":"")+"）").join("、");
    const terms={...a.labels,early:"前两周",late:"后两周",prior:"此前四周",scope_conflict:"统计口径分歧"};
    const add=(topic,body)=>sections.push({label:a.channel+" · "+topic,
      body:body.replace(/(?<![A-Za-z0-9_-])(?:[MECP]\d+|early|late|prior|scope_conflict)(?![A-Za-z0-9_-])/gu,
        token=>terms[token]??token),importance:"重点"});
    if(risk) add("组合风险",risk);
    if(a.status!=="reviewed"){
      add("待核",a.status==="no-baseline"?"缺少可比市场基线，不能判断经营变化。":"共同安排未通过核对，暂不执行。");
      if(a.review) add("审查意见",a.review);
      continue;
    }
    const {weeks,segment,goal,total,focus,comparison}=a.basis;
    const shares=v=>v?.every(Number.isFinite)?v.join("% → ")+"%":"缺少可比份额";
    add("市场份额",segment+"，"+(goal==="销额"?"销额":"销量")+"口径，"+
      weeks.slice(0,2).join("–")+" 与 "+weeks.slice(2).join("–")+"。组合 "+shares(total)+
      "，"+a.model+" "+shares(focus)+(a.comparison?"，"+a.comparison+" "+shares(comparison):"")+"。");
    if(a.method===choiceMethod){
      add("本周决定",a.decision);
      if(a.withheld) add("单项待核",a.withheld.map(k=>({work:"附属工作",tradeoff:"顾客取舍",switchWhen:"下期复核"})[k])
        .join("、")+"未通过资料或格式核对，已暂缓。");
      add("为什么现在",a.why);
      add("暂缓事项",a.defer);
      if(a.gaps){
        const amount=n=>n==null?"未知":(n>0?"+":"")+n+" 元";
        add("成交均价差",a.model+" 减 "+a.comparison+"，后两周 "+amount(a.gaps[1])+"，末周 "+amount(a.gaps.at(-1)));
      }
      if(a.tradeoff) add("顾客取舍",a.tradeoff);
      add("反证影响",a.response);
      if(a.work) add("另需工作",a.work+"　"+a.use);
      const next=a.switchWhen;
      if(next) add("下期复核",a.labels[next.member]+" 的"+({volume:a.basis.goal==="销额"?"销额":"销量",share:"份额",price:"成交均价"})[next.metric]+
        "较本期末周"+(next.direction==="up"?"上升":"下降")+"时，"+next.effect);
      if(a.review) add("审查意见",a.review);
      continue;
    }
    add("组合优先事项",a.model+"　"+a.why);
    if(a.tradeoff) add("顾客取舍",a.tradeoff);
    add("本周共同安排",a.action);
    add("本款分工",a.task??"本款暂无通过核对的单独任务。");
    add("反例及调整条件",a.response+" "+a.switchWhen);
    if(a.review) add("审查意见",a.review);
  }
  const active=answers.filter(a=>a.status==="reviewed");
  const headline=ledger.own.identity.model+"　组合经营判断";
  const report=[headline,...sections.map(s=>s.label+"　"+s.body)].join("\n\n");
  const action=active.length?(active[0].method===choiceMethod?"供经营评审，未执行调价、改页或资源调整。":"仅供内部核实和准备，不据此调整价格、页面或资源。"):"本次没有可执行的共同安排。";
  const status=active.length===answers.length?"reviewed":active.length?"partial":"limited";
  return {...result,headline,report,sections,action,actionSource:active.length?"agent":"default",
    text:report+"\n\n"+action,decision:{method:answers[0]?.method??"portfolio-judgment-v1",status,analysis:ledger.analysis_id,answers}};
}
