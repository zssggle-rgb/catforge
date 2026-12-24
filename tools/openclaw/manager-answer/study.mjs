import { createHash, randomUUID } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { capacityMentions, Clarify, explicitModels, modelText, requireInput, subjectPrefix } from "./study-kit.mjs";
import { planReview, reviewIntent } from "./brand-review-plan.mjs";
import { jointOrder } from "./joint-study.mjs";
import { needChoice } from "./studies/need-choice.mjs";
import { checkParticipants } from "./study-participants.mjs";
import { consumePricingTicket } from "./confirmed-pricing.mjs";
import { marketName } from "./studies/market-scope.mjs";

// Only locally reviewed modules may supply intent, query and presentation code.
// No part of the question, history or model output participates in file lookup.
const require = createRequire(import.meta.url);
const catalog = JSON.parse(readFileSync(new URL("./studies.json", import.meta.url), "utf8"));
const available = new Map();
for (const [id, metadata] of Object.entries(catalog)) {
  if (!/^[A-Z]{2}-\d{2}$/.test(id) || !/^catforge-[a-z-]+$/.test(metadata.skill) ||
      !/^[a-z_]+$/.test(metadata.tool)) throw Error("invalid study registration");
  Object.freeze(metadata);
  const path = new URL("./studies/" + id + ".mjs", import.meta.url);
  if (!existsSync(path)) continue;
  const adapter = require(fileURLToPath(path)).default;
  if (!["match", "args", "present"].every(key => typeof adapter?.[key] === "function"))
    throw Error("incomplete study " + id);
  available.set(id, adapter);
}
export const studyCatalog = Object.freeze(catalog);

const labels = { 冰箱: "REFRIGERATOR", 空调: "AC", 彩电: "TV", 电视: "TV",
  电热水器: "ELECTRIC_WATER_HEATER", 油烟机: "RANGE_HOOD", 冰柜: "FREEZER", 洗衣机: "WASHER" };
const codes = new Set(Object.values(labels));
const unique = items => [...new Set(items)];

function categories(prompt) {
  const names = Object.keys(labels).filter(label => prompt.includes(label));
  const words = modelText(prompt).match(/[A-Z0-9_-]+/g) ?? [];
  return unique([...names.map(label => labels[label]), ...words.filter(word => codes.has(word))]);
}

// A brand and capacity is only a literal span for an authorized MCP lookup.
// Do not trim a longer model to a capacity or treat a price or week as a model.
function subjects(prompt) {
  const text = modelText(prompt);
  const exact = explicitModels(prompt);
  const found = exact.map(value => [text.indexOf(value), value]);
  for (const { prefix, index, end } of capacityMentions(prompt)) {
    const brand = subjectPrefix(prefix, text.slice(end)).split(/(?:为什么|如果|请问|帮我|分析|看看|比较|对比|换成|关于|查下|一下|顾客|选择|买|给|与|跟|把|查|看|和|对|比|用|或|选|的(?=.{2})|让|为|问|是|从|将|到|冰箱|竞品|我品|平台电商|专业电商)/u).at(-1);
    if (brand.length < 2 || brand.length > 6 || /(?:近|第|价格|预算|降价|价位|最近|过去|下调|上调|增长|销售|补贴|降至|前|销量|市场|达到|宽度|深度|不超|超过)$/.test(brand)) continue;
    const start = index + prefix.length - brand.length;
    found.push([start, prompt.slice(start, end)]);
  }
  return unique(found.sort((a, b) => a[0] - b[0]).map(pair => pair[1]));
}

// “哪些市场已有方案而我方缺位” asks about supply. Keep separate map
// requests ambiguous. Only the tie-breaker sees the shortened clause.
function layoutScope(ctx, leaders) {
  if (leaders.length !== 2 || ctx.models.length || !ctx.prompt.includes("哪些市场")) return;
  const layout = leaders.find(row => row.id === "PR-04");
  const map = leaders.find(row => row.id === "MR-03");
  if (!map || !layout || /机型|型号|几款|共同|战场|划分/u.test(ctx.prompt)) return;
  for (const clause of ctx.prompt.split(/[，,。！？!?；;]/u)) {
    if (!clause.includes("哪些市场")) continue;
    const rest = Object.freeze({ ...ctx, prompt: clause.replace("哪些市场", "") });
    if (rest.prompt.includes("哪些市场") || layout.adapter.match(rest) !== 2) return;
  }
  // Keep 市场 so the catalog adapter can still detect rosters and intersections.
  // 产品定位重叠 concerns product positioning, not intersecting market members.
  const prompt = ctx.prompt.replaceAll("哪些市场", "市场").replace(/定位(?:重叠|重合)/gu, "定位重复");
  if (!map.adapter.match(Object.freeze({ ...ctx, prompt }))) return layout;
}

