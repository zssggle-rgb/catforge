// Run independently of the Feishu gateway. This process has no messaging
// credentials. It returns only the manager contract, never the assistant draft.
import { mkdtempSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "node:http";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { execFile } from "node:child_process";
const run = promisify(execFile);
const ask = fileURLToPath(new URL("../manager-answer/ask.mjs", import.meta.url));

export async function analyze(prompt, signal, execute = run) {
  const started = performance.now();
  try {
    return await readOnce(prompt, signal, execute);
  } catch (error) {
    // ask.mjs reserves 42 for a rejected receipt. Do not replay timeouts,
    // transport failures, cancelled requests or an already delivered message.
    if (error.code !== 42 || signal.aborted || performance.now() - started > 60000) throw error;
    const answer = await readOnce(prompt, signal, execute, true);
    return { ...answer, retried: true };
  }
}

async function readOnce(prompt, signal, execute, retry = false) {
  const temp = mkdtempSync(join(tmpdir(), "expert-"));
  try {
    const env = { ...process.env, HOME: temp, OPENCLAW_STATE_DIR: join(temp, "state"),
      CATFORGE_RECEIPT_RETRY: retry ? "1" : "0" };
    const { stdout } = await execute(process.execPath, [ask, "--audit", prompt],
      { env, timeout: retry ? 86000 : 149000, signal, maxBuffer: 2 ** 20 });
    const { report, text, source, action, question, models, followUps, version, sections, headline,
      field, requested, subjects } = JSON.parse(stdout);
    return { report, text, source, action, question, models, followUps, version, sections, headline,
      field, requested, subjects };
  } finally { rmSync(temp, { recursive: true, force: true }); }
}

export function createWorker(execute = (prompt, signal) => analyze(prompt, signal)) {
  // Run one model at a time on A. Queue two independent requests instead
  // of rejecting a second user while the first answer is being prepared.
  let chain = Promise.resolve();
  let queued = 0;
  return createServer(async (req, res) => {
    if (req.method !== "POST" || req.url !== "/ask") return res.writeHead(404).end();
    const controller = new AbortController();
    res.on("close", () => { if (!res.writableEnded) controller.abort(); });
    let release;
    try {
      let raw = "";
      req.setEncoding("utf8");
      for await (const chunk of req) {
        raw += chunk;
        if (raw.length > 8192) return res.writeHead(413).end();
      }
      const { prompt, resume } = JSON.parse(raw);
      if (typeof prompt !== "string" || !prompt.trim() || prompt.length > 1800)
        return res.writeHead(400).end();
      if (queued >= 3) return res.writeHead(503).end();
      const admitted = Date.now();
      const previous = chain;
      queued++;
      chain = new Promise(done => { release = done; });
      await previous;
      if (controller.signal.aborted || Date.now() - admitted > 60000) return res.writeHead(503).end();
      const answer = await execute(prompt, controller.signal, resume);
      res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(answer));
    } catch {
      res.writeHead(502).end();
    } finally {
      if (release) {
        queued--;
        release();
      }
    }
  });
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (process.env.LISTEN_FDS !== "1") throw Error("systemd listener required");
  const token = readFileSync(join(process.env.CREDENTIALS_DIRECTORY, "gtm-token"), "utf8").trim();
  if (process.env.CATFORGE_TASK_ROUTING === "1") {
    const { loadRuntime } = await import("../manager-answer/runtime.mjs");
    const handler = await loadRuntime(process.env.OPENCLAW_CONFIG_PATH, token, "/run/catforge-oc");
    createWorker(handler).listen({ fd: 3 });
  } else {
    process.env.CATFORGE_GTM_TOKEN = token;
    createWorker((prompt, signal) => analyze(prompt, signal)).listen({ fd: 3 });
  }
}
