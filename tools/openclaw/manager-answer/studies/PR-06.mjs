import { requireInput } from "../study-kit.mjs";
import { verify } from "./PR-06-verify.mjs";

const peers = /同(?:一)?(?:个)?(?:档|价|价格带|价带|身价|级)|相同价位|价位相近|同等价位|同预算/;
const strength = /有多强|强项|强弱|优势|劣势|优劣|长处|短板|弱项|硬伤|强在|弱在|差在哪|突出|拿得出手|能打|领先|落后|相当|占优|吃亏|有竞争力|使用限制|安装限制|使用门槛/;
const screening = /机身|整机|宽度|深度|柜位|柜体|橱柜|预留|开口|安装|嵌入|抽屉|开门|满足|超限|限制|能装|装得下|装不下|条件/;
const axes = { 宽: "body_width", 深: "body_depth", 厚: "body_depth" };
const units = { 厘米: "cm", 毫米: "mm", mm: "mm", cm: "cm" };
const config = new Map([
  [/制冷方式/, "refrigeration"], [/嵌入类型|嵌入方式/, "refrigerator_type"], [/温控/, "tem_control"],
  [/制冰/, "ice_maker"], [/能效/, "energy_level"], [/耗电/, "power_consumption"],
  [/冷藏容量/, "refrigerating_capacity"],
]);
const fullGroup = "同档只支持本渠道已发布的完整参考组。可指定核对指标，不能限定品牌、配置子集或另设价带。";
const restriction = /(?<!整)只(?!有优势)|仅|限定|限于|限为|就看|就跟|就和|单看|单独看|光看|专看|锁定|筛选|挑出|过滤|范围是|范围为|以.+为准/u;
const metricNames = /制冷方式|嵌入(?:类型|方式)|温控(?:方式)?|制冰(?:方式)?|能效(?:等级)?|耗电量?|冷藏容量/gu;
const dimensionWords = /(?:机身|整机)的?[宽深厚]度?(?:不超过|最多|不能超过|上限为?|最大为?|限制在|不得超过|≤)?\d+(?:\.\d+)?(?:厘米|毫米|cm|mm)(?:以内|以下)?/gu;
const drawerWords = /开门(?:角度)?|90(?:度|°)|抽屉|完整|整个|整只|取出|拿出|抽出|拉出/gu;
const requestWords = new RegExp([
  /(?<!整)只|仅限?|限定|限于|限为|就看|单看|单独看|光看|专看|关心|关注|考虑|核对|看看|看|查|想|要|比较|对比|分析|帮我|一下|这项|这款|这点|指标|条件|是否|能否|满足/,
  /专业电商|平台电商|冰箱|同价位|同价带|同档次?|相比|对照|表现|怎么样|如何|什么|哪里|哪项|最|有多|强|弱|有没有|有|算|能|比|在|时|还|的|吗|呢|啊|下|和|及|与|以及|[,.!?、。:;]/,
  strength,
].map(r => r.source).join("|"), "gu");

function confirmGroup(text, conditions) {
  requireInput(!/排除|剔除|不算|除了|除外|以外|不看|去掉|不要|不考虑|不含|全渠道|线上|线下|限价|预算|同品牌|同牌子|同系列|指定品牌|竞品范围|[一二两三四五六七八九十百千万零〇\d]+(?:元|块钱|至低于|及以上|级能效|[-~至]\d+)|低于\d+|价位\d+|价格带\d+|价带\d+/.test(text), fullGroup);
  // A qualifier must be consumed as an actual metric or channel. Unknown
  // names cannot safely be translated into an unrestricted comparison.
  const start = text.search(restriction);
  const qualifier = start < 0 ? text : text.slice(start);
  let rest = qualifier;
  if (conditions.some(c => c.maximum)) rest = rest.replace(dimensionWords, "");
  if (conditions.some(c => c.metric === "drawer_removal_90")) rest = rest.replace(drawerWords, "");
  rest = rest.replace(metricNames, "");
  if (start >= 0) requireInput((rest !== qualifier || /专业电商|平台电商/.test(rest)) &&
    !rest.replace(requestWords, ""), fullGroup);
  requireInput(!/(?:跟|与|和|拿|对标)(?!同档|同价|同一|相同)[^,。!?、]{1,12}(?:比|对照|对标)|(?:比较对象是|限定为)[^,。!?、]+$/.test(text), fullGroup);
}

function match({ prompt, models }) {
  if (models.length > 1 && !/90\s*度/u.test(prompt)) return 0;
  if (!models.length && !/这款|这台|单款|单品/.test(prompt)) return 0;
  if (/品牌整体|全线|各系列|竞争压力|直接竞品|哪些竞品|和谁竞争|竞品榜|价序|试价|改款|迭代|先讲|传播|怎么讲|脚本|文案|宣传|消费者|买家|为什么买|市场位置|参考份额|销量|销额|空间有多大|排名|可争取|购买理由/.test(prompt)) return 0;
  if (peers.test(prompt) && (strength.test(prompt) || screening.test(prompt) ||
      /差距|对标|表现|相比|对照|能否|比起来|配置|比一比|怎么样|咋样|如何|强|弱/.test(prompt))) return 2;
  if (/产品短板|安装限制|使用限制|优势.{0,4}短板|短板.{0,4}优势/.test(prompt)) return 2;
  return strength.test(prompt) ? 1 : 0;
}

