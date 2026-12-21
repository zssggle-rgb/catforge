import { requireInput } from "../study-kit.mjs";
import position from "./MR-01.mjs";
import { marketName, portfolio } from "./market-scope.mjs";
import { present, verify } from "./MR-02-verify.mjs";

const adjacent = /本款|这款|这台|单款|型号|同档|目标份额|参考份额|可争取|试价|价格策略|定价|促销|经营风险|风险和机会|风险与机会|增长来源|增长靠|产品结构|组合|竞品|竞争对手|产品布局|新品|需求|人群|消费者|购买|卖点|迭代/u;
const intent = /增长(?:的)?(?:机会|空间|潜力|候选)|增量(?:机会|空间)|潜在增长|市场机会|(?:有|还有|能)增长的?空间|(?:哪些|哪个)市场.{0,8}(?:有机会|还有增长|能增长)/u;

function match({ prompt, models }) {
  const text = prompt.replace(marketName, "");
  if (adjacent.test(text) || portfolio.test(text)) return 0;
  // A missing percent sign can make a threshold look like a brand and capacity.
  if (models.some(name => !/^覆盖(?:率|门槛)?(?:至少|不低于)?\d+$/u.test(name))) return 0;
  return intent.test(text) || /(?:规模|容量).{0,6}增长快.{0,12}份额.{0,3}低/u.test(text) ? 2 : 0;
}

const coverage = /(?:把|将)?(?:可比(?:成员|机型|同款)?|同款)?覆盖(?:率)?(?:的)?(?:门槛|要求|阈值|下限)?(?:从(\d+(?:\.\d+)?)%(?:放宽|降低|提高|调低|调高|调|改|降|升|收紧|调整)(?:至|到|为)|放宽到|放宽至|降至|降到|提高到|设为|调到|改为|改成|至少|不低于|达到|为|按|>=|≥|=|:|：)?(\d+(?:\.\d+)?)%后?/gu;
const revenue = /(?:市场)?(?:销额|销售额|容量|规模)(?:门槛|下限|阈值)?(?:至少|不低于|达到|设为|为|>=|≥|=|:|：)(\d+(?:\.\d+)?)(万?)元/gu;
const minimum = /市场(?:销额|销售额|容量|规模)(\d+(?:\.\d+)?)(万?)元(?:及)?以上/gu;
const fast = /(?:(?:高|快)增(?:长)?(?:阈值|门槛)?(?:设为|为|:|：|=)|(?:同款)?(?:市场)?(?:销额)?增速(?:高于|超过|>))(\d+(?:\.\d+)?)%/gu;
const slow = /(?:(?:低|慢)增(?:长)?(?:阈值|门槛)?(?:设为|为|:|：|=)|(?:同款)?(?:市场)?(?:销额)?增速(?:不高于|不超过|≤|<=))(-?\d+(?:\.\d+)?)%/gu;

// Keep decimal strings at the MCP boundary. No rounding of cutoffs or conversion from shares to fractions.
function cutoff(value, shift = 0) {
  const [digits, fraction = ""] = value.replace(/^-/, "").split(".");
  requireInput(digits.length <= 18 && fraction.length <= 4, "门槛请保留至多四位小数。");
  const whole = BigInt(digits + fraction.padEnd(shift, "0").slice(0, shift));
  const rest = fraction.slice(shift).replace(/0+$/, "");
  return (value.startsWith("-") && (whole || rest) ? "-" : "") + whole + (rest ? "." + rest : "");
}

