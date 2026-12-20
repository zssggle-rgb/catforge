import { hasUnresolvedVariant, modelText, requireInput } from "../study-kit.mjs";
import { verify } from "./BA-06-verify.mjs";

const decline = /少卖|卖少|卖不动|掉量|掉额|下滑|下降|下跌|走弱|回落|销量.{0,3}[跌掉降减]|销(?:售)?额.{0,3}[跌掉降减]|量额双降/u;
const reason = /为什么|为何|为啥|怎么回事|什么原因|原因|先查|先看哪|出了什么问题|哪里出了问题|谁的问题/u;
const market = /大盘|市场|本款自身|自身问题|自己的问题|自己出|先查自己/u;
const peer = /同门|兄弟款|主要竞品/u;
const trial = /(?:降|涨|下调|上调)(?:价|低)?\s*\d+(?:\.\d+)?\s*[%％]|调价试算/u;

function match({ prompt, models }) {
  if (/产品组合|产品线|品牌整体|全品牌|品牌大盘|需求组合|客群|人群|顾客|消费者.{0,10}(?:购买|选择|放弃|买|偏好)|购买理由|用户为什么|品牌份额/u.test(prompt)) return 0;
  // The common capacity parser treats 只 as a quantity unit. Never fall back
  // to an unfiltered review if an alias is immediately followed by 只看.
  if (!models.length && !/本款|这款|这台|单款|单品|机型|型号|经营诊断|\d{2,4}只(?:看|算|统计)/u.test(prompt)) return 0;
  if (/经营诊断|经营变化与原因|市场问题还是|(?:大盘|市场)还是(?:先查)?(?:我品|自己|本款|自身)|(?:自己|本款|自身)还是(?:先查)?(?:大盘|市场)/u.test(prompt)) return 2;
  if (!trial.test(prompt) && /保(?:住)?(?:销(?:售)?额|额|销量|量).{0,9}(?:先查|先看|怎么排|优先核)/u.test(prompt)) return 2;
  if ((peer.test(prompt) || market.test(prompt)) && /同步|同向|反向|也这样|一起跌|一起掉/u.test(prompt)) return 2;
  if (!decline.test(prompt) || /冲击|抢走|抢量|跟价|威胁|市场(?:位置|地位|排名|排位)|(?:份额|占比|排名|名次)(?:下降|下滑|走弱)/u.test(prompt)) return 0;
  if (trial.test(prompt) && !market.test(prompt) && !/原因|为什么|为何|先查/u.test(prompt)) return 0;
  return reason.test(prompt) || market.test(prompt) && /问题|影响|有关|拖累|怪|因为|一起|跟着|也跌/u.test(prompt) ? 2 : 0;
}

// Classify numbers only after removing resolved model spans. Four-week windows,
// reported changes and a separate price trial do not specify a price segment.
function checkScope(text) {
  const rest = text.replace(/(?:只看\s*)?(?:平台电商|专业电商)|按渠道|分渠道|各渠道|哪[个些]渠道|同渠道/gu, " ")
    .replace(/[四4]周|(?:降|涨|下调|上调)(?:价|低)?\s*\d+(?:\.\d+)?\s*%/gu, " ")
    .replace(/(?:少卖|多卖|减少|下降|下滑|下跌|增加|增长|掉了|跌了)了?\s*\d+(?:\.\d+)?\s*(?:台|%|万元|元)/gu, " ");
  const outlet = /电商|渠道|天猫|京东|抖音|淘宝|拼多多|线上|线下|店|平台|分站|站点|分部|商场|商城|专柜|卖场|专区|门市|分区|片区|大区|[东南西北]站|[东南西北]区|华[东南西北中]|地区|省份/u;
  const segment = /[0-9]|[百千万]元|[一二两三四五六七八九十][百千万]|价位|价带|价档|价格带|价段|档位|[一这那哪高低中]档|[高中低]端|[高中低]价|以上|以下|高于|低于|不超|区间/u;
  const subset = /战场|剔除|排除|不含|不要看|仅限|只算|只统计|只看.{1,9}市场|市场\s*[为是]?\s*[「“"]|[「“"][^」”"]+[」”"]市场|(?:多门|对开门|三门|单门|双门|两门)冰箱/u;
  requireInput(!outlet.test(rest) && !segment.test(rest) && !subset.test(rest),
    "诊断只支持已发布成交渠道和本款所在基础市场。请去掉店铺、地点、价位或其他筛选后再查。");
}

