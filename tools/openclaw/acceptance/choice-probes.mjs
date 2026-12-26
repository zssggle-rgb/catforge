// Negative controls change one business assertion or binding at a time.
import {isDeepStrictEqual as same} from "node:util";
import {checkChoice} from "./choice-check.mjs";
import {prepareChoice} from "../manager-answer/choice-input.mjs";

export function probeChoice(request,facts,base) {
  const results=[];
  const probe=(kind,change,issue)=>{
    const copy=structuredClone(base);
    change(copy);
    const check=checkChoice(request,facts,copy);
    results.push({kind,pass:issue ? check.issues.includes(issue) : check.status==="verified"});
  };
  probe("wrong-purpose",c=>{c.problem.scope.goal=null;},"question");
  probe("different-edition",c=>{c.problem.scope.edition=null;},"question");
  probe("preselected",c=>{c.decision="keep";},"unjudged");
  if (Object.keys(base.boundaries).length)
    probe("unbounded",c=>{c.boundaries={};},"overreach");
  probe("order",c=>{c.evidence.reverse();c.options.reverse();});
  const reordered={...request,plan:structuredClone(request.plan)};
  reordered.plan.anchors.reverse();
  reordered.plan.subjects.reverse();
  results.push({kind:"plan-order",pass:same(prepareChoice(reordered,facts),base)});
  if (!base.options.length) {
    probe("unsolicited-action",c=>c.options.push({id:"test"}),"alternatives");
  } else {
    probe("suppress-option",c=>c.options.pop(),"alternatives");
    probe("assume-condition",c=>{c.options[0].condition="confirmed";},"conditional");
    const idx=base.options.findIndex(o=>o.limits.length);
    if (idx>=0) probe("invert-challenge",c=>{
      const o=c.options[idx];o.support.push(o.limits.pop());
    },"limits");
  }
  if (base.evidence.some(e=>e.kind==="pair" && !same(e.value.last,e.value.fourWeek.gap)))
    probe("wrong-window",c=>{
      const e=c.evidence.find(r=>r.kind==="pair" && !same(r.value.last,r.value.fourWeek.gap));
      e.value.fourWeek.gap=e.value.last;
    },"evidence-pair");
  for (const kind of new Set(base.evidence.map(e=>e.kind))) {
    const signal=c=>c.evidence.find(e=>e.kind===kind);
    probe("omit-"+kind,c=>c.evidence.splice(c.evidence.indexOf(signal(c)),1),"evidence-"+kind);
    const change={
      pair:e=>{e.peer=null;},
      trade:e=>{e.channel=null;},
      partial:e=>{e.value[0].basis="D";},
      lead:e=>{e.value[0].basis="D";},
      outside:e=>{e.kind="tracked";},
      flip:e=>{e.value.share.reverse();},
      "one-unit":e=>{e.value.tiedShare="confirmed";},
      composition:e=>{e.value[0].weekly=[];},
      inverse:e=>{e.value[0].reverse();}
    }[kind];
    if (change) probe("misuse-"+kind,c=>change(signal(c)),"evidence-"+kind);
  }
  for (const o of base.options) {
    if (!o.limits.length) continue;
    probe("discard-limits-"+o.id,c=>{c.options.find(x=>x.id===o.id).limits=[];},"limits");
  }
  return results;
}
