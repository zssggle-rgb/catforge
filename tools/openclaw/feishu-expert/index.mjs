import { createHash } from "node:crypto";
import { managerCard, followCard, choices } from "./card.mjs";
import { askWorker, bindCard, followWorker, replyCard } from "./transport.mjs";
import { continueWith } from "../manager-answer/dispatch.mjs";
import { explicitModels, mayNameProduct, modelText } from "../manager-answer/study-kit.mjs";
import { continueBrand } from "../manager-answer/studies/brand-joint.mjs";
import { hasStudyIntent } from "../manager-answer/study.mjs";

const ttl = 15 * 60_000;
const fallback = "本次未取得可核对的专家卡片，请提供品牌、完整型号和要分析的问题后重试。";
const unavailable = "原分析不可用，请重新查询原问题。";
const short = /^(?:选|看|查看|第|追问)?\s*([1-9]|1[0-2])\s*(?:款|个|题)?[。？?]?$/;
const contextQuestion = /^(?:那|再|这款|它|上述|这台|刚才|继续|为什么|具体|哪个渠道|只看|改看|换成)/u;
const shortContext = /^(?:那)?(?:为什么|具体(?:呢|点)?|继续|哪个渠道|这款呢|这台呢|它呢|怎么判断|怎么看|怎么核对)[？?。]?$/u;
const channelChange = /^(?:那)?(?:只看|改看|换成)?(专业电商|平台电商)(?:呢|怎么样)?[？?。]?$/u;
const topic = /竞品|竞争|对手|冲击|影响|销量|量价|卖得|低价|价格|降价|调价|成交|表现|目标人群|家庭|需求|客群|解决|对比|比较|取舍|价值|卖点|打动|争顾客|压力|优势|定位|购买|配置|渠道|谁更好|哪些产品|哪些冰箱|替代|哪款好|怎么选|反弹|先查谁|抢走|跟价|销售额|销额|复盘|掉量|便宜|恢复|还用查|核查|抢量|放量|少卖|降额|份额/i;
const alias = /[\p{Script=Han}a-z]{2,12}\s*[1-9]\d{2}(?!\d|\s*(?:元|毫米|厘米|mm|cm|台|号|年|天|周))/iu;
const productTopic = /画像|主打|宣传|能写|承诺|技术|防串味|嵌入|平嵌|装下|柜位|选购|收纳|分区|备选|榜单|争夺|排名|排第|哪款符合|谁卖|卖得|核心功能|适合谁/u;
// Leave the actual choice of expert to the planner. A model-shaped order
// number, a greeting, or a number alone is insufficient to take over chat.
const serviceRequest = /订单(?:号|编号|[\s:：#]*[a-z0-9０-９])|快递单|运单|查物流|何时发货|申请退货|退款|报修|验证码|手机号/iu;
const oralProduct = /产品介绍|产品说明|产品定义|特色|特点|亮点|长处|主推|主张|功能|强在哪|好在哪|厉害在哪/u;
const oralAudience = /(?:谁|哪类|哪些|哪种|什么样|什么人).{0,8}(?:住户|家庭|人群|用户|顾客|消费者|人用|人买)|(?:面向|针对|给|为|适合|适用|推荐给).{0,4}(?:谁|哪类人|什么人)/u;

function selectedQuestion(prior, selected) {
  // Substitute only the ambiguous subject, retaining the rest of the user's wording.
  const original = prior.prompt;
  const query = prior.requested;
  if (query && original.includes(query)) return original.replaceAll(query, () => selected);
  // A client may normalize the spacing of a brand + capacity alias.
  if (query) {
    const escaped = Array.from(query.replace(/\s/gu, ""), c => c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (escaped.length) {
      const match = new RegExp(escaped.join("\\s*"), "giu");
      if (match.test(original)) return original.replace(match, () => selected);
    }
  }
  return "原问题为「" + original + "」。其中要查的完整型号是 " + selected + "。仅补全该型号，沿用原问题和条件。";
}

function selectionMatches(prior, result, selected, resume) {
  if (result.version !== prior.version || result.question !== prior.question) return false;
  if (resume && (result.binding?.id !== resume.id || result.binding?.models?.length !== resume.models.length ||
      resume.models.some((model, i) => model !== result.binding.models[i]))) return false;
  if (result.models.length) {
    // The second picker can only resolve the other side of the same pair.
    if (!["CR-06", "PI-02"].includes(prior.question) || prior.confirmed?.length ||
        prior.field === result.field || ![prior.field, result.field].every(f => ["own", "competitor"].includes(f)) ||
        !prior.requested || !result.requested || prior.requested === result.requested) return false;
    const chosen = explicitModels(selected)[0] || selected;
    if (result.models.some(option => (explicitModels(option)[0] || option) === chosen)) return false;
    // Legacy CR-06 cards may predate task bindings. PI-02 always carries one.
    if (!resume) return prior.question === "CR-06";
    return resume.models.length === 2 && result.requested !== chosen &&
      resume.models.includes(chosen) && resume.models.includes(result.requested);
  }
  if (prior.question === "PI-02" && (result.subjects?.length !== 2 || new Set(result.subjects).size !== 2)) return false;
  return [...(prior.confirmed ?? []), selected].every(label => {
    if (result.subjects?.length)
      return result.subjects.some(model => label === model || label.endsWith(" " + model));
    // Older single-result cards have no typed subjects.
    const end = result.report.indexOf(label) + label.length;
    return end >= label.length && !/[A-Za-z0-9(-]/.test(result.report[end] ?? "");
  });
}

function compactCache(map, now) {
  for (const [key, row] of map) if (row.until <= now) map.delete(key);
  if (map.size >= 512) map.delete(map.keys().next().value);
}

export function createHandler({ agentId, socket }, { ask = askWorker, send = replyCard, studyIntent = hasStudyIntent,
  bind = bindCard, follow = followWorker, now = Date.now, log = () => {} } = {}) {
  const memory = new Map(), seen = new Map(), pending = new Set(), clarifications = new Map();
  return async (event, ctx) => {
    const c = event.ctx;
    const session = c?.SessionKey || event.sessionKey;
    if (c?.Provider !== "feishu" || (c.Surface && c.Surface !== "feishu") ||
        typeof session !== "string" || !session.startsWith("agent:" + agentId + ":") ||
        !["group", "direct"].includes(c.ChatType) ||
        ![c.SenderId, c.To].every(value => typeof value === "string" && value.trim()) ||
        event.sendPolicy !== "allow" || event.suppressUserDelivery ||
        event.suppressReplyLifecycle || event.isTailDispatch) return;
    const text = String(c.CommandBody || c.RawBody || c.BodyForAgent || "").trim();
    if (c.InboundEventKind && c.InboundEventKind !== "user_request") return;
    const key = createHash("sha256").update(JSON.stringify([c.AccountId, session,
      c.ChatType, c.To, c.SenderId, c.MessageThreadId])).digest("hex");
    const message = c.MessageSid || c.MessageSidFull;
    const time = now();
    compactCache(memory, time);
    compactCache(seen, time);
    compactCache(clarifications, time);
    const done = (status, final = 0) => {
      log(status);
      ctx.recordProcessed("completed", { reason: "catforge_" + status });
      ctx.markIdle("catforge_" + status);
      return { handled: true, queuedFinal: !!final, counts: { tool: 0, block: 0, final } };
    };
    const notice = msg => done("notice", Number(!!ctx.dispatcher.sendFinalReply({ text: msg })));
    if (message && seen.has(key + message)) return done("duplicate");
    const prior = memory.get(key);
    // A quote of a different card must never silently select the latest SKU.
    const quoted = [c.ReplyToId, c.ReplyToIdFull].filter(Boolean);
    // The notice has no card receipt. Never attach quoted replies to it.
    const waiting = clarifications.get(key);
    clarifications.delete(key);
    if (!text || text.startsWith("/") || event.images?.length) return;
    const supplement = !prior && !quoted.length && waiting?.values.includes(text) ? waiting : null;
    const number = short.exec(text);
    const matching = prior && choices(prior).findIndex(q => q === text);
    const index = number ? Number(number[1]) - 1 : matching ?? -1;
    const explicit = /^专家(?:分析|研究)?[\s，,：:]+/.test(text);
    if (!explicit && index < 0 && serviceRequest.test(text)) return;
    const change = text.match(channelChange);
    const brandUpdate = !explicit && index < 0 && continueBrand(prior, text, change);
    const model = mayNameProduct(text) || alias.test(modelText(text));
    const business = topic.test(text) || productTopic.test(text) || oralProduct.test(text) || oralAudience.test(text);
    const study = !explicit && index < 0 && !change && studyIntent(text);
    // A fresh category/brand question can start with 那 or 再. It must not
    // inherit the previous SKU or get stuck on its candidate selection.
    const contextual = !explicit && index < 0 && prior && !model &&
      (brandUpdate || change || (study ? /^(?:那)?(?:它|这款|这台)/u.test(text)
        : shortContext.test(text) || (business && contextQuestion.test(text))));
    if (!supplement && !explicit && !(prior && index >= 0) && !contextual && !study && !(model && business)) return;
    if (prior && (index >= 0 || contextual) && quoted.some(id => prior.message !== id))
      return notice("请针对最新卡片回复，或带上完整型号重新提问。");
    if (contextual && prior.models.length && index < 0) return notice("请先回复卡片序号确定型号。");
    if (!/^om_[A-Za-z0-9_-]+$/.test(message || "")) return notice(fallback);
    seen.set(key + message, { until: time + ttl });
    if (pending.has(key)) return notice("上一张专家卡片正在生成，请稍后再问。");
    pending.add(key);
    if (index < 0 && !contextual) memory.delete(key);
    const signal = AbortSignal.any([...(ctx.abortSignal ? [ctx.abortSignal] : []), AbortSignal.timeout(230000)]);
    try {
      let card, result;
      if (text.length > 800) return notice("请把问题缩短到 800 字以内。");
      if (prior && index >= 0 && index >= choices(prior).length) return notice("请回复上一张卡片中列出的序号。");
      if (prior && index >= 0 && !prior.models.length) {
        if (!prior.bound) return notice(unavailable);
        const question = prior.followUps[index].question;
        const item = await follow(socket, { session: key, origin: prior.origin }, prior.message,
          { number: index + 1, question }, signal);
        if (memory.get(key) !== prior || prior.until <= now() || item?.question !== question ||
            typeof item.answer !== "string" || !item.answer.trim()) return notice(unavailable);
        card = followCard({ question, answer: item.answer });
      } else {
        let prompt = supplement ? text + "，" + supplement.prompt : text.replace(/^专家(?:分析|研究)?[\s，,：:]+/, "");
        const selected = prior && index >= 0 ? prior.models[index] : null;
        if (selected) prompt = selectedQuestion(prior, selected);
        else if (brandUpdate) prompt = brandUpdate;
        else if (contextual && prior.binding && !prior.models.length) {
          const models = prior.binding.models.join(" 和 ");
          if (change) {
            const base = prior.prompt.replace(/(?:只看|改看|换成)?(?:专业电商|平台电商)/g, "");
            prompt = change[1] + "，" + base.replace(/^[，, ]+/, "");
          } else prompt = models ? models + "，" + text : text;
        } else if (contextual) prompt = "上次问题为「" + prior.prompt + "」。本次问题为「" + text + "」。沿用原型号重新查询。";
        const resume = selected ? continueWith(prior, selected) : undefined;
        result = await ask(socket, prompt, signal, resume, { session: key, origin: message });
        if (result.clarification) {
          const offer = result.supplement;
          if (!offer || selected || contextual || supplement) return notice(result.clarification);
          signal.throwIfAborted();
          const field = offer.question === "MR-05" ? "品类" : "成交渠道";
          const subject = offer.question === "PR-02" ? "品牌比较条件" : "机型";
          const sent = notice("请确认" + field + "。两分钟内直接回复" + offer.values.join("、") +
            "中的一项，我会保留原问题和" + subject + "继续查询。");
          if (sent.queuedFinal) clarifications.set(key, { ...offer, prompt, until: now() + 120_000 });
          return sent;
        }
        if (brandUpdate && (result.question !== "CI-01" || result.version !== prior.version)) return notice(unavailable);
        if (supplement && result.question !== supplement.question) return notice(unavailable);
        if (result.text !== result.report + "\n\n" + result.action || !result.version || !result.source)
          throw Error("missing verified brief");
        if (selected && !selectionMatches(prior, result, selected, resume))
          return notice("候选型号或数据版本已变化，请用完整型号重新查询。");
        if (selected) result.confirmed = [...(prior.confirmed ?? []), selected];
        if (contextual && result.version !== prior.version) return notice("图谱版本已更新，请重新指定型号查询。");
        result = { ...result, followUps: result.followUps.map(({ question }) => ({ question })),
          prompt: contextual && !brandUpdate && !result.binding && !result.models.length ? prior.prompt : prompt };
        card = managerCard(result);
      }
      signal.throwIfAborted();
      const sent = await send(ctx.cfg.channels.feishu, message, card, Boolean(c.MessageThreadId), signal);
      if (result) {
        // Only the real send receipt may activate a recommendation. A failed
        // acknowledgement does not undo the primary or resend the card.
        let bound = false;
        if (!result.models.length && result.followUps.length) {
          try {
            const ack = await bind(socket, { session: key, origin: message }, sent, card, signal);
            bound = ack?.bound === true;
          } catch { log("follow_unavailable"); }
        }
        memory.set(key, { ...result, origin: message, message: sent, bound, until: now() + ttl });
      }
      return done("delivered", 1);
    } catch (error) {
      if (ctx.abortSignal?.aborted) return done("cancelled");
      if (error.message === "busy") return notice("专家正在分析另一项请求，请稍后重试。");
      if (prior && index >= 0 && !prior.models.length) return notice(unavailable);
      log("failed_" + (error.message.startsWith("card rejected") ? "card" : "analysis_or_delivery"));
      return notice(fallback);
    } finally { pending.delete(key); }
  };
}

export default {
  id: "catforge-feishu-expert",
  name: "CatForge 飞书专家卡片",
  register(api) {
    const handle = createHandler(api.pluginConfig, { log: s => api.logger.info("catforge-feishu " + s) });
    api.on("reply_dispatch", handle, { timeoutMs: 240000 });
  },
};
