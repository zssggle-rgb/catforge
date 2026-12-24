import {test} from "node:test";
import assert from "node:assert/strict";
import {fingerprint} from "./operating-case.mjs";
import {prepareDecisions,parseObservation,observation,organizeDecisions} from "./portfolio-decision.mjs";

function pair(held=false,extra={}) {
  const scope={category_code:"demo",goal:"units",channel:"one",cohort:"demo",roster:["alpha","beta"]};
  const products={alpha:"A",beta:"B",third:"C"};
  const boards=[],answers=[];
  const entries=scope.roster.map((sku,n)=>{
    const evidence="trace-"+sku;
    const board={scope:{sku,category_code:"demo",goal:"units"},key:"board-"+sku,products,
      evidence:{e:{sku,channel:"one"},c:{sku:"third",channel:"one"}},method:"action-review-v9",
      trends:{channels:[{channel:"one",cohort:"demo",evidence}]}};
    const final={defaultPlan:n?"one give B the shared spot":"one keep the shared spot；A travel demo",
      issue:"weekly decision",basis:["e"],source:"e",lead:"e",condition:"available?",switchWhen:"competitor",
      ...(n?extra:{})};
    const audit={scope:"e",flags:held && n?["default-unconfirmed"]:[]};
    const d={method:board.method,key:board.key,scope:board.scope,diagnosis:{},challenge:{},final,
      audit,status:"reviewed",decisionId:fingerprint([board.key,{},{},final,audit])};
    boards.push(board);
    answers.push({sku,decision:d});
    return {sku,evidence,comparable:true,comparisons:[]};
  });
  const method="operating-portfolio-v1",key=fingerprint([method,...Object.values(scope)]);
  const groups=[{key,scope,method,entries,common:{products:scope.roster.map(sku=>({sku,model:products[sku]}))}}];
  return {groups,boards,answers,ctx:prepareDecisions(groups,boards,answers)};
}

function reviews(ctx,mode="replace",verdict="exclusive") {
  const row=(q,value)=>({id:q.id,phase:q.phase,attempts:[JSON.stringify(value)]});
  const result=[...ctx.sources.values()].map(({read:q},i)=>row(q,{primary:i?"third":null,
    parts:q.parts.map(({text},n)=>({part:n+1,mode:i?mode:n?"local":"preserve",
      sku:i && ["replace","promote"].includes(mode)?"beta":null,quote:text}))}));
  for (const a of ctx.audits.values()) {
    const cited=["exclusive","tension"].includes(verdict);
    result.push(row(a,{verdict,reason:"compare both",resource:cited?"one shared placement":null,
      quotes:cited?a.proposals.map(({owner,plan})=>({owner,quote:plan.split("\n")[0]})):[]}));
  }
  return result;
}

test("explicit reassignment is blocked without losing unrelated work or quietly approving either",()=>{
  const {ctx}=pair();
  const [joint]=organizeDecisions(ctx,reviews(ctx));
  assert.equal(joint.status,"conflict");
  assert.deepEqual(joint.shared.local,[{owner:"alpha",part:2}]);
  assert.equal(joint.shared.commitments.length,2);
  assert.equal(joint.shared.reviewShared,true);
  assert.equal(joint.review_status,"internal");
  assert.deepEqual(joint.proposals[1].areas,["primary-reference"]);
  assert(!("parts" in [...ctx.audits.values()][0].proposals[0]));
});

test("growth emphasis is not a transfer, different local jobs are compatible",()=>{
  const {ctx}=pair();
  for (const [stance,label,result] of [["promote","exclusive","tension"],["promote","tension","tension"],
    ["preserve","compatible","compatible"],["local","compatible","compatible"],
    ["local","tension","review"],["unknown","compatible","review"],["replace","compatible","review"]])
    assert.equal(organizeDecisions(ctx,reviews(ctx,stance,label))[0].status,result);
});

test("unapproved candidate cannot erase the other work",()=>{
  const {ctx}=pair(true);
  const [result]=organizeDecisions(ctx,reviews(ctx));
  assert.equal(result.status,"partial");
  assert.deepEqual(result.shared.deferred,[{owner:"beta",part:1}]);
  assert.equal(result.proposals[0].state,"original");
});

test("replay is independent of question order, rejects transplants and duplicates",()=>{
  const {ctx,groups,boards,answers}=pair(), raw=reviews(ctx);
  const reversed=prepareDecisions(groups,boards.slice().reverse(),answers.slice().reverse());
  assert.deepEqual(organizeDecisions(reversed,raw.slice().reverse()),organizeDecisions(ctx,raw));
  assert.throws(()=>organizeDecisions(ctx,raw.slice(1)));
  assert.throws(()=>organizeDecisions(ctx,[...raw,raw[0]]));
  assert.throws(()=>prepareDecisions(groups,boards,[...answers,answers[0]]));
  answers[0].decision.final.issue="unsealed";
  assert.throws(()=>prepareDecisions(groups,boards,answers));
});

test("invalid, duplicate, invented or unavailable text can only cause review",()=>{
  const {ctx}=pair(),q=ctx.sources.get("alpha").read,r=reviews(ctx);
  const good=JSON.parse(r[0].attempts[0]);
  for(const mod of [{sku:"third",mode:"promote"},{quote:"invented"},{part:2},{mode:"release"}]){
    const copy=structuredClone(good);
    Object.assign(copy.parts[0],mod);
    assert.throws(()=>parseObservation(q,JSON.stringify(copy)));
  }
  const retry={...r[0],attempts:["",...r[0].attempts]};
  assert.equal(observation(q,retry).parts.length,2);
  assert.throws(()=>observation(q,r[1]));
  r[0].attempts=["bad"];
  const [result]=organizeDecisions(ctx,r);
  assert.equal(result.status,"review");
  assert(result.proposals[0].areas.includes("unread"));
  const audit=[...ctx.audits.values()][0];
  const spoof=JSON.parse(r.at(-1).attempts[0]);
  spoof.quotes.push({owner:"alpha",quote:"A travel demo"});
  assert.equal(parseObservation(audit,JSON.stringify(spoof)).quotes.length,3);
  spoof.quotes[1].owner=spoof.quotes[0].owner;
  assert.throws(()=>parseObservation(audit,JSON.stringify(spoof)));
});

test("localised continuation stays with the previous heading, unresolved channel is retained",()=>{
  const {groups,boards,answers}=pair(false,{defaultPlan:"one discuss B；its next task，two retain position"});
  const other=structuredClone(groups[0]);
  other.scope.channel="two";
  other.key=fingerprint([other.method,...Object.values(other.scope)]);
  for (const b of boards) b.trends.channels.push({...b.trends.channels[0],channel:"two"});
  const ctx=prepareDecisions([other,...groups],boards,answers);
  assert.deepEqual(ctx.sources.get("beta").read.parts.map(p=>p.channel),["one","one","two"]);
  assert.equal(ctx.audits.size,1);
  const incomplete=pair(false,{defaultPlan:"one and two together"});
  for (const b of incomplete.boards) b.trends.channels.push({...b.trends.channels[0],channel:"two"});
  const uncertain=prepareDecisions([other,...incomplete.groups],incomplete.boards,incomplete.answers);
  assert.equal(uncertain.sources.get("beta").read.parts[0].channel,null);
  const result=organizeDecisions(uncertain,reviews(uncertain));
  assert.equal(result.find(g=>g.scope.channel==="one").status,"review");
  assert.equal(result.find(g=>g.scope.channel==="two").status,"unavailable");
})
