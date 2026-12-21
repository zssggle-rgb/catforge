/** Local one-turn client. Streams only verified plain text to the caller. */
import { randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { candidateKey, renderAnswer } from "./contract.mjs";

const audit = process.argv[2] === "--audit";
const args = process.argv.slice(audit ? 3 : 2);
if (args.length !== 1 || !args[0].trim()) throw Error("请提供一个完整的业务问题");
const session = randomUUID();
const retry = process.env.CATFORGE_RECEIPT_RETRY === "1";
const dir = mkdtempSync(join(tmpdir(), "cf-report-"));
try {
  const attempt = spawnSync("openclaw", [
    "agent", "--local", "--session-id", session, "--message", args[0], "--timeout", retry ? "65" : "120", "--json",
  ], { encoding: "utf8", timeout: retry ? 82000 : 145000, maxBuffer: 8 * 1024 * 1024,
       env: { ...process.env, CATFORGE_AUDIT_SKILLS: audit ? "1" : "", CATFORGE_HANDOFF_DIR: dir, CATFORGE_HANDOFF_SESSION: session } });
  if (attempt.status !== 0) throw Error("OpenClaw 未完成本轮请求");
  const result = JSON.parse(attempt.stdout);
  const draft = result.payloads?.at(-1)?.text;
  if (!draft?.trim() || result.meta?.stopReason !== "stop" || result.payloads.at(-1).isError) {
    throw Error("未取得完整回答");
  }
  const receipt = JSON.parse(readFileSync(join(dir, candidateKey(draft) + ".json"), "utf8"));
  if (receipt === null) {
    // Only an explicit rejection by the receipt binder permits another read.
    process.exitCode = 42;
    throw Error("无唯一的本轮结果");
  }
  const answer = renderAnswer(receipt, draft);
  console.log(audit ? JSON.stringify({ session, draft, ...answer, skillReads: receipt.skillReads, tools: receipt.tools,
    model: result.meta.agentMeta?.model, failedTools: receipt.failedTools,
    durationMs: result.meta.durationMs }) : answer.text);
} catch {
  if (audit && existsSync(join(dir, "trace.json"))) console.error(readFileSync(join(dir, "trace.json"), "utf8"));
  console.error("未取得本轮可核对的 CatForge 结果。请检查工具、插件与型号范围。已停止交付。");
  process.exitCode ||= 1;
} finally {
  rmSync(dir, { recursive: true, force: true });
}