function args({ prompt, models, category, channel, channels = [], dates = [], dimension }) {
  requireInput(models.length === 1, "请提供一款产品的品牌和完整型号。开门角度可写作 90°。");
  requireInput(!category || category === "REFRIGERATOR", "当前同档能力对照只支持冰箱。");
  requireInput(channel && channels.length <= 1 && (!channels.length || channel === channels[0]),
    "请先指定一个成交渠道，并说明要比的能力。核对安装时请区分柜位净宽和机身上限。");
  const normalize = s => s.normalize("NFKC").replace(/\s+/gu, "").toLowerCase();
  const text = normalize(prompt).replaceAll(normalize(models[0]), "");
  requireInput(!dates.length && !/半年|季度|今年|本周|上年|上季|近\d+|20\d{2}(?!\d|毫米|厘米|mm|cm)|[一二三四五六七八九十]月/.test(text),
    "同档只能使用当前版本的分档业务周，请确认不另限定日期。");
  const conditions = [];
  if (dimension) {
    const { object, axis, limit, value, unit } = dimension;
    requireInput(["机身", "整机"].includes(object) && !/柜位|柜体|橱柜|预留|开孔|开口|安装空间|面板|门体|箱体|带把手/.test(text),
      "柜位净尺寸不能直接当作机身上限。请核实安装预留后给出允许的机身宽度或深度上限。");
    requireInput(Object.hasOwn(axes, axis) && /^(?:不超过|最多|不能超过|上限为?|最大为?|限制在|不得超过|≤|以内|以下)$/.test(limit) &&
      Object.hasOwn(units, unit.toLowerCase()) && /^\d{1,13}(?:\.\d{1,3})?$/.test(value) && Number(value) > 0,
    "请明确机身宽度或深度的正上限和单位（毫米或厘米），等于上限算满足。");
    requireInput((text.match(/[宽深厚]/gu) ?? []).length === 1 &&
      !/平方|立方|(?:mm|cm|毫米|厘米)(?:[\da-z/%^]|左右|上下|[±+-]|至\d)|[~至]\d|或|任一|二选一/.test(text),
    "请一次指定一项明确的机身尺寸上限。其他方向、备选条件或范围需单独核对。");
    conditions.push({ metric: axes[axis], maximum: value.replace(/^0+(?=\d)/, ""), unit: units[unit.toLowerCase()] });
  } else {
    requireInput(!/柜位|柜体|橱柜|预留|开孔|开口|安装空间|净宽|机身[宽深厚]|整机[宽深厚]|宽度|深度|厚度|\d(?:[厘毫]米|mm|cm)/i.test(text),
      "请给出允许的机身宽度或深度上限与单位，柜位尺寸和机身上限需要分开核对。");
  }
  requireInput(!/高度|机身高|整机高|至少|不低于|不少于|小于|大于|低于|以上|[<>≥]|负数|下限|净深|入户|进门|搬运/.test(text),
    "仅支持含边界的机身宽度或深度上限。");
  if (/抽屉|开门|\d(?:度|°)/.test(text)) {
    requireInput(/90(?:度|°)/.test(text) && /抽屉/.test(text) && /取|拿|抽出|拉出/.test(text) &&
      !/(?:\d+(?:\.\d+)?)(?:度|°)/.test(text.replace(/(?<!\d)90(?:度|°)/, "")),
    "请确认要核实开门 90° 时是否能完整取出抽屉，其他角度和开门效果需另行实测。");
    conditions.push({ metric: "drawer_removal_90" });
  }
  requireInput(!/噪音|噪声|静音|保鲜|散热|除菌|杀菌|净味|冷冻力|温差|串味|风量|实测|体验/.test(text),
    "当前只能逐项核对机身上限和开门取抽屉的条件，指定效果还需同条件实测。");
  confirmGroup(text, conditions);
  return { sku: models[0], lookup: "model", profile_type: "product_benchmark", channel,
    ...(category && { category_code: category }), ...(conditions.length && { conditions }) };
}

function present(data, ctx) {
  const b = data.benchmark;
  const rows = data.report.findings;
  const checks = b.checks ?? b.capabilities.map(c => c.target);
  const conditions = checks.map((c, i) => ({ row: rows[i + 1], failed: c.status === "fail" }));
  conditions.sort((a, b) => Number(b.failed) - Number(a.failed));
  const primary = [rows[0], ...conditions.map(x => x.row)];
  if (conditions[0]?.failed) primary.unshift(primary.splice(1, 1)[0]);
  const optional = [];
  for (const [i, c] of (b.configurations ?? []).entries()) {
    const row = rows[i + 1 + checks.length];
    if ([...config].some(([term, code]) => code === c.field && term.test(ctx.prompt))) primary.push(row);
    else if (c.status === "descriptive" && c.target.length) optional.push(row);
  }
  return { subjects: [b.market.model], primary, optional: optional.slice(0, 3),
    actions: [data.report.focus, "建议核对厂家原文与安装图，再按同一条件实测。"] };
}

export default { match, args, verify, present };
