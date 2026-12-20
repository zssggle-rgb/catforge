// The joint category question keeps one authorized CI-03 receipt. Standalone
// layout and marginal rankings still use their original views.
export function wantsCoverage(text) {
  return !/[「」“”"]|产品布局|产品定位|哪个品牌|关注哪些因素|为什么|变化|增量|增长|下滑|试算|供需|战略|策略|下架|新品|战场/u.test(text) &&
    /客群|人群|消费群体/u.test(text) && /场景/u.test(text) && /需求/u.test(text) &&
    /成交|销额|销售额|多大生意|市场规模|形成规模|有规模/u.test(text);
}
