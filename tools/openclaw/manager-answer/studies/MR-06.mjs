import { hasUnresolvedVariant, modelText, requireInput } from "../study-kit.mjs";
import { monday, weekMs } from "./MR-05-verify.mjs";
import { bind } from "./MR-06-verify.mjs";

const scenario = /可争取空间|参考份额|目标份额|同档(?:参考|中位数)|份额目标|目标销量份额/u;
const upside = /增量|新增|多卖|还差|空间|差距|补多少|多出/u;
const goal = /达到|做到|拿到|目标|假如|假设|如果|提升到|升至/u;
const position = /市场位置|排第几|排名(?:如何|变|上升|下降)|处在哪个市场/u;
const endWeek = /(?:20)?\d{2}W\d{2}/gu;
const length = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/gu;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];
const field = /M\d+(?:-\d+)?/gu;

function match({ prompt, models }) {
  if ((!models.length && !/本款|这款|单款|机型|型号/u.test(prompt)) || /品牌份额|品牌空间|品牌增长|组合增量|市场容量预测|竞品冲击|跟价|抢量/u.test(prompt)) return 0;
  return scenario.test(prompt) || (/同档|份额|占比/u.test(prompt) && upside.test(prompt) &&
    (goal.test(prompt) || /同档/u.test(prompt))) ? 2 : 0;
}

function windows(text, joint) {
  const periods = [...text.matchAll(length)];
  const count = value => /^\d+$/u.test(value) ? Number(value) : numbers.indexOf(value.replace("两", "二"));
  const labels = text.match(endWeek) ?? [];
  const weeks = periods.length ? count(periods[0][2]) : joint && labels.length !== 2 ? 4 : 1;
  requireInput(weeks >= 1 && weeks <= 13 && periods[0]?.[1] !== "前" &&
    (periods.length < 2 || (joint && periods.length === 2 && count(periods[1][2]) === weeks &&
      (periods[1][1] === "前" || labels.length === 2))) && labels.every(w => Number.isFinite(monday(w))) &&
    (labels.length <= 1 || (joint && labels.length === 2 && /对比|相比|对|比|VS/u.test(text.split(endWeek)[1]) &&
      monday(labels[0]) - monday(labels[1]) >= weeks * weekMs)),
    "请按业务周指定一个完整窗口，说明末周和一至十三周的周数。");
  return { weeks, ...(labels[0] && { week: labels[0] }), ...(labels[1] && { compare_week: labels[1] }) };
}

function target(text) {
  const values = [...text.matchAll(/(\d+(?:\.\d{1,4})?)%/gu)];
  const bad = /百分点|百分之|成份额|翻倍|比现在|份额(?:再)?(?:提高|增加|提升|上涨|增长)(?!到|至)|(?:销售额|销额|金额|成交额|额)的?(?:同档)?(?:参考|目标)?(?:份额|占比)|中位数.*%|%.*中位数/u;
  const message = "请给出一个零到百分之百的绝对销量份额目标，或明确用同档参考款销量份额中位数。";
  requireInput(!bad.test(text) && values.length <= 1, message);
  if (!values.length) {
    requireInput(!/目标|%/u.test(text) && /同档|参考份额|中位数|可争取空间/u.test(text), message);
    return;
  }
  const [{ index, 1: value }] = values;
  const before = text.slice(0, index), after = text.slice(index + value.length + 1);
  requireInput(!/[\d.+\-−]$/u.test(before) && Number(value) <= 100 &&
    (/(?:参考|目标|销量|同档)?(?:份额|占比)(?:目标)?(?:为|是|按|设为|定为|做到|拿到|达到|提升到|提高到|升至|到|:)?$/u.test(before) ||
     (/^的?(?:同档)?(?:参考|目标|销量)?(?:份额|占比)/u.test(after) && /达到|做到|拿到|目标|按|如果|假设/u.test(before))),
    message);
  return value.replace(/^0+(?=\d)/u, "");
}

// A separate hold-revenue price trial carries its own percentage. Never use
// that number as the target share. Unrecognized conditions remain for validation.
const trial = /^(?<scope>(?:(?:若|如果|假如|要是)|在?(?:专业|平台)电商|(?:最近|近|过去)?(?:四|4)周|,)*)(?:试算|试)?(?:降价?|涨价?|下调|上调)\d+(?:\.\d+)?%,?(?:需要|要|需)?多卖多少台?(?:才|才能|能)?保(?:住|持|持住)?(?:销额|销售额)$/u;
const purchase = /^(?:顾客|消费者|用户)?(?:可能)?(?:为什么|因为什么|为何|为啥)(?:会)?(?:买|购买|放弃|下单|选择|选中|选它|把它列入备选)(?:它|这款)?$/u;
function scopeClause(part) {
  const start = part.includes("本款") ? part.indexOf("本款") + 2 : 0;
  const rest = part.slice(start);
  const price = trial.exec(rest);
  if (price) return part.slice(0, start) + price.groups.scope;
  return purchase.test(rest) ? part.slice(0, start) : part;
}

