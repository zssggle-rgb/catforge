import { marketName } from "./market-scope.mjs";

const other = /单品|这款|这台|我方|我品|本品|我们|我司|强弱|薄弱|优势|弱点|短板|产品力|直接竞品|威胁|布局|增长空间|需求组|消费者|价格策略|降价|调价|市场地位|市场位置/;
const arena = /战场|哪块|哪一块|哪几块|\bM\d+(?:-\d+)?\b/i;
const explicit = /一家独大|一枝独秀|竞争格局|竞争强度|竞争.{0,4}加剧|竞争.{0,3}集中|HHI|赫芬达尔/i;
const pressure = /竞争(?:压力|.{0,5}(?:激烈|更强|变强|变弱|激化|缓和|趋缓))|集中|分散|头部(?:份额)?差距|冠亚差|(?:追|咬)得最?[近紧]|接近.{0,5}(?:品牌|对手)|对手.{0,5}接近|最卷/;
const leaders = /领先|领跑|头名|龙头|(?:谁|哪家|哪个品牌).{0,9}(?:第一|最高|最大)|(?:第一|最高|最大).{0,5}(?:谁|哪家|哪个品牌)|品牌份额第一/;

// The battlefield code and "份额" can qualify the same competition question.
// Keep an independent roster or sizing request for the planner to disambiguate.
export function competitionGoals(prompt) {
  const text = prompt.replace(marketName, " ").replace(/\s+/gu, "");
  if (other.test(text)) return;
  const size = /规模|市场容量|有多大|盘子|增速|增长|各占|构成|份额(?:是|有|为)?多少|占比(?:是|有|为)?多少|占(?:了)?多少|(?:销量|销额|销售额|成交额|份额|占比)(?:怎么|如何|怎样)?(?:变化|变动|升降|增长)|占.{0,12}(?:市场|品类|大盘|冰箱)(?:的|中|里|内)?(?:份额|占比)/.test(text);
  if (!explicit.test(text) && !(arena.test(text) && (pressure.test(text) || leaders.test(text)))) return;
  const catalog = /市场地图|市场划分|划分.{0,6}市场|市场.{0,6}(?:分成|怎么分|如何分|分哪)|哪些机型|哪些款|几款|多少款|成员|机型名单|机型清单|交集|并集|差集|重叠|归属|选购问题/.test(text);
  return { catalog, size };
}
