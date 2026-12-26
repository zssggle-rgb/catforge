import { randomUUID } from "node:crypto";
import { checkChannelScope, confirmChannelRequest, hasUnresolvedVariant, Clarify, explicitModels, modelText,
  outsideProducts, weakSalesContext, withSubjects } from "./study-kit.mjs";
import { planStudy, studyCatalog, weeklySubject } from "./study.mjs";
import { bindSubjects } from "./subjects.mjs";
export { confirmSubjects } from "./subjects.mjs";
export { Clarify, explicitModels };

export async function planConfirmed(prompt, subjects, classify, resume, modules) {
  return withSubjects(subjects, async () =>
    bindSubjects(await plan(prompt, classify, resume, modules), subjects));
}

// One registry for scheduling and receipt validation. Roles are candidates;
// only the graph grant can resolve ownership and authorize a model.
export const experts = {
  "CR-05": ["analyze_new_competitor_impact", "competitor-relations", "对手与选购关系"],
  "CR-06": ["compare_products", "competitive-comparison", "双品取舍"],
  "PR-05": ["get_sku_profile", "product-definition", "产品定义"],
  "CI-04": ["get_sku_profile", "consumer-demand", "人群与需求"],
  "BA-05": ["analyze_key_product_performance", "business-performance", "单品经营"],
  "CR-07": ["analyze_new_competitor_impact", "competitor-dynamics", "竞争压力"],
};

const unique = items => [...new Set(items)];
const choice = /怎么选|如何选|选哪|取舍|更适合|哪款更?好|谁更好|卖点|配置|优缺点|功能/;
const shopping = text => choice.test(text) || /符合|对比|比较|区别|差异|机身|柜位|预留|更窄|宽度|深度|厚度|装下/.test(text);
const sales = /谁卖|卖得|卖的|销量|销售|销额|量价|份额|成交|增长|走势|业绩|环比/;
const ranking = /竞品榜|榜单|上榜|原榜|排第|名次|排名|排在/;
const rival = /(?:哪些|哪几|哪个|哪款|什么|主要|直接|谁是).{0,5}(?:竞品|竞争对手|对手|替代品)|竞品反查|直接竞争|争顾客|争夺|跟谁竞争|和谁竞争|哪些.{0,6}竞争|哪几款.{0,6}竞争|备选|替代谁/;
const consumer = /哪些家庭|什么家庭|适合谁|为谁|哪类人|人群|用户画像|客群|需求|难题|解决.{0,6}问题/;
const product = /卖点|技术|产品价值|产品定位|功能|配置|主张|宣传|承诺|靠什么|主打|产品定义/;
const price = /均价|成交价|更便宜|谁便宜|价差|价格差|谁更贵/;
const alias = /[\p{Script=Han}A-Za-z]{2,12}\s*[1-9]\d{1,3}(?:[lL升]|冰箱)?/u;

function requireThat(ok, message = "请补充品牌、完整型号及要比较的内容。") {
  if (!ok) throw new Clarify(message);
}

function intent(text, count) {
  if (/冲击|抢量|抢走|跟价|竞争压力|威胁|影响.{0,10}(?:产品|销量|我品|我们)|对手降价|低价.{0,16}影响/.test(text)) return "CR-07";
  if ((ranking.test(text) && !/销量排名|销售排名|市场排名/.test(text)) || rival.test(text)) return "CR-05";
  if (/先查谁|先看谁|复盘|复制|多款经营/.test(text)) return "BA-05";
  if (price.test(text) && !shopping(text.replace(/价格差异|均价差异/g, "")) && !/谁卖|销量|份额/.test(text)) return "BA-05";
  if (count === 2 && (shopping(text) || sales.test(text))) return "CR-06";
  if (count === 1 && consumer.test(text)) return "CI-04";
  if (count === 1 && product.test(text)) return "PR-05";
  if (count === 1 && (sales.test(text) || /反弹|经营|报价|复苏|少卖|低价|恢复|价格|店铺|掉量/.test(text))) return "BA-05";
}

function businessFocus(text) {
  if (/经验|复制|借鉴/.test(text)) return "learning";
  if (/报价|店铺|链接/.test(text)) return "offers";
  if (price.test(text)) return "prices";
  if (/恢复|反弹|还用查/.test(text)) return "recovery";
  if (/多少钱|少卖.{0,5}元|销售额.{0,5}多少/.test(text)) return "revenue";
  if (/多少台|几台/.test(text)) return "units";
  return "review";
}

