// Run independently of the Feishu gateway. This process has no messaging
// credentials. It returns only the manager contract, never the assistant draft.
import { mkdtempSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "node:http";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { execFile } from "node:child_process";
import { followEvidence, resolveFollow } from "../manager-answer/follow-binding.mjs";
import { managerCard } from "./card.mjs";
import { cardDigest } from "./transport.mjs";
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

const unavailable = { clarification: "原分析不可用，请重新查询原问题。" };
const messageId = value => typeof value === "string" && /^om_[A-Za-z0-9_-]{1,256}$/.test(value);
const fields = (obj, names) => obj && typeof obj === "object" && !Array.isArray(obj) &&
  Object.keys(obj).every(key => names.includes(key));

function validRequest(path, body) {
  const { scope } = body ?? {};
  if (scope !== undefined && (!fields(scope, ["session", "origin"]) ||
      typeof scope.session !== "string" || !/^[a-f0-9]{64}$/.test(scope.session) || !messageId(scope.origin))) return false;
  if (path === "/ask") return fields(body, ["prompt", "resume", "scope"]) &&
    typeof body.prompt === "string" && body.prompt.trim() && body.prompt.length <= 1800;
  if (!scope || !messageId(body.card)) return false;
  if (path === "/bind") return fields(body, ["scope", "card", "digest"]) &&
    typeof body.digest === "string" && /^[a-f0-9]{64}$/.test(body.digest);
  return fields(body, ["scope", "card", "number", "question"]) &&
    Number.isInteger(body.number) && body.number >= 1 && body.number <= 3 &&
    typeof body.question === "string" && body.question.trim() && [...body.question].length <= 500;
}

// One outstanding or delivered primary per authenticated conversation member.
// Nothing from this store is serialized. A restart or eviction fails closed.
function recommendations(execute, now, limit) {
  const sessions = new Map();
  function current({ session, origin }) {
    const entry = sessions.get(session);
    if (entry?.until <= now()) sessions.delete(session);
    else if (entry?.origin === origin) return entry;
  }
  return {
    async ask({ prompt, resume, scope }, signal) {
      if (scope) sessions.delete(scope.session);
      const result = await execute(prompt, signal, resume);
      signal.throwIfAborted();
      if (result.clarification) return result;
      // Preserve the old, unscoped analyze() contract. A routed study can
      // never hand its raw recommendations to an old gateway for local reuse.
      if (!scope) return result.binding ? { ...result, followUps: [] } : result;
      const evidence = followEvidence(result);
      const followUps = evidence ? result.followUps.map(({ question }) => ({ question })) : [];
      const answer = { ...result, followUps };
      if (evidence) {
        const digest = cardDigest(managerCard(answer));
        const time = now();
        for (const [key, row] of sessions) if (row.until <= time) sessions.delete(key);
        if (sessions.size >= limit) sessions.delete(sessions.keys().next().value);
        sessions.set(scope.session, { origin: scope.origin, digest, evidence, until: time + 15 * 60_000 });
      }
      return answer;
    },
    bind({ scope, card, digest }) {
      const entry = current(scope);
      if (!entry || entry.card) return { bound: false };
      if (entry.digest !== digest || [...sessions.values()].some(row => row.card === card)) {
        sessions.delete(scope.session);
        return { bound: false };
      }
      entry.card = card;
      return { bound: true };
    },
    async follow({ scope, card, number, question }, signal) {
      const entry = current(scope);
      if (!entry || entry.card !== card) return unavailable;
      const resolve = execute.follow ?? resolveFollow;
      const item = await resolve(entry.evidence, { number, question }, signal);
      signal.throwIfAborted();
      if (current(scope) !== entry || item?.question !== question ||
          typeof item.answer !== "string" || !item.answer.trim()) return unavailable;
      return { question, answer: item.answer };
    },
  };
}

export function createWorker(execute = (prompt, signal) => analyze(prompt, signal),
  { now = Date.now, limit = 512 } = {}) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 512) throw Error("invalid session limit");
  const cache = recommendations(execute, now, limit);
  // Run one model at a time on A. Queue two independent requests instead
  // of rejecting a second user while the first answer is being prepared.
  let chain = Promise.resolve();
  let queued = 0;
  return createServer(async (req, res) => {
    if (req.method !== "POST" || !["/ask", "/bind", "/follow"].includes(req.url)) return res.writeHead(404).end();
    const respond = answer => res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(answer));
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
      const body = JSON.parse(raw);
      if (!validRequest(req.url, body)) return res.writeHead(400).end();
      // Delivery acknowledgement is synchronous and never loads a graph.
      if (req.url === "/bind") return respond(cache.bind(body));
      if (queued >= 3) return res.writeHead(503).end();
      const admitted = Date.now();
      const previous = chain;
      queued++;
      chain = new Promise(done => { release = done; });
      await previous;
      if (controller.signal.aborted || Date.now() - admitted > 60000) return res.writeHead(503).end();
      const answer = await (req.url === "/follow" ? cache.follow : cache.ask)(body, controller.signal);
      respond(answer);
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