// "价格关系怎么定" is about the ladder, and the extra value of an adjacent
// model can qualify its price gap. Mask only those phrases for the competing
// matchers. PS-03 still validates the original prompt, including both channels.
function ladderScope(ctx, leaders) {
  if (leaders.length < 2 || ctx.models.length ||
      leaders.some(row => !["PS-03", "PS-01", "PR-01", "PR-03"].includes(row.id))) return;
  const ladder = leaders.find(row => row.id === "PS-03");
  if (!ladder || /[「“"]|试算|试价|调价|降价|涨价|直减|折扣|优惠/u.test(ctx.prompt)) return;
  const prompt = ctx.prompt
    .replace(/价格(?:关系|结构|档位|梯度)怎么定/gu, " ")
    .replace(/((?:相邻|同门|同系列)(?:型号|机型|产品|款)(?:多)?提供)(?:什么|哪些)价值(?=才?值得拉开价差)/gu, "$1 ");
  if (prompt === ctx.prompt) return;
  const rest = Object.freeze({ ...ctx, prompt });
  if (leaders.every(row => row === ladder || row.adapter.match(rest) === 0)) return ladder;
}

const newProduct = new RegExp("下一?[款台代]|新(?:产品|款|" + Object.keys(labels).join("|") + ")", "u");
// Leave the actual audience, conditions and any other clause for the two
// adapters to check. Do not consume "容声服务谁" as a question about a new SKU.
const targetAudience = /(^|[，,、：:]|新产品|新款)(?:主要|重点|优先|应该|应当|要|该){0,2}(?:(?:服务|面向|针对|适合|主攻|卖给|瞄准|给|为)(?=谁|哪|什么)|目标(?:客群|人群|消费者|用户|客户|顾客|受众|家庭|群体)(?=是|有|[，,。？?；;、]|$))/u;

// Only remove a planning cue for the neighboring matcher. The design
// adapter must still validate the whole original question.
function innovationScope(ctx, leaders) {
  if (leaders.length !== 2 || ctx.models.length) return;
  const design = leaders.find(row => row.id === "PI-01" || row.id === "PI-03");
  if (!design) return;
  const neighbor = leaders.find(row => row !== design);
  const text = ctx.prompt.replace(marketName, " ").replace(/\s+/gu, "");
  if (/另外|另问|再查|同时查|另看|还想|竞品|对手|竞争品牌|现有品牌|当前品牌/u.test(text)) return;
  let rest;
  if (design.id === "PI-01" && neighbor.id === "CI-01") {
    if (!newProduct.test(text) || !/定义|设计|开发|规划/u.test(text)) return;
    rest = text.replace(targetAudience, "$1 ");
  } else if (design.id === "PI-01" && neighbor.id === "CR-02") {
    // A week can be a cutoff, not an observed change. Keep launch and
    // price actions visible even when the week is their only time cue.
    if (!/新品|新款/u.test(text) || !/定义|设计|开发|规划|立项|试制/u.test(text) ||
        action.test(text) || /上市|推出|策略|战略|主推|重心/u.test(text)) return;
    rest = text.replace(/(?:业务周|末周)?(?:20)?\d{2}W\d{2}|第[一二三四五六七八九十零\d]+周/giu, " ");
  } else if (design.id === "PI-03" && neighbor.id === "CR-01") {
    if (!/补位/u.test(text) || !/合并|退出|保留|去留/u.test(text)) return;
    rest = text.replace(/负责主销(?=[、,，和与或]升级)/u, " ");
  }
  if (rest && rest !== text && neighbor.adapter.match(Object.freeze({ ...ctx, prompt: rest })) === 0) return design;
}

function candidates(ctx, modules) {
  const choice = needChoice(ctx, modules);
  if (choice) return [choice];
  const matches = [];
  for (const [id, adapter] of modules) {
    const priority = adapter.match(ctx);
    if (!Object.hasOwn(catalog, id) || ![0, 1, 2].includes(priority)) throw Error("invalid study match");
    if (priority) matches.push({ id, adapter, priority });
  }
  const best = matches.some(x => x.priority === 2) ? 2 : 1;
  const leaders = matches.filter(x => x.priority === best);
  // The choice between copy, price and no change has its own signed diagnosis.
  const decision = leaders.find(row => row.id === "BA-06" && row.adapter.tradeoff?.(ctx));
  if (decision && leaders.every(row => ["BA-06", "CS-01", "PS-01"].includes(row.id))) return [decision];
  const joint = leaders.find(row => row.id === "CI-01" && row.adapter.brandJoint?.(ctx));
  if (joint) return [joint];
  const scoped = best === 2 && (layoutScope(ctx, leaders) ?? ladderScope(ctx, leaders) ?? innovationScope(ctx, leaders));
  return scoped ? [scoped] : leaders;
}

function context(prompt, constraints) {
  const scope = categories(prompt);
  const models = Object.freeze(subjects(prompt));
  const { channels, dates, dimension } = constraints;
  const ctx = Object.freeze({ prompt, models, category: scope.length === 1 ? scope[0] : undefined,
    channels: Object.freeze(channels), dates: Object.freeze(dates), dimension: dimension && Object.freeze(dimension),
    channel: channels.length === 1 ? channels[0] : undefined });
  return { ctx, scope };
}

// The Feishu admission filter and the worker must agree before either one
// takes a single-model operating question away from a specialist route.
export function weeklySubject(prompt) {
  const codes=explicitModels(prompt);
  if (codes.length!==1) return;
  const topic=modelText(prompt).replace(codes[0],"").replace(/[\s,!?。]/gu,"");
  if (/^(?:请|帮我)?(?:看一下|分析一下)?(?:我的产品|这款|的)?(?:经营五问|经营诊断|最近经营得怎么样|哪些竞(?:品|争对手)正在对我产生威胁|与竞品相比有什么优势和不足|卖点是否需要调整|价格是否需要调整(?:为什么)?)$/u.test(topic))
    return codes[0];
}

export function hasStudyIntent(prompt, modules = available) {
  if (!modules.size || typeof prompt !== "string" || prompt.length > 1800) return false;
  if (modules.has("BA-06") && weeklySubject(prompt)) return true;
  const { ctx } = context(prompt, { channels: unique(prompt.match(/平台电商|专业电商/g) ?? []), dates: [] });
  return modules.has("BA-01") && reviewIntent(ctx) || riskConflict(ctx, modules) ||
    candidates(ctx, modules).some(x => x.priority === 2 || ctx.models.length || ctx.category);
}

function ensureScope(args, ctx) {
  if (!args || Object.getPrototypeOf(args) !== Object.prototype ||
      ["version", "token", "prompt", "url", "tool", "plan", "recipient", "follow_up", "analysis_id"].some(k => k in args) ||
      args.ai || args.category_code && args.category_code !== ctx.category) throw Error("invalid study parameters");
  if (!checkParticipants(ctx.question, args, ctx)) {
    const models = ["sku", "own", "competitor", "sibling"].map(k => args[k]).filter(Boolean);
    requireInput(models.length === ctx.models.length && models.every(x => ctx.models.includes(x)) &&
      new Set(models).size === models.length && (!models.length || args.lookup === "model"),
      "请核对该问题需要的机型数量和角色，并提供完整型号。");
  }
  requireInput(ctx.category || ctx.models.length, "请说明要分析的品类。");
  if (ctx.category) args.category_code = ctx.category;
  const channel = args.channel ?? args.trade_channel;
  requireInput(!ctx.channel || ctx.channel === channel, "此项研究不能忽略您指定的渠道，请确认该题支持的渠道范围。");
  requireInput(!channel || ctx.channels.includes(channel), "请明确要查询的渠道。");
  requireInput(!ctx.dimension || args.conditions?.length ||
    ctx.question === "CS-01" && args.need_choice?.opening, "该问题无法直接套用尺寸条件，请单独确认尺寸范围。");
}

// Compare the actual requests across a numbered reply. Hide the values in
// the picker binding. The model in each role may become a full identifier,
// but its position in the question, and all business conditions, must stay.
function scopeDigest(primary, version, index, task) {
  const question = primary.study.sequence[index];
  const args = task ? { ...task.args } : null;
  if (args) {
    delete args.version;
    for (const role of ["sku", "own", "competitor", "sibling"]) {
      if (args[role]) args[role] = task.models.indexOf(args[role]);
    }
  }
  const request = JSON.stringify([primary.id, version, index, question, catalog[question].tool, args], (_, value) =>
    value && typeof value === "object" && !Array.isArray(value) ?
      Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]])) : value);
  return createHash("sha256").update(request).digest("hex");
}