function conditions(prompt) {
  requireThat(!/(?:不要|不看|不含|不包含|除去|剔除|去掉|排除掉?|除了?)\s*(?:专业|平台)电商|(?:平台|专业)电商(?:除外|以外)/.test(prompt),
    "为避免混入排除项，请只写要查询的成交渠道。");
  const channels = unique(prompt.match(/平台电商|专业电商/g) ?? []);
  const dates = prompt.match(/\d{2,4}W\d\d|(?:最近|近|前|过去)[零一二两三四五六七八九十百\d]+[周月天]|\d{4}年|\d{1,2}[月日]|上月|上周|昨天|昨日|本月|去年/gi) ?? [];
  const sizes = [...prompt.replace(/\s+/gu, "").matchAll(/(机身|整机|柜位|柜体|橱柜|预留|开口|空间)?的?(宽|深|厚)(?:度)?(不超过|最多|不能超过|只有|上限为?|最大为?|限制在|不得超过|≤|仅|为)?(\d+(?:\.\d+)?)(厘米|毫米|cm|mm)(以内|以下)?/giu)];
  requireThat(sizes.length <= 1 && (prompt.match(/\d\s*(?:毫米|厘米|cm|mm)/gi)?.length ?? 0) <= 1,
    "请一次指定一个尺寸方向和上限。");
  const dimension = sizes.map(([, object, axis, limit, value, unit, after]) =>
    ({ object, axis, limit: limit || after, value, unit }))[0];
  requireThat(!/(?:宽|深|厚|高).{0,8}\d+(?:\.\d+)?\s*(?:厘米|毫米|cm|mm)/i.test(prompt) || dimension,
    "请说明是机身还是柜位，并明确宽度或深度的上限和单位。");
  return { channels, dates, dimension };
}

// A classifier can select only a registry entry and quote input spans. No tool,
// URL, model suffix, filter, grant or caller identity comes from generated text.
async function identify(prompt, classify) {
  const exact = unique(explicitModels(prompt));
  const rest = exact.reduce((s, model) => s.replaceAll(model, ""), modelText(prompt))
    .replace(/(?:度|宽|深|厚|最多|超过|上限|仅|只有|≤|为)?\s*\d+(?:\.\d+)?\s*(?:CM|MM|厘米|毫米|元|台|周|天|年)/g, "");
  const uncertain = !exact.length || alias.test(rest);
  const fixed = intent(prompt, uncertain ? 0 : exact.length);
  if (fixed && !uncertain) return { question: fixed, models: exact, via: "rule" };
  // A short, leading brand + capacity is an exact lookup span, not an
  // authorization or a full SKU. Let MCP decide whether to ask for a choice.
  const leading = prompt.match(/^([\p{Script=Han}]{2,4}\s*[1-9]\d{2}(?:[lL升])?)(?![0-9A-Z]|元|台|毫米|厘米)/iu)?.[1];
  if (!exact.length && leading && !alias.test(rest.slice(leading.length))) {
    const question = intent(prompt, 1);
    if (question) return { question, models: [leading], via: "rule" };
  }
  const suggestion = await classify(prompt);
  requireThat(suggestion && Array.isArray(suggestion.models) && typeof suggestion.cue === "string" &&
    suggestion.cue.trim() && prompt.includes(suggestion.cue) && Object.hasOwn(experts, suggestion.question),
    "请说明要查产品本身、适用人群、竞品名单、两款取舍、经营表现还是竞争冲击。");
  // Complete model codes are already bound to the input. A classifier that
  // quotes the brand as well must not invalidate or replace those codes.
  const models = !uncertain ? exact : suggestion.models.map(x => {
    requireThat(typeof x === "string" && x.length <= 80 && prompt.includes(x));
    if (exact.includes(modelText(x))) return modelText(x);
    const end = prompt.indexOf(x) + x.length;
    requireThat(x.match(alias)?.[0] === x && rest.includes(x.toUpperCase()) &&
      !/[A-Z0-9]/i.test(prompt[end] ?? ""));
    return x;
  });
  requireThat(unique(models).length === models.length && exact.every(x => models.includes(x)));
  const source = modelText(prompt);
  models.sort((a, b) => source.indexOf(modelText(a)) - source.indexOf(modelText(b)));
  const unused = models.reduce((s, model) => s.replaceAll(model.toUpperCase(), ""), rest);
  requireThat(!alias.test(unused), "机型或数字条件还未确认，请使用完整型号。");
  requireThat(suggestion.question !== "CR-06" || models.length === 2, "请确认两款产品的完整型号。");
  const question = intent(prompt, models.length) ?? suggestion.question;
  return { question, models, via: "skill" };
}

/** @typedef {{question:string,models:string[],via:string}} Intent
 * @typedef {Intent & {id:string,prompt:string,tool:string,skill:string,required:string[],
 *  conditions:ReturnType<typeof conditions>,args:object}} Task */

