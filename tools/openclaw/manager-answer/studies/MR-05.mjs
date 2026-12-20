import { hasUnresolvedVariant, modelText, requireInput } from "../study-kit.mjs";
import { bind, monday, weekMs } from "./MR-05-verify.mjs";

const position = /市场(?:位置|地位|排位|排名)|处在哪个市场|在哪个市场|(?:属于|参加|参与|进入)(?:哪个|哪些)(?:基础|细分)?市场|排(?:在)?第几|排名|排位|名次|位次|位置(?:变|升|降|上升|下降|前移|后移|如何)|(?:市场|销量|销额|销售额|量|额)?(?:份额|占比)|占了?多少/u;
const adjacent = /直接竞品|竞品榜|竞争对手|竞品排名|品牌(?:的)?(?:排名|位置|地位|份额)|品牌市场|系列排名|集中度|竞争压力|替代关系/u;
const scenarios = /参考份额|目标份额|争取空间|还能多卖|保住销额|试价|降价|涨价|经营诊断|先查自己/u;
const field = /M\d+-\d+/giu;
const end = /(?:20)?\d{2}W\d{2}/giu;
const length = /(最近|近|过去|前)?(\d+|[零一二两三四五六七八九十]+)周/gu;
const numbers = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二", "十三"];

function match({ prompt, models }) {
  if (adjacent.test(prompt) || (!models.length && !/(?:这款|本款|单款|机型|型号|\d{5,}W\d+).{0,30}市场位置/iu.test(prompt))) return 0;
  // A goal share in a scenario does not request the product's existing position.
  return prompt.split(/[。？?！!；;，,]|以及|另外|同时/u)
    .some(part => position.test(part) && !scenarios.test(part)) ? 2 : 0;
}

function timing(text) {
  const durations = [...text.matchAll(length)];
  const count = token => /^\d+$/u.test(token) ? Number(token) : numbers.indexOf(token.replace("两", "二"));
  const ends = text.match(end) ?? [];
  const weeks = durations.length ? count(durations[0][2]) : ends.length === 2 ? 1 : 4;
  requireInput(weeks >= 1 && weeks <= 13 && durations.length <= 2 && durations[0]?.[1] !== "前" &&
    (durations.length < 2 || (count(durations[1][2]) === weeks && (durations[1][1] === "前" || ends.length === 2))),
    "请说明每期一至十三周的等长窗口，例如最近四周对比前四周。");
  requireInput(ends.length <= 2 && ends.every(token => Number.isFinite(monday(token))) &&
    (ends.length !== 2 || (/对比|相比|比较|对|比|VS/u.test(text.split(end)[1]) &&
      monday(ends[0]) - monday(ends[1]) >= weeks * weekMs)),
    "请先写本期末周，再写不重叠的对比期末周，保留相同周数。");
  return { weeks, ...(ends[0] && { week: ends[0] }), ...(ends[1] && { compare_week: ends[1] }) };
}

// Validate the complete qualification before accepting the default market.
// In a joint request the other goal may carry the shared product, channel or window.
const terms = new RegExp([
  /请帮我|请问|麻烦|帮我|给我|我想知道|想了解|看看|查一下|看一下|看下|查下|请|查|分析|看|比较|对比|相比|对照|比起|截止到|截至|本期|上期|前期|末周|两期|最近|近期|当前/,
  /冰箱|空调|彩电|电视|洗衣机|电热水器|油烟机|冰柜|REFRIGERATOR|专业电商|平台电商|分渠道|按渠道|各渠道|两个渠道|分别/,
  /型号为|型号|机型|单款|单品|这款|本款|这个|产品|参加|参与|进入|属于|各自|容量|增速|同一批|同款|对手|各个|各|直接|价值战场|战场|基础市场|细分市场|市场|整体/,
  /销量|销售额|销额|量额|成交量|成交额|份额|占比|排名|排位|位次|名次|第几名|第几|排|名|位置|地位|观察|固定|可比|变化|变动|变/,
  /上升|下降|下滑|提升|提高|前移|后移|前进|后退|涨|跌|上去|下去|升|降|掉|进|退|少|多|大|小|高|低|好|差|持平|多少|占/,
  /什么|哪个|哪些|哪|怎么样|怎样|怎么|如何|为什么|为何|有没有|还是|有|没有|没|了|呢|吗|嘛|能|到|处|在|中|里|内|的|是|与|和|及|对|比|VS|量|额|它|也|还|顺便|再|想|问|另外|同时|以及|[\s,.，。！？?!、:：；;（）()]/,
].map(x => x.source).join("|"), "gu");

