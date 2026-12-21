# 第六批联合取舍 · 改表达、改现款还是补新品

[主问题与补充设计](https://github.com/zssggle-rgb/catforge/issues/152#issuecomment-7895710562) · [联合设计](../design/wave-6.md) · [实施前的差距和反例](https://github.com/zssggle-rgb/catforge/issues/152#issuecomment-7896827851) · [能力登记](../../brand-manager-expert-capabilities.md)

## 经理怎么问，如何读答复

“针对同一项消费需求，已有产品能否解决？应调整卖点、迭代现款还是补一款新品？”

先问哪一款、要解决什么问题。现款不必先有对标。仅查“主卖点是什么”仍是 PR-05，面向小厨房问“首要卖点是什么”回到 CS-01 重选。只问脚本、现款改造或新品定义时仍走原分题。多款不能按出现顺序判断谁是本品。选择过程中保留原句、两款角色、版本和条件。

以下均为测试输入或拟议判断，未作实图、模型或真人验收。

| 补充条件 | 首先核对 | 怎样改判 |
|---|---|---|
| 小厨房家庭想让冰箱和橱柜齐平，容声505 | 核本款选购问题、标准、受众、场景、厂家原话和限定。未提供有来源的已发稿时，只拟议如何讲 | 任务换成防串味就重选。撤掉原文时不得沿用台词。安装效果要补同款图和实测 |
| 机身宽不超过600mm，构造机型 AB-505EX 为61cm | 超出10mm，停用相应承诺，试做窄机身并复核有效容积 | 上限改61cm时只通过本项。若改成柜位净宽60cm，先核散热和预留，不据此判断机身超限 |
| 对标 XY-502WW，专业电商 | 同量法展示两款已核尺寸。相对判断须同时对齐通用任务、标准、前提和同档 | 撤掉同档或对手测量资料，不判断同档优劣。本款独立测量仍可用 |
| 冰箱，专业电商，基础市场「厨房」，品牌「样牌」全线，需求键task:b | 构造样本核 A、B 两款。经营窗口 26W05 至 26W08 对比 26W01 至 26W04。末周同题成交并集 A、X 共70台、8000元。原样本 A 缺同题战场，先补证。补齐 A 自己的选购问题与 M1 关联后才先核其适用条件及供给 | 只认登记名之外的成交渠道。单周成交不证明有货。价带缺失不补用其他版本。漏成员、唯一对手、只有相同标签都不足以立新品 |
| 另写短视频脚本，目标是完成比较，短视频可用，有同款样机和素材许可 | 仅在用户要求时按选中的同一条主张接宣传方案和脚本。核对行动目标、可用资源及使用范围 | 禁拍、许可仅限内审、权属未明或许可撤回，不能继续使用原拍摄安排，也不自动改渠道 |

## 实现与原件

- [入口](../../../tools/openclaw/manager-answer/studies/need-choice.mjs)在互斥判定之前识别同题多种动作取舍。[单款 Skill](../../../tools/openclaw/skills/catforge-product-definition/studies/CS-01.md)和[全线 Skill](../../../tools/openclaw/skills/catforge-market-map/studies/PI-03.md)沿用分题号。仅从回执选事实、行动与追问，不写入新业绩假设。
- [当前产品](../../../apps/gtm-mcp/src/catforge_gtm/need_current.py)复用 `get_sku_profile` 的 `profile_type=message_strategy`。传 `sku`、`message_focus`、`need_choice`。按需加 `focus_need`、`conditions`、`competitor`、成交 `channel`。柜位单列 `need_choice.opening`。原厂资料不按成交渠道过滤。每源只比最近一条授权历史稿，日期、出处、标题与同一句所列前提另存，不推测线上现状。只有指定对手和渠道才调用 PI-02 对照。需要传播时传入 `need_choice.campaign` 及可选 `script`，分别复核同版主张与物料绑定。
- [全线取舍](../../../apps/gtm-mcp/src/catforge_gtm/need_supply.py)复用 `get_market_size` 的 `view=portfolio_plan`，传 `category_code`、`brand`、`market`、`channel`、`line_need` 和可选的 `line_band`、`week`、`weeks`、`compare_week`。不能同时试撤。单款已给基础市场和渠道且能锁定通用任务时同样复核全线。PI-03 的经营期与 PI-01 的末周分开，价带沿用本版规则适用期。以同任务、同价值、同档的直接回应及同一字段下至少两款正成交参考交叉核实，重复标签按 SKU 去重。仅双方均通过且没发现其他现款或待核成员时，才保留补位试验。缺货、工程可行性、成本和需求验证仍须单独查。
- [结果结构](../../../apps/gtm-mcp/src/catforge_gtm/need_choice.py)沿用展示契约 1.2，`decision.method_version=1.0`。`request` 保留问题条件，`sources` 分项留题号、分析号、版本、渠道、期间、原文依据、限制与改判办法。未调用的研究不给分析号。`supply` 记录成员、待核款、直接回应和并集。[分题校验](../../../tools/openclaw/manager-answer/studies/need-choice-verify.mjs)与共用核验分别核摘要、原件路径、成交范围、身份及选择。三条追问按原件回答“哪里能证明”“还缺什么”“什么条件下改变建议”。换款、换条件、换周须重新计算。

## 验证边界

[入口与两次选款](../../../tools/openclaw/manager-answer/need-choice.test.mjs)覆盖委托条件、许可、邻题等。[构造图与内存 SDK](../../../apps/gtm-mcp/tests/test_need_choice.py)覆盖量法、历史稿、同题换窗口、撤证、联合回执进卡、三条追问和原件篡改。测试图中的名称、价格与销量不代表真实冰箱数据。实图由独立复核会话串行验证，开发侧不加载，不向飞书发信。CI 和复核证据按提交记录在 #152 与关联草稿 PR。
