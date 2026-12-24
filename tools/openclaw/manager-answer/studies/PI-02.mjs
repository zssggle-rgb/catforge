import { checkChannelScope, modelText, requireInput, requireKnownScope, scopeText } from "../study-kit.mjs";
import { verify } from "./PI-02-verify.mjs";

const upgrade = /迭代|改款|下一代|下代|下款|下版|下次升级|换代|样机改|升级方案|产品升级/;
const adjacent = /新品定义|新品规划|新产品|新品怎么|新做一款|产品线|布局|留哪款|撤哪款|下架|购买|买哪|选哪|怎么选|谁更好|调价|定价|价格策略|投放|文案|传播|卖点.*(?:调|改写|重排|主推)|怎么讲|销量|销额/;
const edit = /(?:该|要|应|先|优先|值得|需要|能否|可以|如何|怎么|咋).{0,4}(?:补强|补上|改进|补齐|补啥|补什么|补哪|精简|删减|砍掉|升级)|(?:功能|配置|优势|能力).{0,7}(?:删|减|砍|精简|改进|保留|要补)|短板.{0,5}(?:优先|最该|先|需要)补/;

function match({ prompt, models }) {
  if (adjacent.test(prompt) || /定义什么|定义哪|开发哪|做什么新|新品机会/.test(prompt) ||
      (!models.length && !/现款|现有产品|这款/.test(prompt))) return 0;
  return upgrade.test(prompt) || models.length >= 2 && edit.test(prompt) ? 2 : 0;
}

const normalize = text => modelText(text).replace(/\s/g, "");

// Before a choice the alias includes the brand. After a choice the same
// brand can sit between a role marker and the full model code.
const ownPrefix = /(?:我品|本品|我方|现款|要改|改进|改造|升级)(?:是|为|的)?:?(?:\p{Script=Han}{2,8}|[A-Z]{2,14})?$/u;
const peerPrefix = /(?:竞品|对手|对标|参考|对照|参照)(?:款|机型)?(?:是|为|的)?:?(?:\p{Script=Han}{2,8}|[A-Z]{2,14})?$/u;
const ownSuffix = /^(?:这款|这台|冰箱)?也?(?:作为|用作|当作|作|做|当|是|为)(?:我品|本品|我方|现款)/;
const peerSuffix = /^(?:这款|这台|冰箱)?也?(?:作为|用作|当作|作|做|当|是|为)(?:竞品|对手|对标|参考|对照|参照|标杆)(?:款|机型)?/;

export function roles(prompt, models) {
  const [a, b] = models;
  const text = normalize(prompt), first = text.indexOf(normalize(a)), afterA = first + normalize(a).length;
  const second = text.indexOf(normalize(b), afterA);
  requireInput(first >= 0 && second >= afterA && a !== b, "请确认要迭代的现款和对标款。");
  const before = text.slice(0, first), between = text.slice(afterA, second);
  const end = text.slice(second + normalize(b).length);
  // A suffix belongs to A even without punctuation ("A 做对标款 B 是我品").
  const beforeB = between.replace(ownSuffix, "").replace(peerSuffix, "");
  const comparedToA = /(?:与|跟|和|对比|相比|比起|比较)(?:\p{Script=Han}{2,8}|[A-Z]{2,14})?$/u.test(before) &&
    /^(?:相比|对比|来比|比|,)/.test(between);
  const targetA = ownPrefix.test(before) || ownSuffix.test(between) || peerPrefix.test(beforeB) || peerSuffix.test(end);
  const targetB = peerPrefix.test(before) || peerSuffix.test(between) || ownPrefix.test(beforeB) || ownSuffix.test(end) || comparedToA;
  const ambiguous = /(?:非|(?<!分)别|不|都|均)(?:是|要|再|作为|当作|当|做|作)?(?:我品|本品|我方|现款|竞品|对手|对标|参考|对照|参照)/;
  requireInput(!(targetA && targetB) && !ambiguous.test(text), "请分别说明哪款是要改的我品，哪款是对标竞品。");
  return targetB ? { own: b, competitor: a } : { own: a, competitor: b };
}

// Once actual size and drawer requirements are parsed, every other word
// must belong to the comparison or iteration question, not another filter.
const iterationWords = new RegExp([
  /(?:只看)?(?:专业|平台)电商|成交渠道|渠道|冰箱|型号|SKU|帮我|想知道|请问|请|分析|一下|这款|这台|该款|现款|本品|我品|我方|现有产品|产品|标杆|对标|对照|参考|参照|竞品|对手|机型|款/,
  /用作|当作|作为|相比|对比|比较|比起|来比|拿|用|以|当|做|作|与|比|和|跟|及|把|将|为|也|在|是|的|要|都|均|VS/,
  upgrade,
  /下次|升级|方案|改造|改进|改|优先|先|最|应该|应|该|必须|需要|值得|可以|能否|如何|怎么|哪些|什么|哪项|哪里|哪个|哪|咋|补强|补齐|补上|补足|补|精简|删除|删减|删|减|砍掉|砍|保留|优势|短板|功能|配置|能力|问题|解决|差距|啥|吗|呢/,
  /开门|抽屉|完整|整个|整只|全部|取出|抽出|拉出|拿出|时|能|要求|同时|[,.!?、。:;()]/,
].map(word => word.source).join("|"), "gu");