export function selectionScopes(primary, version) {
  return [primary, ...(primary.additional ?? []).map(item => item.task)]
    .map((task, index) => scopeDigest(primary, version, index, task));
}

function checkSelection(primary, resume) {
  const saved = resume.studyScopes, current = selectionScopes(primary, resume.version);
  requireInput(Array.isArray(saved) && saved.length === current.length && saved[0] === current[0],
    "选款前后的查询条件不一致，请用完整型号和原条件重新提问。");
  for (const [i, item] of (primary.additional ?? []).entries()) {
    // A newly resolved alias can make a previously incomplete request valid.
    // A new clarification needs no read. Preserve either adapter decision.
    if (!item.task || saved[i + 1] === current[i + 1] ||
        saved[i + 1] === scopeDigest(primary, resume.version, i + 1)) continue;
    primary.additional[i] = { title: item.title,
      missing: "选款前后这项研究的条件不一致，已保留主答，请带完整型号和原条件单独核对。" };
  }
}

// Validate the untouched request with both reviewed scope parsers before any data access.
const scopePairs = [["PR-01", "PR-03"], ["MR-01", "MR-04"], ["CR-01", "MR-03"], ["CR-01", "PR-04"],
  ["BA-03", "MR-03"]];

function battlefieldScope(choice, catalogMatch, ctx) {
  const { view, market, fields } = choice.task.args;
  if (choice.match.id !== "BA-03" || view !== "environment" || typeof market !== "string" ||
      !market.trim() || !Array.isArray(fields) || fields.length !== 1) return false;
  const names = [...ctx.prompt.matchAll(marketName)].map(m => m[1].trim());
  if (names.length ? names.some(name => name !== market) : !ctx.prompt.includes(market)) return false;
  // A code within the registered name is part of that name. Preserve offsets
  // so only the standalone field disappears from the second intent check.
  const outside = ctx.prompt.replace(marketName, name => " ".repeat(name.length));
  const codes = [...outside.matchAll(/\bM\d+(?:-\d+)?\b/giu)];
  if (codes.length !== 1 || codes[0][0].toUpperCase() !== fields[0]) return false;
  const [code] = codes;
  const prompt = ctx.prompt.slice(0, code.index) + " " + ctx.prompt.slice(code.index + code[0].length);
  return catalogMatch.adapter.match(Object.freeze({ ...ctx, prompt })) === 0;
}

// A competitor's observed price or copy change can resemble a request
// to change our own offer. Only suppress actions tied to an observation.
const action = /上新|改款|换代|调价|降价|涨价|提价|调整(?:卖点|文案|价格)|(?:卖点|文案|价格)调整|换卖点/u;
const actionList = "(?:" + action.source + ")(?:[、和与及或跟](?:" + action.source + "))*";
const actionSummary = new RegExp(actionList + "的?情况(?:如何)?(?=$|[，,。？！?!；;])", "gu");
const observed = new RegExp([
  "(?:有(?:没有)?|是否)过?" + actionList,
  actionList + "有(?:过吗|吗|没)(?=$|[，,。？！?!；;])",
  actionList + "(?:有何|有什么|有哪些)?(?:变化|变动|过|了)",
  "卖点(?:有(?:没有)?|是否)调整",
].join("|"), "gu");