function args({ prompt, models, category, channel, channels = [], dates = [], dimension }) {
  requireInput(models.length >= 1 && models.length <= 2 && !hasUnresolvedVariant(prompt),
    "请给出要诊断的本品完整型号，冰箱也可用品牌加容量。可另指定一款同门。");
  const [own, sibling] = models;
  let rest = modelText(prompt);
  if (sibling) {
    const middle = rest.split(modelText(own))[1]?.split(modelText(sibling))[0];
    // An unseparated role can be read as the brand by the common brand
    // check. Disambiguate before the read, without rewriting the question.
    requireInput(!/(?:同门|兄弟款)\s*$/u.test(middle) && !/^(?:同门|兄弟款)/u.test(sibling),
      "请用“同门是”连接第二款完整型号，避免把同门称谓当作品牌。");
    requireInput(/同门|兄弟款/u.test(middle) && !/竞品|对手/u.test(middle) &&
      !/同门|兄弟款/u.test(rest.split(modelText(own))[0]),
      "请先给主款，再说明同门是哪款授权本品。两款竞品对比请另问。");
  }
  for (const model of models) rest = rest.replaceAll(modelText(model), "本款");
  const windows = rest.match(/(?:最近|近|过去|前)?(?:\d+|[一二两三四五六七八九十]+)周/gu) ?? [];
  requireInput(dates.every(s => windows.includes(s)) && windows.length <= 2 && windows.every(s => /^(最近|近|过去|前)?[四4]周$/u.test(s)) &&
    !windows[0]?.startsWith("前") && (windows.length < 2 || windows[1].startsWith("前")) &&
    !/同比|[上本下这每当]周|[天月季年]|截至|截止|\d{2}W\d+|前期对|上期|[0-9]日/u.test(rest),
    "经营诊断按最近四周对照前四周，请确认这一时间范围。");
  requireInput(!dimension && channels.length <= 1, "请指定一个已发布成交渠道，或按渠道分别诊断。");
  checkScope(rest);
  return { own, lookup: "model", view: "diagnosis", ...(category && { category_code: category }),
    ...(channel && { channel }), ...(sibling && { sibling }) };
}

function present(data, { prompt = "" } = {}) {
  const diagnosis = prompt.split(/[，,。？?！!；;]/u).filter(s => !trial.test(s) &&
    !/多卖多少|多卖几|试算/u.test(s)).join("");
  const amount = /保(?:住)?销(?:售)?额|保额/u.test(diagnosis) ||
    /销(?:售)?额|掉额|成交额/u.test(diagnosis) && !/销量|少卖|掉量|保量/u.test(diagnosis);
  const rows = data.report.findings;
  const ranking = amount ? data.assessment.revenue_order : data.assessment.units_order;
  const priority = new Set(ranking.flat());
  const byName = new Map(data.channels.map(({ channel }, i) => [channel, rows.slice(3 + 3*i, 6 + 3*i)]));
  const groups = [...new Set([...priority, ...byName.keys()])].map(k => byName.get(k));
  // Keep the independent urgency and all counterexamples out of PICK.
  const primary = [rows[2], ...groups.map(g => g[Number(amount)]), ...groups.map(g => g[2]),
    rows[Number(!amount)], ...groups.map(g => g[Number(!amount)])];
  const complete = data.assessment.channels.some(c => c.units.status !== "incomplete");
  const actions = complete ? [
    "建议核对同渠道相同链接的在售、库存和到手权益，按末周份额复核顺序。",
    "建议对照同门和竞品报送及活动记录，核实反向变化是否持续。",
  ] : ["建议先核对报送与在售记录，量额齐全后重算。"];
  return { subjects: [data.own.identity.model, ...(data.sibling ? [data.sibling.model] : [])],
    headline: rows[Number(amount)].detail, primary, optional: rows.slice(3 + 3 * groups.length), actions };
}

export default { match, args, verify, present };
