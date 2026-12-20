/** Operator-only serial replay. No Feishu credentials, addressing or message delivery.
 * Pipe one JSON object per line: {id,prompt,question,version,source?}.
 * Pass --live in an isolated unit using the same credentials as the expert worker.
 * Summary only on stdout. The private answers stay in memory.
 */
import { createInterface } from "node:readline";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { managerCard } from "../feishu-expert/card.mjs";
import { loadRuntime } from "./runtime.mjs";

export async function measure(run, row, signal) {
  const started = performance.now();
  const result = await run(row.prompt, signal);
  const ms = Math.round(performance.now() - started);
  const score = { id: row.id, ms, peakKiB: process.resourceUsage().maxRSS };
  if (result.clarification || result.models.length) return { ...score, status: "clarify" };
  managerCard(result);
  const correct = result.question === row.question && result.version === row.version &&
    (!row.source || result.source === row.source);
  return { ...score, question: result.question, via: result.binding.via, status: correct ? "matched" : "mismatch",
    selection: result.actionSource, retried: result.retried, presentationFailure: result.presentationFailure };
}

async function replay() {
  if (process.argv[2] !== "--live") throw Error("requires --live and an isolated test unit");
  const token = readFileSync(join(process.env.CREDENTIALS_DIRECTORY, "gtm-token"), "utf8").trim();
  const run = await loadRuntime(process.env.OPENCLAW_CONFIG_PATH, token, "/run/catforge-oc");
  for await (const line of createInterface({ input: process.stdin })) {
    const row = JSON.parse(line);
    if (!/^[a-z0-9_-]{1,48}$/i.test(row.id) || !row.version || !row.question) throw Error("invalid case");
    const free = Number(readFileSync("/proc/meminfo", "utf8").match(/MemAvailable:\s+(\d+)/)?.[1]);
    if (!(free > 2400000) || !readFileSync("/proc/pressure/memory", "utf8").startsWith("some avg10=0.00"))
      throw Error("memory pressure, stopped");
    let result;
    try { result = await measure(run, row, AbortSignal.timeout(65000)); }
    catch { result = { id: row.id, status: "failed" }; }
    console.log(JSON.stringify(result));
    if (result.status !== "matched" || result.retried || result.selection !== "agent") process.exitCode = 1;
    await pause(500);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) await replay();
