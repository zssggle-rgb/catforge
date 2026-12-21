import { requireInput } from "../study-kit.mjs";
import performance from "./BA-01.mjs";
import { marketName, portfolio } from "./market-scope.mjs";
import { verify } from "./BA-02-verify.mjs";

const risk = /经营风险|风险(?:和|与|及|、|还有|跟)机会|机会(?:和|与|及|、)风险|(?:先|优先|最大|主要|哪些|什么|有啥|哪块|哪项).{0,7}风险|风险.{0,6}(?:先|最大|哪些|在哪)/u;
const dependence = /(?:增长|增量|业绩|销额|品牌)[^？?；;。]{0,8}(?:依赖|依靠|靠|集中在)(?:了|于)?(?:少数|几款|爆款|单一|单款|一两款|一款|一个渠道|一个品类)|(?:单款|爆款|单品|渠道|品类)依赖/u;
const persistent = /(?:连续|持续|一直|连着|反复).{0,6}(?:失|掉|丢|降|跌).{0,3}份额|份额.{0,4}(?:连续|持续|一直|连着|反复).{0,3}(?:失|掉|丢|降|跌|下滑)|新增长点|增长点.{0,6}(?:关注|跟踪|值得|承接)|值得关注的增长点/u;

function match({prompt, models}) {
  const text = prompt.replace(marketName, "");
  if (models.length || portfolio.test(text) ||
      /竞品|对手|促销|试算|降价|定价|倒挂|撤掉|退市|下架|供应链|安全风险|舆情|投诉|消费者|增长空间|可争取|目标份额/u.test(text)) return 0;
  return risk.test(text) || dependence.test(text) || persistent.test(text) ? 2 : 0;
}

// Only translate the risk objective for BA-01's brand and period parser.
// Keep unknown constraints, additional requests and quoted market names intact.
const objectives = new RegExp([
  /(?:最)?(?:值得|需要|应该|该)?(?:优先|先)?(?:处理|关注|盯住|盯|核查|看|查)?(?:的)?(?:哪些|哪个|哪项|哪块|什么|啥|主要|最大)?(?:经营)?(?:风险(?:和机会|与机会|及机会|还有机会|跟机会|、机会)?|机会(?:和|与|及|、)风险)(?:有哪(?:些|个)|有什么|有啥|是什么|在哪(?:里|儿)?|(?:哪(?:个|项|些))?最?值得先?(?:关注|处理|盯)|哪个最大)?/,
  /(?:品牌)?(?:增长|增量|业绩|销售额|销额)?(?:是否|是不是|会不会|有没有)?(?:太|过度|只|就|主要|全|都)?(?:依赖|依靠|靠|集中在)(?:了|于)?(?:少数品类、渠道或爆款|(?:少数|少数几|几|单一|单个|一两|一个|一|单)?(?:款爆款|款机型|款产品|款|爆款|产品|渠道|品类|机型))(?:吗|呢)?/,
  /(?:爆款|单款|渠道|单品|品类)依赖(?:风险|度)?(?:有多大|严重吗|高吗|怎么样|如何)?/,
  /(?:哪些|哪里|哪块|哪一块|哪个|哪几个)?(?:重要|重点|细分|基础)?(?:市场|战场)?(?:在|正|还在|有)?(?:持续|连续|一直|连着|反复)(?:在)?(?:掉|丢|失去|失|跌)(?:销额)?份额(?:的市场|吗|了)?/,
  /(?:哪些|哪块|哪个)?(?:重要|重点|细分|基础)?(?:市场|战场)?(?:的)?(?:销额)?份额(?:在)?(?:持续|连续|一直|连着|反复)(?:在)?(?:掉|跌|下降|下滑)(?:吗|了)?/,
  /(?:最?值得关注的|哪些|哪个|什么|还有哪些|有啥|有什么)?(?:新)?增长点(?:值得|要|需要)?(?:关注|跟踪|承接|在哪|有哪些)?/,
].map(r => r.source).join("|"), "gu");

function args(ctx) {
  requireInput(match(ctx), "请明确要核对品牌经营风险、增长依赖或持续失份额。");
  const quoted = [];
  const plain = ctx.prompt.replace(marketName, m => { quoted.push(m); return "\0"; }).replace(/\s+/gu, "");
  requireInput(!/增长来源|增长靠什么|品牌地位|[涨降]价|规模|大盘|占比|多少|合计|市场容量|份额有|份额是|份额怎么|同比|环比|上一周|下周|排除|只有|仅限/u.test(plain),
    "请单独核查品牌风险，不要附加其他经营指标或筛选。");
  const scoped = plain.replace(objectives, "\x01");
  requireInput(!/[\x01]/u.test(plain) && !ctx.prompt.includes("\0") && scoped !== plain &&
    !/风险|机会|依赖|份额|爆款|战场|增长|增量|单款|少数|哪款|集中在|附加|销量|销售额|销额|均价|贡献|结构|怎么变|变化|主要来自|组合|盘子|市场有|比较|对手/u.test(scoped),
    "请说明要核对的品牌、品类与风险类型。");
  const prompt = scoped.replace(/\x01/gu, "增长").replace(/\0/gu, () => quoted.shift());
  const input = performance.args({ ...ctx, prompt });
  requireInput(plain.includes(input.brand) && !/风险|机会|依赖|值得|先盯|先查|我方|我们|全体|爆款/u.test(input.brand),
    "请给一个明确的事实主品牌。");
  return {...input, view: "brand_risk"};
}

function present(data, {prompt}) {
  const rows = data.report.findings;
  const first = dependence.test(prompt) && !risk.test(prompt) ? [0, 1, 2] :
    /增长点/u.test(prompt) && !risk.test(prompt) ? [2, 1, 0] : [1, 2, 0];
  requireInput(data.reviews.length <= 2, "请指定一个成交渠道核查风险。");
  const coverage = 3 * data.reviews.length;
  return {subjects: [], primary: [...rows.slice(coverage+1), ...first.flatMap(n => data.reviews.map((_, j) => rows[3 * j + n]))],
    optional: [rows[coverage]], actions: ["建议先核对周报、在售与恢复信号，再看同组份额和主力款。",
      "建议按同一渠道和名单，在下一等长窗口复核增长是否持续。"]};
}

export default {match, args, verify, present};
