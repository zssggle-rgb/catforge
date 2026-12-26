// Optional isolated QA host adapter. No agent session, MCP tools or chat delivery.
import {createRequire} from "node:module";
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import assert from "node:assert/strict";
import {requestDigest,reviewInstructions} from "./business-check.mjs";

function checkRequest(request) {
  const {digest,input,instructions}=request;
  assert.ok(digest===requestDigest(input) && instructions===reviewInstructions,"unexpected review request");
}

export async function judge(request,model,apiKey,streamSimple) {
  checkRequest(request);
  return complete(request,model,apiKey,streamSimple);
}

async function complete({digest,input,instructions},model,apiKey,streamSimple) {
  const messages=[{role:"user",timestamp:Date.now(),content:JSON.stringify(input)}];
  const options={apiKey,temperature:0,maxTokens:1250,maxRetries:0,signal:AbortSignal.timeout(180000)};
  const reply=await streamSimple(model,{systemPrompt:instructions,messages,tools:[]},options).result();
  assert.equal(reply.stopReason,"stop");
  const body=reply.content.filter(p=>p.type==="text").map(p=>p.text).join("").trim();
  return {digest,body,model:model.id,usage:reply.usage?.totalTokens};
}

// Stateless adapter for isolated, pre-authorised business evaluations only.
export async function offlineModel(root) {
  const host=createRequire(resolve(root,"package.json"));
  const {streamSimple}=await import(host.resolve("openclaw/plugin-sdk/llm"));
  const config=JSON.parse(readFileSync(resolve(process.env.CREDENTIALS_DIRECTORY,"openclaw.json")));
  const [provider,id]=config.agents.defaults.model.primary.split("/");
  const service=config.models.providers[provider];
  const registered=service.models.find(m=>m.id===id);
  const env=/^\$\{([A-Z_][A-Z_0-9]*)\}$/.exec(service.apiKey)?.[1];
  assert.ok(registered && env && process.env[env] && service.api==="openai-completions");
  const model={...registered,provider,api:service.api,baseUrl:service.baseUrl,
    cost:{input:0,output:0,cacheRead:0,cacheWrite:0}};
  return request=>complete(request,model,process.env[env],streamSimple);
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href===import.meta.url) {
  const run=await offlineModel(process.argv[2]);
  for (const request of JSON.parse(readFileSync(0,"utf8"))) {
    try {
      checkRequest(request);
      console.log(JSON.stringify(await run(request)));
    }
    catch { process.exitCode=2; }
  }
}