// In a second clause the verb alone never tells us who should act. Keep
// explicit observations such as “有过调价吗” and “改款情况怎样”.
function separateAction(part) {
  if (/我方|我们|我品|我司|自家|建议|试价|试算|(?:如何|怎么)(?:改|调)/u.test(part)) return true;
  if (part.search(actionSummary) >= 0) return false;
  const rest = part.replace(observed, " ");
  return action.test(rest) && !/情况|变化|变动|趋势|变了|变没|有没有|是否有/u.test(rest);
}

// Mixed requests may be declined by every adapter. Do not let the fallback
// classifier turn two questions into a claim about a single brand.
function checkHistoryConflict(ctx) {
  if (!ctx.category || ctx.models.length) return;
  const text = ctx.prompt.replace(marketName, " ").replace(/\s+/gu, "");
  if (text.search(actionSummary) >= 0) {
    requireInput(!text.split(/[，,。？！?!；;]/u).some(separateAction),
      "请确认是追问竞争品牌已发生的动作，还是为我方拟定调整方案。");
  }
  const other = /(?:我们|我方|我品|我司|自家)[^，,。？?！!；;]{0,20}?(?:调价|跟价|定价|涨价|降价)|(?:怎么|如何)定价|跟价/gu;
  const rest = text.replace(other, " ");
  requireInput(rest === text || (rest.search(observed) < 0 && rest.search(actionSummary) < 0),
    "请分开查询竞争品牌已发生的动作和我方价格问题。");
}

function historyScope(matches, ctx, constraints) {
  const match = matches.find(m => m.id === "CR-02");
  if (!match || !ctx.category || ctx.models.length ||
      matches.some(m => m.priority !== 2 || !["CR-02", "CS-01", "PS-01"].includes(m.id))) return;
  const text = ctx.prompt.replace(marketName, " ").replace(/\s+/gu, "");
  // Hide “调价情况如何” only to break a tie. A single study still
  // handles its full question, including a second historical clause.
  const intent = matches.length > 1 ? text.replace(actionSummary, " ") : text;
  if (/怎么|如何|要不要|该不该|建议|打算|计划|试价|试算|假如|如果|应该|需要|将来|明天|下周|[%％]/u.test(intent)) return;
  const prompt = intent.replace(observed, " ");
  // Price wording can suppress the copy matcher and vice versa. Check
  // for another action even when its adapter was not among the leaders.
  if (prompt === text) return;
  requireInput(!action.test(prompt), "请确认是查竞争品牌已发生的动作，还是另做产品调价或卖点调整。");
  if (matches.length === 1) return;
  const rest = Object.freeze({ ...ctx, prompt });
  if (matches.some(m => m !== match && m.adapter.match(rest) !== 0)) return;
  const task = prepare(match, ctx, constraints);
  const { view, brand, weeks } = task.args;
  if (view === "competitor_strategy" && typeof brand === "string" && brand.trim() && text.includes(brand) &&
      Number.isInteger(weeks) && weeks >= 1 && weeks <= 13) return { match, task };
}

// "客群销量排名" is a demand axis, even though 客群 also looks like a
// two-character brand to MR-01. Only the tie-breaker sees the shorter text.
const rankMeasure = /销量|销额|销售额|成交量|成交额|量额/u.source;
const demandRank = new RegExp(
  "(?:不同|各)?(?:客群|(?:消费)?人群|消费群体|场景|关注点|用户任务|需求)(?:的|看|按|[，,])?" +
  "(?:" + rankMeasure + ")(?:[、和与及](?:" + rankMeasure + "))?的?排名", "u");
