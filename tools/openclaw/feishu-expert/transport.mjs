import { createHash } from "node:crypto";
import { request } from "node:http";

function requestWorker(socketPath, path, body, signal) {
  return new Promise((resolve, reject) => {
    const req = request({ socketPath, path, method: "POST", signal }, res => {
      let data = "";
      res.setEncoding("utf8");
      res.on("data", part => {
        data += part;
        if (data.length > 128000) res.destroy(Error("oversize"));
      });
      res.on("error", reject);
      res.on("end", () => {
        if (res.statusCode === 503) return reject(Error("busy"));
        if (res.statusCode !== 200) return reject(Error("unavailable"));
        try { resolve(JSON.parse(data)); } catch { reject(Error("invalid worker response")); }
      });
    });
    req.on("error", reject);
    req.end(JSON.stringify(body));
  });
}

export function askWorker(socketPath, prompt, signal, resume, scope) {
  return requestWorker(socketPath, "/ask", { prompt, resume, scope }, signal);
}

export function cardDigest(card) {
  return createHash("sha256").update(JSON.stringify(card)).digest("hex");
}

// Only the trusted gateway supplies scope and the Feishu delivery receipt.
// No chat text is parsed as a protocol object, credential or tool parameter.
export function bindCard(socketPath, scope, card, content, signal) {
  return requestWorker(socketPath, "/bind", { scope, card, digest: cardDigest(content) }, signal);
}

export function followWorker(socketPath, scope, card, { number, question }, signal) {
  return requestWorker(socketPath, "/follow", { scope, card, number, question }, signal);
}

const base = "https://open.feishu.cn/open-apis/";
async function post(path, data, signal, token) {
  const r = await fetch(base + path, {
    method: "POST", redirect: "error",
    headers: { "Content-Type": "application/json", ...(token && { Authorization: "Bearer " + token }) },
    body: JSON.stringify(data), signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
  });
  if (!r.ok) throw Error("Feishu HTTP " + r.status);
  return r.json();
}

// Only the host's current inbound message can be the target. Never use
// an ID, URL or recipient from a tool result or from the user's text.
export async function replyCard(cfg, messageId, card, inThread, signal, send = post) {
  // Existing installations may keep the app secret as an OpenClaw env reference.
  const ref = cfg?.appSecret;
  const secret = ref?.source === "env" && ref.id === "FEISHU_APP_SECRET"
    ? process.env.FEISHU_APP_SECRET : ref;
  if (!/^om_[A-Za-z0-9_-]+$/.test(messageId) || !cfg?.appId || typeof secret !== "string" || !secret ||
      (cfg.domain && cfg.domain !== "feishu")) throw Error("unsupported Feishu account");
  const auth = await send("auth/v3/tenant_access_token/internal", {
    app_id: cfg.appId, app_secret: secret,
  }, signal);
  if (auth.code !== 0 || !auth.tenant_access_token) throw Error("Feishu authorization unavailable");
  const uuid = createHash("sha256").update("cf-card:" + messageId).digest("hex").slice(0, 40);
  const reply = await send("im/v1/messages/" + messageId + "/reply", {
    msg_type: "interactive", content: JSON.stringify(card), uuid, reply_in_thread: inThread,
  }, signal, auth.tenant_access_token);
  if (reply.code !== 0 || !reply.data?.message_id) throw Error("card rejected " + Number(reply.code));
  return reply.data.message_id;
}
