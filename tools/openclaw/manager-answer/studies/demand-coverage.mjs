// The joint category question keeps one authorized CI-03 receipt. Standalone
// layout and marginal rankings still use their original views.
export function wantsCoverage(text) {
  return !/[「」“”"]|产品布局|产品定位|哪个品牌|关注哪些因素|为什么|变化|增量|增长|下滑|试算|供需|战略|策略|下架|新品|战场/u.test(text) &&
    /客群|人群|消费群体/u.test(text) && /场景/u.test(text) && /需求/u.test(text) &&
    /成交|销额|销售额|多大生意|有生意|市场规模|形成规模|有规模/u.test(text);
}

// Use a dedicated vocabulary. Words accepted by the marginal map (e.g. 家庭,
// 客户, 品牌) can be scope restrictions here, especially after 只看 + channel.
const phrases = new RegExp([
  /专家分析|麻烦|请问|帮我|查一下|看一下|我想知道|想了解|请|看看|梳理|分析|列出|查询|告诉我/,
  /电热水器|油烟机|洗衣机|冰箱|冰柜|空调|彩电|电视|品类|全品类|完整品类|整个|全部|所有|授权|范围/,
  /各渠道|分渠道|按渠道|分列|分别|最新|本期|当周|截至|目前|现在|市场|里面|消费人群|消费群体|客群|人群|使用场景|场景/,
  /选购问题|需求组合|需求|组合|关联|对应|产生|形成|成交量|成交额|成交|量额|销额|销售额|生意|规模|多大|最大|最高|最多|多少|支撑/,
  /我品|我方|我们|本品|自己的产品|自家|竞争对手|对手|竞品|被|由|占据|占了|占着|接住|承接|直接|回应|满足|覆盖|已在卖|在卖/,
  /哪些|哪几|哪种|哪类|哪个|什么|怎样|如何|哪|谁|各自|不同|一起|以及|与|和|及|跟|的|在|中|里|下|对|还|是|有|都|已|已经|仅有|只有|了|没|做|吗|呢|[，,。.!！、？?：:；;（）()\s]/,
].map(r => r.source).join("|"), "gu");

export function coverageScope(text) {
  const clean = text.replace(/(?:只看|仅看)?(?:专业电商|平台电商)(?:渠道)?/gu, " ");
  const start = clean.search(/人群|客群|消费群体|场景/u);
  if (start < 0 || /我品|我方|我们|本品|自家|竞品|对手|产品/u.test(clean.slice(0, start))) return false;
  return !clean.replace(/(?:有没有|没有|已有|已经有|有|的)(?:合适的?)?产品(?=回应|覆盖|承接|满足)/gu, " ")
    .replace(phrases, "");
}