function conditions(ctx) {
  const text = scopeText(ctx.prompt, ctx.models);
  checkChannelScope(text);
  requireInput(!ctx.dates?.length && !/最近|本周|上周|本月|上月|去年|季度|今年|[0-9]+W|价带|价格带|预算|[0-9]+元|线下|门店|全渠道|全网|仅看品牌|只比品牌|排除|剔除|除外|不看|不含|换成|换对手/.test(text),
    "请只指定本版一个成交渠道和一款对标产品，不能另限时期、价格或改变参考组。");
  requireInput(!/橱柜|柜位|柜体|预留|开口|开孔|开槽|净宽|净深|安装空间|门板|门体|入户|把手|箱体|面板/.test(text),
    "柜位或门板尺寸不能充当机身上限，请先核安装预留再给出机身宽度或深度上限。");
  const result = [];
  let rest = text;
  if (ctx.dimension) {
    const { object, axis, value, unit, limit } = ctx.dimension;
    const units = { MM: "mm", CM: "cm", 毫米: "mm", 厘米: "cm" };
    const axes = { 宽: "body_width", 深: "body_depth", 厚: "body_depth" };
    const expression = /(?:机身|整机)的?[宽深厚]度?(?:不超过|最多|不能超过|上限为?|最大为?|限制在|不得超过|≤)?\d+(?:\.\d+)?(?:毫米|厘米|MM|CM)(?:以内|以下)?/;
    requireInput(["机身", "整机"].includes(object) && Object.hasOwn(axes, axis) && Object.hasOwn(units, normalize(unit)) &&
      /^(?:不超过|最多|不能超过|上限为?|最大为?|限制在|不得超过|≤|以内|以下)$/.test(limit) &&
      /^\d{1,13}(?:\.\d{1,3})?$/.test(value) && Number(value) > 0 && expression.test(text) &&
      !/(?:毫米|厘米|MM|CM)(?:[\da-zA-Z/%^]|左右|上下|[±+-]|至)|平方|立方|不要求|不要|不必|取消|忽略/.test(text),
    "请明确一个正数的机身尺寸上限和毫米或厘米单位，等于上限算满足。");
    result.push({ metric: axes[axis], maximum: value.replace(/^0+(?=\d)/, ""), unit: units[normalize(unit)] });
    rest = rest.replace(expression, "");
  }
  requireInput(!/机身[高深厚宽]|整机[高深厚宽]|[宽深厚高]度|至少|不低于|以上|小于|大于|低于|[≥<>~≤]|毫米|厘米|CM|MM|尺寸|或|二选一|任一/.test(rest),
    "请一次只给一个机身宽度或深度上限，其他尺寸或备选限制请分开核实。");
  if (/开门|抽屉|度角|\d(?:度|°)/.test(rest)) {
    requireInput(/90(?:度|°)/.test(rest) && /抽屉/.test(rest) && /(?:完整|整个|整只|全部)/.test(rest) &&
      /取出|抽出|拉出|拿出/.test(rest) && !/不要求|不需要|不要|取消|忽略|无需/.test(rest),
    "请确认是否要求开门 90° 时完整取出抽屉。仅能开门不能视为取物通过。");
    result.push({ metric: "drawer_removal_90" });
    rest = rest.replace(/(?<!\d)90(?:度|°)/, "");
  }
  requireInput(!/\d|优先解决|仅限|限于|只看(?!专业电商|平台电商)|只改|只考虑|面向|针对|聚焦|噪声|噪音|静音|串味|保鲜|耗电|能耗|制冰|冷冻|能效|散热|温度/.test(rest),
    "当前可按共同任务和明确的机身或取物限制核对。其他指定指标或人群须先核同条件资料。");
  requireKnownScope(rest, iterationWords);
  return result;
}

function args(ctx) {
  const { models, prompt, category, channel, channels } = ctx;
  requireInput(!category || category === "REFRIGERATOR", "本次迭代研究仅支持冰箱。");
  requireInput(models.length === 2, "请提供要改的现款和一款对标竞品的完整型号。开门角度可写成 90°。");
  requireInput(channel && channels?.length === 1 && channels[0] === channel,
    "请确认要迭代的现款和对标款完整型号，选择专业电商或平台电商。若要解决装不下，请区分机身上限与柜位净宽。");
  const pair = roles(prompt, models);
  const checks = conditions(ctx);
  return { ...pair, lookup: "model", view: "iteration_plan", channel,
    ...(checks.length && { conditions: checks }) };
}

function present(data) {
  const p = data.iteration_plan, pair = p.comparison, rows = data.report.findings;
  const conditions = rows.slice(1, 1 + p.obstacles.length);
  const actions = rows.slice(1 + conditions.length, -1);
  const ordered = p.order.filter(t => t.action !== "verify");
  const used = new Set();
  const main = actions.filter((_, i) => {
    const key = ordered[i].action;
    if (used.has(key)) return false;
    used.add(key);
    return true;
  });
  const failed = p.actions.improve[ordered.find(t => t.action === "improve")?.index]?.condition_index;
  if (failed > 0) conditions.unshift(conditions.splice(failed, 1)[0]);
  return { subjects: [pair.own.definition.product.model, pair.competitor.definition.product.model],
    primary: [...conditions, rows[0], ...main, rows.at(-1)],
    optional: actions.filter(x => !main.includes(x)).slice(0, 5) };
}

export default { match, args, present, verify };