/** @returns {Promise<Task>} */
export async function plan(prompt, classify, resume, modules, pricing) {
  requireThat(!pricing || !resume, "请单独确认试算或选款条件，不能沿用选款回复。");
  requireThat(typeof prompt === "string" && prompt.trim() && prompt.length <= 1800);
  requireThat(!hasUnresolvedVariant(prompt), "款型信息还未确认，请提供包含后缀的完整型号。");
  // Only an unqualified single-model request can use this combined view.
  // Keep explicit peers, channel filters, price scenarios and follow-ups intact.
  const subject = !resume && !pricing && weeklySubject(prompt);
  if (subject) {
    const request = subject + " 经营诊断";
    const task = planStudy(request, conditions(request), intent, undefined, modules);
    if (task?.question === "BA-06") return { ...task, prompt, weekly: true };
  }
  const restrictedChannel = /只看\s*(?:专业|平台)电商/u.test(prompt);
  const constraints = conditions(prompt);
  const store = /(?:京东|天猫|苏宁|拼多多|抖音|淘宝|快手|线下|自营店|旗舰店)/.test(outsideProducts(prompt));
  const channelMessage = "当前简报只能区分平台电商和专业电商，无法将某个店铺或平台当作成交渠道。";
  const selection = resume && resumeChoice(prompt, resume);
  // Neither an isolated diagnosis nor a generic recap can retain both goals.
  // A missing channel is handled inside the pair as a pending trial.
  const joint = weakSalesContext(prompt) !== undefined;
  const clarifyCut = "请分开说明要核对的销量变化和拟议降价，保留渠道及活动条件。";
  if (!resume || Object.hasOwn(studyCatalog, resume.question)) {
    const study = planStudy(prompt, constraints, intent, resume, modules, pricing);
    if (study) {
      if (restrictedChannel) checkChannelScope(prompt, study);
      requireThat(!joint || study.study.sequence.join(",") === "BA-06,PS-01", clarifyCut);
      requireThat(!store || ["CS-02", "CS-03"].includes(study.question), channelMessage);
      confirmChannelRequest(prompt, study);
      return study;
    }
    requireThat(!resume, "该项研究已变更，请重新提出完整问题。");
  }
  if (restrictedChannel) checkChannelScope(prompt);
  requireThat(!store, channelMessage);
  requireThat(!joint, clarifyCut);
  const identified = selection || await identify(prompt, classify);
  confirmChannelRequest(prompt, identified);
  const { question, models } = identified;
  const [tool, skill, output] = experts[question];
  const [first, second, ...others] = models;
  requireThat(first && models.length <= 6);
  requireThat(second || !sales.test(prompt) || !(consumer.test(prompt) || product.test(prompt)) ||
    question === "CR-07", "同时涉及产品或人群与经营表现，请先选一项研究。");
  const [channel] = constraints.channels.length === 1 ? constraints.channels : [];
  const required = [output];
  if (question === "BA-05" || question === "CR-07" || question === "CR-06") {
    const recent = d => /^(?:最近|近|过去)(?:4|四)周$/.test(d);
    requireThat(constraints.dates.every(d => recent(d) ||
      (/^前(?:4|四)周$/.test(d) && constraints.dates.some(recent))),
      "当前经营简报按最近四个完整周与前四周对照，暂时无法按指定日期查询。");
  }
  const args = { lookup: "model", compact: true, plan: true };
  if (resume) args.version = resume.version;
  requireThat(!constraints.dimension || question === "CR-06",
    "当前尺寸筛选需要指定两款产品，请提供双方型号和尺寸上限。");
  if (question === "BA-05") {
    const focus = businessFocus(prompt);
    Object.assign(args, { own: first, view: "business_performance", focus });
    if (channel) args.channel = channel;
    if (second && focus === "prices") {
      requireThat(!others.length);
      args.reference_model = second;
    } else if (second) args.other_own = models.slice(1);
  } else if (question === "CR-07") {
    Object.assign(args, { competitor: first, view: "dynamics", focus: /跟价|价格优势/.test(prompt) ? "prices" : "impact" });
    if (second) args.own_skus = models.slice(1);
    if (channel) args.trade_channel = channel;
  } else {
    args.prompt = prompt;
    if (question === "CR-05") {
      requireThat(!others.length && (!second || models.every(x => explicitModels(prompt).includes(x))),
        "查询指定两款的榜单关系时，请提供双方完整型号。");
      args.view = "both";
      args[!second && /哪些竞品|哪几款竞品|哪些对手|主要对手|直接竞品/.test(prompt) ? "own" : "competitor"] = first;
      if (ranking.test(prompt)) required.push("原榜");
    } else if (question === "CR-06") {
      requireThat(second && !others.length, "请分别提供要比较的两款产品。");
      Object.assign(args, { own: first, competitor: second, view: "competitive_comparison" });
      if (channel) args.channel = channel;
      if (sales.test(prompt)) required.push("成交");
      if (choice.test(prompt)) required.push("选购");
      if (constraints.dimension) required.push("尺寸");
    } else {
      requireThat(!second, "请一次指定一款产品，或说明两款如何比较。");
      Object.assign(args, { sku: first, profile_type: question === "CI-04" ? "consumer_demand" : "product_definition" });
    }
  }
  return { ...identified, id: resume?.id ?? randomUUID(), prompt, tool, skill: "catforge-" + skill, required,
    conditions: constraints, args };
}

function resumeChoice(prompt, previous) {
  const { models, question, version } = previous;
  requireThat((Object.hasOwn(experts, question) || Object.hasOwn(studyCatalog, question)) &&
    typeof version === "string" && version &&
    typeof previous.id === "string" && /^[a-f0-9-]{36}$/i.test(previous.id) &&
    Array.isArray(models) && models.every(x => typeof x === "string" && x && modelText(prompt).includes(modelText(x))) &&
    explicitModels(prompt).every(x => models.includes(x)));
  return { question, models, via: "selection" };
}