const vocabulary = new RegExp([
  /请帮我|请问|请|帮我|给我|看看|看一下|看下|想知道|查一下|查询|试算|估算|测算|算一下|算算|一下|看|算|假设|假如|如果|要是|若|那么|大概|大约|大致|预计|还有|同时|另外|以及|分别/,
  /冰箱|空调|洗衣机|电视|彩电|冰柜|电热水器|油烟机|REFRIGERATOR|(?:只看)?(?:专业|平台)电商|分渠道|各渠道|按渠道|最新|完整周|本期|当前|目前|截至|截止到|末周|对比|相比|比|对|VS/,
  /型号为|型号|机型|单款|本款|这款|产品|同价档|同档|同一档|同一价带|参考份额下|参考|目标|中位数|销量|销售额|销额|金额|量额|成交量|成交额|份额|占比|达到|做到|拿到|取得|提升到|提高到|升至|设为|定为|按|为/,
  /所属市场|所在市场|基础市场|直接战场|价值战场|战场|并集|去重|合并|市场位置|排第几|排名|市场|变化|变动|变|上升|下降|如何|怎样|怎么样/,
  /可以|可争取|能争取|争取|对应|带来|增加|增量|新增|增长|还要|多卖|多出|补|还差|差距|空间|多少|多大|台|元|钱|什么|还有|还|能|可|有|在|上|的|里|中|和|与|及|到|是|它|了|呢|吗|[\s,.，。！？?!、:：；;（）()]/,
].map(re => re.source).join("|"), "gu");

function args({ prompt, models, category, channel, channels = [], dimension }) {
  requireInput(category && models.length === 1 && !hasUnresolvedVariant(prompt),
    "请确认一款产品的品类和完整型号。按" + (channel ?? "各渠道") + "原周窗分别核对同档参考，基准不足时只看市场现状。");
  const sku = models[0];
  const raw = modelText(prompt).replaceAll(modelText(sku), "本款").replace(/\s/gu, "");
  const parts = raw.split(/[。?!;]|同时|以及|另外/u).map(scopeClause);
  const text = parts.join("。");
  requireInput(channels.length <= 1 && !dimension && !/跨渠道|全渠道|渠道合计|合计渠道|线下|线上|不含|不要|不看|排除|除外|去掉|仅限|对手|利润|保证|保底|预测|同价位内|降价|调价|涨价|同比|上周|本周|上月|季度|去年|指定市场/u.test(text),
    "请确认本款所属市场、单一渠道或分渠道、原成交均价不变的销量份额情景。");
  const fields = text.match(field) ?? [];
  requireInput(fields.length <= 2 && new Set(fields).size === fields.length &&
    (!/战场/u.test(text) || fields.length) && !/交集|共同|同时参与|排除|差集|各自|分别算|分别看|各算|仅前者|仅后者/u.test(raw) &&
    (!/并集|合并|去重/u.test(text) || fields.length === 2),
    "请给出本款直接参与的一至两个不同战场编码，两场只支持取并集去重。");
  const time = windows(text, position.test(text));
  const pct = target(text);
  const rest = text.replace(field, "").replace(length, "").replace(endWeek, "").replace(/\d+(?:\.\d+)?%/gu, "");
  const unknown = rest.replace(vocabulary, "");
  requireInput(!unknown || (/^[A-Z]{2,}-/u.test(sku) && /^(?:\p{Script=Han}{2,8}|[A-Z]{2,14})$/u.test(unknown) &&
    !/年|月|天|周|店|价格|档位/u.test(unknown) && rest.replace(/型号为|型号|机型|[:：]/gu, "").includes(unknown + "本款")),
    "请核对品类、完整型号、渠道和业务周。只支持本款所属市场或直接战场的同档销量份额情景。");
  const topic = parts.filter(x => scenario.test(x) || upside.test(x)).join(" ");
  // A unit share defines the denominator, not the requested ranking unit.
  const units = /(?:销量|成交量)(?!份额|占比)|多少台|台多少|增量台数/u.test(topic) &&
    !/销售额|销额|成交额|量额|金额|多少元|元多少|多少钱/u.test(topic);
  return { view: "space", space_assessment: true, category_code: category, sku, lookup: "model",
    space_metric: units ? "units" : "revenue", ...time, ...(channel && { channel }),
    ...(fields.length && { reference_fields: fields }), ...(pct !== undefined && { target_share_pct: pct }) };
}

function verify(data, ctx) {
  bind(data, ctx);
  return true;
}
export default { match, args, verify, present: bind };