function demandRankScope(matches, ctx, constraints) {
  const match = matches.find(row => row.id === "CI-03");
  if (!match || !ctx.category || ctx.models.length ||
      matches.some(row => row.priority !== 2 || !["CI-03", "MR-01"].includes(row.id))) return;
  const text = ctx.prompt.replace(/[「“"][^」”"]+[」”"]/gu, "#").replace(/\s+/gu, "");
  const rest = text.replace(demandRank, " ");
  if (rest === text) return;
  // A second ranking can suppress the brand matcher entirely.
  requireInput(!/排名|排行|名次|位次|排第|份额|占比/u.test(rest),
    "请分开查询消费者需求排名和品牌或机型的市场表现。");
  if (matches.length !== 2) return;
  const other = rest.replace(/(?:20)?\d{2}W\d{2}|(?:最近|近|过去|前)?[一二两三四五六七八九十\d]+周/giu, " ")
    .replace(/截至|最新|对比|对照|相比|品类|分渠道|各渠道|专业电商|平台电商|只看/gu, "")
    .replace(/专家分析|帮我|给我|查一下|请问|请|看看|看|查询|列出|如何|怎样|的|按|[，,。！？?!：:\s]/gu, "");
  if (!Object.keys(labels).some(label => labels[label] === ctx.category && other === label)) return;
  return { match, task: prepare(match, ctx, constraints) };
}

// A market growth screen can itself mention size and brand share. Check
// whether a separate request survives before committing to the screen.
function opportunityScope(matches, ctx) {
  if (ctx.models.length ||
      matches.some(m => m.priority !== 2 || !["MR-01", "MR-02", "MR-04"].includes(m.id))) return;
  const match = matches.find(m => m.id === "MR-02");
  if (!match) return;
  const text = ctx.prompt.replace(marketName, " ").replace(/\s+/gu, "");
  const screen = text.replace(/增长的?(?:空间|潜力|候选)|潜在增长/gu, " ")
    .replace(/(?:容量|规模)大[、，,]?增长快[、，,]?而?品牌份额(?:仍|还)?低/gu, " ")
    .replace(/已?占优势但整体趋缓/gu, " ");
  // Thresholds can cause a second incidental match on 规模 or 增速.
  // Only hide explicit numeric filters from the adjacent matcher. The
  // opportunity adapter parses the unmodified amounts, units and bounds.
  const prompt = screen
    .replace(/(?:市场)?(?:规模|容量|销额|销售额)(?:门槛|下限|阈值)?(?:至少|不低于|达到|设为|为|>=|≥|=|:|：)\d+(?:\.\d+)?万?元/gu, " ")
    .replace(/市场(?:规模|容量|销额|销售额)\d+(?:\.\d+)?万?元及?以上/gu, " ")
    .replace(/(?:同款)?(?:市场)?(?:销额)?增速(?:高于|超过|不高于|不超过|≤|<=|>)-?\d+(?:\.\d+)?[%％]/gu, " ");
  // MR-04 suppresses its match on 机会 or 优势, even across sentences.
  // Once filters are removed, a remaining metric is a separate request
  // regardless of word order. Inspect bare 市场有多大 before masking so
  // 市场增长空间有多大 cannot turn into a fictitious size question.
  requireInput(!/规模|容量|销额|销售额|成交额|销量|成交量|份额|市占率|占比|增速/u.test(prompt) &&
    !/市场(?:到底|究竟)?(?:是|有)?多大/u.test(text),
    "请明确要先了解品牌增长空间还是市场容量、份额等指标。");
  if (matches.length === 1 || text === screen) return;
  const rest = Object.freeze({ ...ctx, prompt });
  if (matches.every(m => m === match || m.adapter.match(rest) === 0)) return { match };
}

// A brand decomposition can mention size and share together. Mask linked
// measures only for rechecking adjacent studies. BA-01 validates the original.
function driverScope(matches, ctx, constraints) {
  const match = matches.find(m => m.id === "BA-01");
  if (!match || !ctx.category || ctx.models.length ||
      matches.some(m => m.priority !== 2 || !["MR-01", "MR-04", "BA-01"].includes(m.id))) return;
  const text = ctx.prompt.replace(marketName, " ").replace(/\s+/gu, "");
  const prompt = text
    .replace(/销量[、,，](?:销售额|销额)[、,，]均价(?:和|与)份额(?:怎样|如何)变化/gu, " ")
    .replace(/(?:销量|销售额|销额|量额)?(?:增长|下降|下滑|减少|下跌|掉量|增量)(?:或下滑)?(?:的|主要|到底)?(?:来源|来自|原因|怎么来|靠)(?:是?(?:大盘|市场)还是份额)?/gu, " ")
    .replace(/(?:谁|哪些?款|哪些产品|哪些机型)(?:拉动|拖累|带动)了?(?:销量|销售额|销额|量额)/gu, " ");
  // A surviving quantity question has its own target. “品牌增量来自哪里”
  // was already reduced above, whereas “市场增量有多少” still needs a reply.
  const metric = /规模|容量|增速|市场有多大|(?:市场|大盘)的?增量|(?:份额|占比|销量|销售额|销额|成交额|成交量|增量)(?:是|有|为)?(?:多少|几|呢|如何(?!变化)|多大)/u;
  // “增长靠” and “产品结构” can suppress MR-04 for the entire prompt.
  // Look for another market objective even when BA-01 is the only match.
  const another = /(?:^|[?？。；;，,])(?:还有|另外|再看|再查|以及)?(?:(?:市场|大盘)的?)?(?:份额|占比|销量|销额|销售额|成交额|成交量|增长)(?:是否|有没有|[？?。；;]|$)/u;
  // 市场 and 大盘 can be the subject of their own question without a
  // metric (“大盘涨了多少”). A list such as “大盘、份额还是结构” is not one.
  const movement = /(?:市场|大盘)的?(?:份额|占比|销量|销额|销售额|成交额|成交量|增长|均价|成交价|价格)?(?:是否|有没有|变|涨|跌|降|下|上|增减|增加|减少|如何|怎样|怎么|了|呢|(?:是|有|为)?多少)/u;
  const total = /(?:市场|大盘)的?(?:份额|占比|销量|销额|销售额|成交额|成交量|增长|均价|成交价|价格)(?:[和与及、]|是|有|为|多少|[？?。；;]|$)/u;
  requireInput(!metric.test(prompt) && !another.test(prompt) && !movement.test(prompt) && !total.test(prompt),
    "请明确要先了解品牌增长来源还是市场规模与份额。");
  if (matches.length === 1 || prompt === text) return;
  const rest = Object.freeze({ ...ctx, prompt });
  if (matches.some(m => m !== match && m.adapter.match(rest) !== 0)) return;
  const task = prepare(match, ctx, constraints);
  const { brand, view, weeks } = task.args;
  if (view === "brand_performance" && typeof brand === "string" && brand.trim() &&
      text.includes(brand) && Number.isInteger(weeks) && weeks >= 1 && weeks <= 13) return { match, task };
}

// A separate opportunity screen can silence both matchers. Ask before
// falling back to the classifier, even when neither accepts both clauses.
function riskConflict(ctx, modules) {
  if (!ctx.category || ctx.models.length || !modules.has("BA-02")) return false;
  const text = ctx.prompt.replace(marketName, " ");
  const prompt = text.replace(/增长空间|可争取|目标份额/gu, " ");
  return prompt !== text && modules.get("BA-02").match(Object.freeze({ ...ctx, prompt })) === 2;
}

// Growth concentration and persistent share loss belong together in a
// brand risk review. Only hide their overlapping metrics from the other
// matchers. BA-02 must still parse the entire request, including the market.
function riskScope(matches, ctx, constraints) {
  const match = matches.find(m => m.id === "BA-02");
  if (!match || !ctx.category || ctx.models.length || ctx.dimension ||
      matches.some(m => m.priority !== 2 || !["BA-02", "BA-01", "MR-01", "MR-04"].includes(m.id))) return;
  const text = ctx.prompt.replace(marketName, " ").replace(/\s+/gu, "");
  const prompt = text
    .replace(/(?:爆款|单款|渠道|单品|品类)依赖(?:风险|度)?(?:有多大|严重吗|高吗|怎么样|如何)?/gu, " ")
    .replace(/(?:增长|增量|业绩|销售额|销额)(?:是否|是不是|会不会|有没有)?(?:太|过度|只|就|主要|全|都)?(?:依赖|依靠|靠|集中在)(?:了|于)?(?:少数品类、渠道或爆款|(?:少数几?|几|单一|单个|一两|一个|一|单)?(?:款爆款|款机型|款产品|款|爆款|产品|渠道|品类|机型))/gu, " ")
    .replace(/(?:持续|连续|一直|连着|反复)在?(?:掉|丢|失去|失|跌)(?:销额)?份额/gu, " ")
    .replace(/(?:销额)?份额在?(?:持续|连续|一直|连着|反复)在?(?:掉|跌|下降|下滑)/gu, " ")
    .replace(/新?增长点/gu, " ");
  // “风险” and “机会” can suppress all three adjacent matchers. Check
  // for a separate objective even when there is only one strong match.
  requireInput(!/规模|容量|大盘|有多大|份额|占比|市占率|销量|销额|销售额|成交[量额价]|均价|增速|增长|增量|地位|市场位置|排[名位]|拉动|拖累|贡献|来源|结构|经营表现|市场的?(?:变|涨|跌|降|表现|如何|怎样)/u.test(prompt),
    "请明确要先查品牌经营风险还是市场表现和增长来源。");
  if (matches.length > 1) {
    const rest = Object.freeze({ ...ctx, prompt });
    if (prompt === text || matches.some(m => m !== match && m.adapter.match(rest) !== 0)) return;
  }
  const task = prepare(match, ctx, constraints);
  const { brand, view, weeks } = task.args;
  requireInput(view === "brand_risk" && typeof brand === "string" && brand.trim() &&
    text.includes(brand) && Number.isInteger(weeks) && weeks >= 1 && weeks <= 13,
  "请明确要核对经营风险的品牌及一至十三周的业务窗口。");
  return { match, task };
}

function uniqueScopeTask(matches, ctx, constraints) {
  const risk = riskScope(matches, ctx, constraints);
  if (risk) return risk;
  const driver = driverScope(matches, ctx, constraints);
  if (driver) return driver;
  const ranking = demandRankScope(matches, ctx, constraints);
  if (ranking) return ranking;
  const screen = opportunityScope(matches, ctx);
  if (screen) return screen;
  const history = historyScope(matches, ctx, constraints);
  if (history) return history;
  // A role in the second clause can also trigger a competitor profile.
  // Only an unambiguous, completely consumed joint category request may win.
  const coverage = matches.every(m => m.priority === 2 && ["CI-03", "CR-01"].includes(m.id)) &&
    /哪些(?:只有|仅有|被)(?:竞争对手|竞品|对手)/u.test(ctx.prompt.replace(/\s+/gu, ""));
  if (!ctx.category || ctx.models.length || matches.length !== 2 ||
      (!coverage && !scopePairs.some(pair => matches.every(m => m.priority === 2 && pair.includes(m.id))))) return;
  // Neither study can turn an exclusion or unassigned subset into a brand.
  if (/不看|不要|排除|除外|剔除|不含|未归属|未归类|未分类|未分配|未识别/u.test(ctx.prompt)) return;
  const tasks = [];
  for (const match of matches) {
    try {
      tasks.push({ match, task: prepare(match, ctx, constraints) });
    } catch (error) {
      if (!(error instanceof Clarify)) throw error;
    }
  }
  if (tasks.length !== 1) return;
  const [choice] = tasks;
  if (coverage) return choice.match.id === "CI-03" && choice.task.args.view === "demand_coverage" ? choice : undefined;
  if (matches.some(m => m.id === "BA-03") &&
      !battlefieldScope(choice, matches.find(m => m.id === "MR-03"), ctx)) return;
  if (matches.some(m => m.id === "CR-01")) {
    // A rejected competitor filter must never widen the scope to our layout
    // or the category map. A name inside a market label is not a brand request.
    const { brand, view } = choice.task.args;
    if (choice.match.id !== "CR-01" || view !== "competitor_profile" ||
        choice.task.conditions.channels.length > 1 || typeof brand !== "string" ||
        !brand.trim() || !ctx.prompt.replace(marketName, " ").includes(brand)) return;
  }
  return choice;
}

// "哪些战场我们强" asks about relative strength; a field ID by itself is
// not a second request for the roster. Validate the unmodified question
// before masking these cues for the two neighboring matchers only.
function strengthScope(matches, ctx, constraints) {
  const match = matches.find(row => row.id === "CR-04");
  if (!match || ctx.models.length || matches.some(row => row.priority !== 2 ||
      !["CR-04", "MR-01", "MR-03"].includes(row.id))) return;
  const text = ctx.prompt.replace(marketName, " ");
  // “有哪些战场更有优势” is one request. A question mark or the
  // end of the sentence immediately after 战场 leaves a catalog goal.
  const remainder = text
    .replace(/(?:哪些|哪几[个块]?)(?:价值)?战场(?=[^，,。？?；;]{0,12}(?:强|弱|优|劣|吃亏))/gu, " ")
    // Postposed location: “优势和弱点，分别在哪些战场？” Keep an
    // independent “有哪些战场？” or a separate sentence intact.
    .replace(/(强弱|弱点|薄弱点?|优势|劣势|短板|强项|弱项|吃亏|占优|更强|更弱)[，,\s]*(?:分别|主要|都)?在\s*(?:哪些|哪几[个块]?)(?:价值)?战场/gu, "$1 ");
  const roster = /市场地图|成员|名单|清单|交集|归属|多少款|哪些(?:机型|型号|产品(?!组合))|(?:列出|分成|有几|多少个).{0,5}(?:市场|战场)/u;
  const listing = /(?:(?:哪些|哪几[个块]?)(?:价值)?战场|(?:战场|市场)有哪些)\s*(?:[？?，,；;。]|$)/u;
  requireInput(!roster.test(text) && !listing.test(remainder),
    "请明确要先查战场目录和成员，还是查看战场内的竞争强弱。");
  if (matches.length === 1 || !ctx.category) return;
  const task = prepare(match, ctx, constraints);
  const { view, market, field } = task.args;
  const names = [...ctx.prompt.matchAll(marketName)].map(m => m[1].trim())
    .concat(text.match(/(?:单门与两门|多门|三门|对开门)冰箱/gu) ?? []);
  const codes = text.match(/\bM\d+(?:-\d+)?\b/giu) ?? [];
  if (view !== "battlefield_strength" || names.length > 1 || market !== names[0] ||
      codes.length > 1 || field !== codes[0]?.toUpperCase() || (field && !market)) return;
  const prompt = remainder.replace(/\bM\d+(?:-\d+)?\b/giu, " ")
    .replace(/强弱|强势/gu, " ");
  const rest = Object.freeze({ ...ctx, prompt });
  if (prompt !== text && matches.every(row => row === match || row.adapter.match(rest) === 0))
    return { match, task };
}

export function planStudy(prompt, constraints, originalIntent, resume, modules = available, pricing) {
  const participants = pricing && consumePricingTicket(pricing, prompt);
  if (!modules.size && !participants) return;
  const { ctx, scope } = context(prompt, constraints);
  if (!participants && modules.has("BA-01") && reviewIntent(ctx)) {
    requireInput(!resume, "经营复盘不沿用选款，请重新提供品牌和品类。");
    return planReview(ctx, modules, row => prepare(row, ctx, constraints));
  }
  if (modules.has("CR-02")) checkHistoryConflict(ctx);
  requireInput(!riskConflict(ctx, modules), "请分开核查品牌经营风险与市场机会筛选。");
  const matches = candidates(ctx, modules);
  if (participants) requireInput(!resume && matches.length === 1 && matches[0].priority === 2 &&
    matches[0].id === participants.question, "请单独确认本次试算或选款，暂未执行。");
  if (!matches.length) return;
  if (!resume && matches[0].priority === 1 && originalIntent(prompt, ctx.models.length)) return;
  requireInput(scope.length <= 1, "一次只能研究一个品类，请明确需要分析的品类。");
  const order = jointOrder(matches, ctx);
  const scoped = !order && !resume
    ? strengthScope(matches, ctx, constraints) ?? uniqueScopeTask(matches, ctx, constraints) : undefined;
  const selected = order?.[0] ?? scoped?.match ?? (matches.length === 1 && matches[0]);
  requireInput(selected, "请明确要先了解哪一项研究，可选" +
    matches.map(x => catalog[x.id].title).join("、") + "。");
  const sequence = order?.map(row => row.id) ?? [selected.id];
  if (resume) requireInput(selected.id === resume.question && Array.isArray(resume.studySequence) &&
    sequence.length === resume.studySequence.length &&
    sequence.every((id, i) => id === resume.studySequence[i]), "选款前后的研究问题发生变化，请重新查询。");
  let primary;
  try {
    const input = participants ? { ...ctx, participants } : ctx;
    primary = scoped?.task ?? prepare(selected, input, constraints, resume);
  } catch (error) {
    // Only an unambiguous first request can offer a one-field correction.
    // The worker must re-plan each candidate before offering it to the user.
    if (!resume && error instanceof Clarify && error.question === selected.id) {
      const count = ctx.models.length;
      if (selected.id === "MR-05" && count === 1 && !ctx.category) {
        const joint = order && positionSupplement(order, ctx);
        if (!order || joint) error.missing = { models: ctx.models, values: Object.keys(labels), joint };
      }
      if (!order && !ctx.channels.length && ((["PR-02", "PR-04"].includes(selected.id) && ctx.category && count === 0) ||
          (selected.id === "PR-06" && count === 1) ||
          (selected.id === "PI-02" && count === 2)))
        error.missing = { models: ctx.models, values: ["专业电商", "平台电商"] };
    }
    throw error;
  }
  primary.study.sequence = sequence;
  if (order) primary.additional = order.slice(1).map(row => {
    const title = catalog[row.id].title;
    try {
      return { title, task: prepare(row, ctx, constraints) };
    } catch (error) {
      if (!(error instanceof Clarify)) throw error;
      return { title, missing: error.message };
    }
  });
  if (resume) checkSelection(primary, resume);
  return primary;
}

function prepare(selected, ctx, constraints, resume) {
  const { prompt } = ctx;
  const { id: question, adapter } = selected;
  // Only studies binding a literal market may treat a channel as part of
  // its label. Never edit the original prompt or another study's scope.
  if (selected.choiceChannels) {
    const channels = selected.choiceChannels;
    ctx = { ...ctx, channels, channel: channels.length === 1 ? channels[0] : undefined };
    constraints = { ...constraints, channels };
  }
  let quotedMarkets;
  if (ctx.channels.length && ((question === "CI-01" && adapter.brandJoint?.(ctx)) ||
      ["BA-01", "BA-02", "BA-03", "BA-04", "MR-04", "MR-03", "MR-01", "MR-02", "CR-01", "CR-02", "CR-03", "CR-04"].includes(question))) {
    const outside = prompt.replace(marketName, " ");
    const channels = Object.freeze(ctx.channels.filter(name => outside.includes(name)));
    if (channels.length !== ctx.channels.length)
      quotedMarkets = [...prompt.matchAll(marketName)].map(match => match[1].trim());
    ctx = { ...ctx, channels, channel: channels.length === 1 ? channels[0] : undefined };
    constraints = { ...constraints, channels };
  }
  const { skill, title, tool } = catalog[question];
  if (resume) requireInput(ctx.models.length === resume.models.length &&
    ctx.models.every((m, i) => m === resume.models[i]), "选款与原问不符，请重新提供完整型号。");
  const input = Object.freeze({ ...ctx, ...selected.input, question });
  let args;
  try {
    const picked = resume?.studyPicks?.[0];
    args = question === "MR-05" && picked?.field === "sku" && picked.model === ctx.models[0]
      ? adapter.args({ ...input, selectedLabel: picked.label }) : adapter.args(input);
    if (quotedMarkets) {
      requireInput(quotedMarkets.length && quotedMarkets.every(name =>
        name && !/^(?:平台|专业)电商$/u.test(name) && args?.market === name),
      "请核对完整的登记市场名称，渠道请在市场名之外单独指定。");
    }
    ensureScope(args, input);
    // checkParticipants has compared all parameters. Use the frozen copy,
    // so a later mutation of an adapter's nested terms cannot change the call.
    if (input.participants) args = input.participants.request;
  } catch (error) {
    // Distinguish a correctly routed request awaiting missing business inputs
    // from a conflict between studies or a rejected adapter contract.
    if (error instanceof Clarify) error.question = question;
    throw error;
  }
  // A selection can only narrow a model lookup. Keep the internal SKU
  // separate from the MCP arguments and from the adapter's input.
  const picks = resume?.studyPicks ?? [];
  if (resume) {
    requireInput(Array.isArray(picks) && picks.length > 0 && picks.length <= ctx.models.length &&
      new Set(picks.map(p => p?.field)).size === picks.length &&
      new Set(picks.map(p => p?.sku)).size === picks.length &&
      picks.every(p => ["sku", "own", "competitor", "sibling"].includes(p?.field) &&
        typeof p.sku === "string" && p.sku.trim() && typeof p.label === "string" &&
        ctx.models.includes(p.model) && args[p.field] === p.model),
      "选款的原始机型或角色已变化，请用完整型号重新查询。");
    args.version = resume.version;
  }
  Object.freeze(args);
  return { question, models: ctx.models, via: resume ? "selection" : "rule", prompt, tool, skill,
    id: resume?.id ?? randomUUID(), required: [title], conditions: constraints, args,
    study: { adapter, picks: structuredClone(picks), ctx: Object.freeze({ ...input, args }) } };
}

// A category reply must never turn a partially parsed compound question
// into a single study. Keep only distinct position and choice sentences,
// optionally with a separately recognized hold-revenue trial.
function positionSupplement(order, ctx) {
  const key = order.map(row => row.id).join(",");
  if (!["MR-05,CI-05", "MR-05,CI-05,PS-01", "MR-05,PS-01,CI-05"].includes(key) ||
      ctx.prompt.split(/[。？?！!；;]/u).filter(part => part.trim()).length !== order.length) return;
  const trial = order.find(row => row.id === "PS-01");
  if (!trial) return { key };
  if (!order.find(row => row.id === "CI-05").input?.originalPrompt) return;
  if (ctx.channels.length) return { key };
  // Check the trial itself before allowing the missing-channel notice.
  // No tentative channel or computed arguments leave this preflight.
  try {
    for (const channel of ["专业电商", "平台电商"])
      trial.adapter.args({ ...ctx, channel, channels: [channel] });
  } catch (failure) {
    if (failure instanceof Clarify) return;
    throw failure;
  }
  return { key, pendingTrial: true };
}