function thresholds(text) {
  const rules = {};
  function take(key, pattern, read) {
    text = text.replace(pattern, (...parts) => {
      requireInput(!Object.hasOwn(rules, key), "每个筛选条件只能给一个门槛。");
      rules[key] = read(...parts);
      return "";
    });
  }
  take("min_matched_pct", coverage, (full, from, value) => {
    const target = cutoff(value);
    requireInput((!from || cutoff(from) === "80") && Number(target) > 0 && Number(target) <= 100 &&
      (!/放宽|降低|调低|降到|降至/u.test(full) || Number(target) < 80) &&
      (!/提高|调高|升至|升到|收紧/u.test(full) || Number(target) > 80),
      "请输入大于 0% 且不超过 100% 的可比覆盖门槛。敏感性比较以 80% 为起点。");
    return target;
  });
  take("min_market_revenue", revenue, (_, value, unit) => cutoff(value, unit ? 4 : 0));
  take("min_market_revenue", minimum, (_, value, unit) => cutoff(value, unit ? 4 : 0));
  take("fast_growth_pct", fast, (_, value) => cutoff(value));
  take("slow_growth_pct", slow, (_, value) => cutoff(value));
  requireInput(Number(rules.min_market_revenue ?? 1) > 0 && Number(rules.slow_growth_pct ?? 0) >= -100 &&
    Number(rules.slow_growth_pct ?? 0) <= Number(rules.fast_growth_pct ?? 0),
    "规模门槛须为正数，低增长门槛不能低于 -100% 或高于快增门槛。");
  return { text, rules };
}

function args(ctx) {
  requireInput(!ctx.models.length, "请指定主品牌和品类。可比覆盖门槛请带百分号。");
  const names = [...ctx.prompt.matchAll(marketName)].map(m => m[1].trim());
  const plain = ctx.prompt.replace(marketName, "").replace(/\s/gu, "").replaceAll("％", "%");
  const { text, rules } = thresholds(plain);
  const period = text.replace(/(?:对比|相比|较|比)(?:上期|前一期|上一期)/gu, "");
  requireInput(!/上期|前一期|上一期|同比|环比/u.test(period),
    "请先给本期，再和上期对比。指定周窗请写完整业务周。");
  requireInput(names.length <= 1 && names.every(Boolean) &&
    !/地位|市场位置|排名|排位|名次|第几|比重/u.test(text) &&
    !/[%元]|战场|价带|价档|销量|量份额|同门|单品|本台|旗下|已准入|不能进入|不可达|剔除|排除|只算|仅限|不含|不看|不要|不考虑|未归属|冲突/u.test(text),
    "请给一个登记主品牌，可选单个市场和渠道。增长空间按销额看，不能限定战场、店铺、价档或自行指定准入。");
  // Reuse the same exact brand, channel, market and equal-week validation as MR-01.
  // Only translate opportunity phrases. Leave every unsupported restriction for clarification.
  const prompt = text.replace(/(?:集中|分布)(?=在哪(?:些|个|几|里))/gu, "")
    .replace(/增长的?(?:空间|机会|潜力|候选)|增量(?:空间|机会)|潜在增长|市场机会|有机会|能增长|还有增长(?!的?(?:空间|机会|潜力|候选))/gu, "市场地位")
    .replace(/还有|还在|在哪儿|从哪|在哪些地方|哪些地方|哪几个|哪几块|哪里/gu, t =>
      t === "还有" ? "有" : t === "还在" ? "在" : "哪些")
    .replace(/(?:容量|规模)大[、，,]?增长快[、，,]?而?品牌份额(?:仍|还)?低|已?占优势但整体趋缓|优势低增长|优先核查|优先看|候选名单|入选|退出|新增|放宽后|有多大|有多少/gu, "");
  const scope = position.args({ ...ctx, prompt });
  // Preserve the literal main brand. Do not turn a subset such as “重点美的”
  // or an inventory qualifier into a different directory lookup.
  requireInput(!/重点|沪上|[大中小](?:型|号)|主推|主力|主流|正式|TOP\d+|[a-z]款|[一二三四五]线|买的|库存|副牌/iu.test(scope.brand),
    "请提供一个登记主品牌，不能按地区、尺寸、库存或指定部分机型筛选。");
  requireInput(!scope.brand_field && !scope.brand_band && !scope.brand_breakdown && !(names.length && scope.market),
    "请指定一个基础市场的全名。");
  return { category_code: scope.category_code, view: "opportunity", brand: scope.brand, opportunity_review: true,
    weeks: scope.weeks, ...(scope.week && { week: scope.week }), ...(scope.compare_week && { compare_week: scope.compare_week }),
    ...(scope.channel && { channel: scope.channel }), ...((names.length || scope.market) && { market: names[0] ?? scope.market }),
    ...(Object.keys(rules).length && { rules }) };
}

export default { match, args, present, verify };