function args({ prompt, models, category, channel, channels = [], dimension }) {
  const text = modelText(prompt).replaceAll(modelText(models[0] ?? "本款"), " 本款 ");
  const time = timing(text);
  const range = (time.week ? "截至" + time.week : "最近") + (time.weeks === 4 ? "四" : time.weeks) +
    "周对比" + (time.compare_week ? "截至" + time.compare_week + "的等长窗口" : "前一等长窗口");
  requireInput(category && models.length === 1 && !hasUnresolvedVariant(prompt),
    "请提供一款产品的品类和完整型号。我会保留" + (channel ?? "分渠道") + "范围，按" + range + "比较。");
  requireInput(channels.length <= 1 && !dimension && !/全渠道|跨渠道|合计|同比|环比|日均|上周|本周|昨天|上月|本月|季度|去年|渠道(?:占比|份额)|(?:中|里|内)的?(?:专业|平台)电商的?(?:销量|销售额|销额)?(?:份额|占)|不含|排除|不要|不看|除外|剔除|价带|档位|价位|线下|线上|同档(?!参考份额)|(?:品牌|品类)内/u.test(text),
    "请指定一个渠道或分渠道查看本款在所属基础市场的份额与名次，不能合并渠道或自定分母。");
  const sku = models[0];
  const fields = text.match(field) ?? [];
  requireInput(fields.length <= 1 && (fields.length || !/(?:在|指定|这个|该|只看)战场/u.test(text)),
    "请指定一个直接参与的战场编码，或按基础市场查看。");
  const parts = text.replace(length, " ").replace(end, " ").replace(field, " ")
    .split(/[。？?！!；;]|以及|另外|同时/u);
  const otherGoal = /备选|入选|购买理由|放弃理由|为何.{0,12}买|为什么.{0,12}买|降价?\s*\d+\s*%|调价试算|诊断|先查|掉量|少卖|目标份额|可争取空间|参考份额/u;
  const scope = parts.filter(part => !otherGoal.test(part) || (position.test(part) && !scenarios.test(part)));
  requireInput(scope.some(part => position.test(part)) && scope.every(part => {
    const excess = part.replace(terms, "").trim();
    // The common receipt checks the exact brand immediately preceding a full model.
    return !excess || (/^[A-Z]{2,}-/u.test(sku) && !/月|周|年|天|季度|昨天|同比|环比|同价|线上|线下/u.test(excess) && /^(?:\p{Script=Han}{2,8}|[A-Z]{2,14})$/u.test(excess) &&
      part.replace(/\s|型号为|型号|机型|[:：]/gu, "").includes(excess + "本款"));
  }), "请核对完整型号、业务周和市场范围，指定战场时请用其编码。");
  const topic = scope.join(" ");
  const units = /销量|成交量|量份额|量排名/u.test(topic) && !/销售额|销额|成交额|量额|额份额|额排名/u.test(topic);
  return { category_code: category, sku, lookup: "model", view: "position", position_comparison: true,
    position_metric: units ? "units" : "revenue", ...time, ...(channel && { channel }),
    ...(fields.length && { position_field: fields[0] }) };
}

function verify(data, ctx) {
  bind(data, ctx);
  return true;
}

export default { match, args, verify, present: bind };
