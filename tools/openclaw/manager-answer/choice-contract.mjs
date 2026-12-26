// Shared vocabulary, not a ranking. A condition describes what could change an
// option. It is neither a finding nor a mandatory follow-up task.
const option=(label,condition,support=[],limits=[])=>({label,condition,support,limits});
const terms=option("恢复本品原有成交条件","仅在同链接同口径确认权益收回且仍能恢复时",
  ["own-rise"],["composition","week-sensitive"]);
const hold=option("维持当前标价","若价差主要随组合或权益变化，保留对价格压力的观察",
  ["cheaper-loss","exception","composition"],["loss","inverse","wider-loss"]);
const test=option("可撤回的小范围试价","需有可比曝光、实际到手条件和能判读转化的对照，历史因果无需先证实",
  ["wider-loss","inverse"],["exception","one-unit","composition","lead"]);
const message={
  lead:option("主推该利益","目标用户重视且同等服务下体验有可核实差别时加强主张",
    ["product","bilateral"],["partial","lead","unmatched"]),
  qualify:option("作为入围条件或限定场景表达","双方都在宣传时仍可重要，按各自证据限定承诺",
    ["product","partial","bilateral"],["lead","unmatched"])
};
const explanations={
  relative:option("相对竞争位置变化","仅在同渠道同一固定组内解释",["loss","gain"],["one-unit","week-sensitive","flip"]),
  composition:option("组内规模或构成变化","比较不同时间窗并保留原分母，不能推定发生转单",
    ["divergence","flip","movement"],["week-sensitive"])
};

export const alternatives={
  overview:explanations, explain:explanations,
  adjust:{hold,terms,test,
    reprice:option("调整标价","可比条件下相对压力持续且可排除可售性等替代解释时再评估",
      ["wider-loss","inverse"],["exception","week-sensitive","cheaper-loss","one-unit","composition"])},
  follow:{hold,terms,test,
    match:option("跟随指定对手降价","须确认对手的有效降价仍在持续，比较同等权益和购买任务",
      ["peer-cut"],["own-rise","peer-rebound","cheaper-loss","exception","composition"])},
  trial:{
    wait:option("保留压力判断，暂缓试验","若无法区分试价与曝光或权益变化，试后也无法解释",
      ["one-unit","exception","lead"],["inverse","wider-loss"]),test},
  message,
  premium:{...message,
    attribute:option("把价差归于该项利益","需要同条件的选择或支付证据，单靠成交价差和宣传无法确认",[],
      ["composition","loss","partial","lead","unmatched"]),
    separate:option("保留使用取舍，单列支付意愿待证","即使产品体验有差别也须独立验证愿付",
      ["product","partial","composition"])},
  monitor:{
    defend:option("常规防守","看已跟踪对手的规模和近期净增，新增异动可改变核查顺序",
      ["base"],["flip","movement"]),
    investigate:option("优先核查新增压力","看份额增量、末周异动与共同购买任务，待核对象不能直接认定为替代",
      ["movement"],["week-sensitive","outside","sibling","uncertain","roster-gap"])},
  facts:{},compare:{},advantage:{},copy:{}
};

// Apply a limit to the specific observation, never to the whole question.
export const bounds={
  trade:"固定组份额限本渠道和所列期间，成交均价不能证明官方改价。",
  pair:"价差为本品减对方。前后四周、近期前后两周和末两单周各自解释，不能串用主导方。",
  "cheaper-loss":"只能反驳更便宜就足够，仍可能有价格压力。",
  inverse:"相邻周价差与固定组份额及双款占比反向，只提示关联，不能估算弹性。",
  exception:"存在相反变化，限制单一价格解释，不能排除价格影响。",
  composition:"逐周与合并价差方向相反，先看成交结构，不能据此判断愿付。",
  "one-unit":"同量时分母也要调整。小基数限制精度，压力和试验可判读性分开。",
  flip:"扣除该成员只检查分母敏感性，保留原份额，不能推断转单。",
  outside:"原名单之外，按图谱与成交各自截止周列为待核对象。",
  overlap:"共同购买利益仅提示可能竞争，不能证明实际替代。",
  product:"引用前按原文与适用对象核对。不同条件的单项能力不能合并承诺。",
  bilateral:"双方原文可对照，优劣仍须同一标准。",
  partial:"仅限重合的使用价值，不能推定同一工况或横向胜出。",
  lead:"仅作回查线索，不能作为同标准比较依据。",
  unmatched:"双方依据不足，保留单方证据，未提及不代表不具备。"
};
