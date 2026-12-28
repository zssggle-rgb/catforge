# 品牌经理专家能力登记表

[问题目录](brand-manager-expert-questions.md)说明专家要回答什么。[主 Issue #152](https://github.com/zssggle-rgb/catforge/issues/152)维护批次与依赖。这里按同一编号登记如何调用、如何复用和验证到哪一步。点击编号看单题 Issue，点击验收状态看交付记录。

## 交付要求

每次交付或变更专家问题时，在同一 PR 更新本表对应行及下方同编号记录，在子 Issue 回填 PR、验证版本和结果。复用现成能力也要登记。尚未核对的入口用「—」表示，不据此判断能力缺失。批次按 #152 登记，涉及 VOC、动作或反馈的题目保留数据条件。

- **研究与复用**　写明成果、范围、输入来源、依赖、程序、执行时机、下游使用者。按实际需要登记 Skill 和工具，允许跨题共用。没有独立接口或 Skill 时写明复用方式。
- **调用与保存**　链接源码、调用文档、最小输入、返回字段、结构化结果与方法版本。标出权限、缺失数据和证据边界。授权数据与凭据不得提交到仓库。
- **验证与交付**　在对应 Issue 记录样例、数据与代码版本、测试、遗留限制和 PR。区分隔离验证、主干合并、正式服务上线及业务验收，分别记录日期与依据。合并不自动认定上线或业务验收。

### 单款竞争画像 v1

CR-06 自动审稿通过后，工厂从已绑定的决策、成交与引用生成六类竞争判断。按项目、版本、SKU、比较组、渠道与周期发布独立图包。适用范围内，单品总览和经营诊断可直接复用。其余题按问题编号取用，原有各题证据与交付要求继续有效。未上线或未获授权时不承诺可查。[交付记录](expert-qa/delivery/CR-06.md#单款竞争画像-v1) · [45 题复用边界](expert-qa/sku-competition-knowledge.md) · [1.3 接口](../apps/gtm-mcp/public-api.md#单款竞争画像) · [任务分流](../tools/openclaw/skills/catforge-expert-routing/SKILL.md)

### 分题经营裁决与独立审查 v1

BA-06 在问题与备选方案通过检查后，调用[分题裁决](../tools/openclaw/manager-answer/question-judgment.mjs)。经营选择及解释使用彼此独立的两份意见和一次裁决。直接比较、事实与文案只作答一次。按同口径[匿名审查](../tools/openclaw/acceptance/question-check.mjs)，与裁决分离。仅限隔离运行，复用已授权图谱与现有模型，无新增线上 Skill 或 MCP 调用。[交付记录](expert-qa/delivery/BA-06.md#分题经营裁决与独立审查-v1) · [#386](https://github.com/zssggle-rgb/catforge/issues/386)。

### 经营问题与备选方案 v1

BA-06 对确认过的问题，用同版经营事实、原始周数据和比较依据准备 `choice-input-v1`，由 `choice-check-v1` 分开核查。仅用于隔离验收。复用 CR-06 的双方依据、CR-07 的观察范围、PS-01 和 CS-01 的经营问题。没有新增运行时 Skill 或 MCP 调用。[调用和边界](../tools/openclaw/acceptance/README.md#经营问题与备选方案) · [交付记录](expert-qa/delivery/BA-06.md#经营问题与备选方案-v1) · [#386](https://github.com/zssggle-rgb/catforge/issues/386)。

### 重要经营事实与反例发现 v1

BA-06 在经营对象和问题范围确认后，按同版诊断读取固定组量价、双方购买依据及授权成员。复用 CR-06、PS-01 的既有资料，供分析前核对。输出内部 `operating-facts-v1` 和独立的 `fact-check-v1`。[调用和范围](../tools/openclaw/acceptance/README.md#事实发现与复算) · [交付记录](expert-qa/delivery/BA-06.md#重要经营事实与反例发现-v1) · [#386](https://github.com/zssggle-rgb/catforge/issues/386)。本步隔离验证，无新增线上 Skill、MCP 或最终判断变更。

### 经营答复独立验收 v1

[离线验收程序及回放步骤](../tools/openclaw/acceptance/README.md)在经营对象和任务确认后，对封存的单品及双品答复执行。可复用同版诊断回执及授权的全组对照，独立复算量价和份额，分开记录事实、范围、反方与行动核查。输出 `business-audit-v1`，留存字段、引用、影响和待核状态。仅在隔离验收调用独立审查，无新增线上 Skill 或 MCP 调用。开发验证见 [#386](https://github.com/zssggle-rgb/catforge/issues/386)。

### 单款多问补品类

MR-05 为首问，附 CI-05，可带独立的 PS-01 保额试算。用户回复品类后继续原问，需要选款时保留各项顺序。试价缺渠道就提示补渠道。[实现前对照](https://github.com/zssggle-rgb/catforge/issues/152#issuecomment-7895366851)、[接续条件](expert-qa/delivery-contract.md)、[私聊和群聊回归](../tools/openclaw/feishu-expert/clarification.test.mjs)。不更改 MCP、Skill 和授权。

### 品牌查询未命中

| 专家问题 | 确认范围 | 调用与验证 |
| --- | --- | --- |
| [CI-01 品牌服务人群](#ci-01) | 按完整登记名查一个授权品类，区分无匹配和无归类 | [条件和反例](expert-qa/delivery/CI-01.md#品牌名和查询条件) |
| [PR-01 品牌产品价值](#pr-01) | 保留指定品牌和价值范围，不能改读品类地图 | [共用错误处理](../tools/openclaw/manager-answer/runtime.mjs) |
| [MR-01 品牌市场地位](#mr-01) | 限品牌地位查询，不改变分母或授权范围 | [固定提示测试](../tools/openclaw/manager-answer/CI-01.test.mjs) |
| MR-02 品牌增长空间 (#160) | 明确增长筛选、原登记市场、指定主品牌与渠道，未命中请核对全名 | [分流测试](../tools/openclaw/manager-answer/study.test.mjs) |
| [BA-01 品牌经营表现](#ba-01) | 核对品类、主品牌全名及原市场，不改变增长分解口径 | [共用澄清](expert-qa/delivery-contract.md#品牌和市场未命中) |
| [BA-02 品牌经营风险](#ba-02) | 核对原品牌和市场，查不到时不发布风险或机会 | [限定视图和错误](../tools/openclaw/manager-answer/brand-lookup.test.mjs) |
| [CR-01 竞争品牌布局](#cr-01) | 区分竞品主品牌未核实、市场名不符和所选组合没有授权成员 | [共用澄清](expert-qa/delivery-contract.md#品牌和市场未命中) |
| [CR-02 竞争品牌策略](#cr-02) | 保留品牌、渠道和周期，无授权成员不推断退出市场 | [单次读取测试](../tools/openclaw/manager-answer/brand-lookup.test.mjs) |

## 经营联合复核

2026-12-22 的 [BA-06 反方复验](expert-qa/delivery/BA-06.md#单款经营前提复验)使用同版完整诊断。CR-05、CR-06、CS-01 和 PS-01 可复用同一判断。仅在原诊断具备授权的 `decision_inputs` 时进入三阶段审查。变更限小奥判断和独立检查，MCP 参数及客户接口不变。已隔离回放九道综合题，分题联调和正式切换未执行。

小奥沿用原有 Skill、工具名、参数和启动方式。已授权的品类图和同版成交资料可用时，按需生成 [CR-05](#cr-05)、[BA-05](#ba-05)、[BA-06](#ba-06)、[PS-01](#ps-01)、[CS-01](#cs-01) 的关联判断。小奥将“只能做一件事，先改卖点、调价还是不动”交给 BA-06，保留原问题，按行动、依据和验证方法展示。建议须满足执行条件，不自动改变价格、投放或在售状态。

2026-12-21 的 [#152 复核记录](https://github.com/zssggle-rgb/catforge/issues/152#issuecomment-7909457551) 对应本地开发。代码 `b87f1640` 在隔离开发机用合成资料通过 99 项，2 项因缺 Node 跳过。本机 Node 的 138 项定向检查和 5 组跨语言合成回执通过。[业务反例](../apps/gtm-mcp/tests/test_business_priority.py)覆盖了缺报、反向变化和原文不符等情形，[选题检查](../tools/openclaw/manager-answer/BA-06.test.mjs)保留渠道及期间限制。真实业务复验、合并与上线另记。

## 调用索引

| 共用入口 | 分流与补问 | 验证方式 |
| --- | --- | --- |
| [MR-02 品牌增长空间](#mr-02) | 指定成交渠道后的市场销额门槛，需与增长筛选的实际金额一致 | [渠道与规模验证](../tools/openclaw/manager-answer/MR-05.test.mjs) |
| [MR-03 市场地图](#mr-03) | 查市场划分、成员与交集，另问产品缺位时先澄清 | [范围对照](expert-qa/delivery-contract.md#市场范围与产品布局) |
| [CR-02 竞争品牌策略](https://github.com/zssggle-rgb/catforge/issues/172) | 核对品牌、窗口和渠道，区分“最近调价情况如何”和“如何调价”。上新或调整卖点同样保留原问 | [对手动作与单品建议](expert-qa/delivery-contract.md#对手动作与单品建议) |
| [PR-02 品牌产品优势与短板](#pr-02) | 补渠道后保留品牌顺序、同档对照与限宽、开门取屉条件。开门角度不计入机型数 | [模拟私聊与群聊](../tools/openclaw/feishu-expert/clarification.test.mjs) |
| [PR-04 产品布局](#pr-04) | “哪些市场已有方案而我方缺位”查产品布局，单独补渠道后沿用原问的周和视图 | [模拟私聊与群聊](../tools/openclaw/feishu-expert/clarification.test.mjs) |

工作台通过已有凭据访问 `/mcp/gtm`，以 `tools/list` 实际返回的工具为准。OpenClaw 可加载对应 Skill 了解何时调用和怎样表达。内部研究程序直接复用同版结构化成果。仅有已有工具的行表示发现了可复用入口，仍按原题验收。

| 编号与 Issue | 领域与层次 | 研究成果 | 批次 | 交付进度 | MCP 工具及类型 | Skill |
| --- | --- | --- | --- | --- | --- | --- |
| [PR-01](https://github.com/zssggle-rgb/catforge/issues/153) | 产品研究 · 品牌 | 品牌价值与产品依据对照表 | 第4批 | [分题开发与待验项](expert-qa/delivery/PR-01.md) | [get_product_value_map](../apps/gtm-mcp/brand-product-value.md) · brand | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/studies/PR-01.md) |
| [PR-02](https://github.com/zssggle-rgb/catforge/issues/154) | 产品研究 · 品牌 | 品牌产品优势与短板 | 第4批 | [具名双方与同档全体](#pr-02) | [get_product_value_map](../apps/gtm-mcp/brand-capability.md) · capabilities | [catforge-product-definition](../tools/openclaw/skills/catforge-product-definition/studies/PR-02.md) |
| [PR-03](https://github.com/zssggle-rgb/catforge/issues/155) | 产品研究 · 品类 | 产品价值地图与去重成交 | 第3批 | [全图及交并核对](#pr-03) | [get_product_value_map](../apps/gtm-mcp/product-value-map.md) | [catforge-market-map 分题](../tools/openclaw/skills/catforge-market-map/studies/PR-03.md) |
| [PR-04](https://github.com/zssggle-rgb/catforge/issues/156) | 产品研究 · 品类 | 产品布局、价值覆盖与空缺 | 第3批 | [分题研究与验收](#pr-04) · [联合回应](expert-qa/delivery/wave-3.md) | [get_consumer_map](../apps/gtm-mcp/product-layout.md) · view=layout，联合问复用 CI-03 | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/studies/PR-04.md) |
| [PR-05](https://github.com/zssggle-rgb/catforge/issues/157) | 产品研究 · SKU | 单款产品定义画像 | 第1批 | [已隔离验证](#pr-05) · [飞书卡片](../tools/openclaw/feishu-expert/README.md) · [简报与交付](expert-qa/wave1-business.md#经理简报的交付与复验) | [get_sku_profile](../apps/gtm-mcp/product-definition.md) · product_definition | [catforge-product-definition](../tools/openclaw/skills/catforge-product-definition/SKILL.md) · [经理简报 1.3](expert-qa/four-brief.md) · [任务分流](expert-qa/task-routing.md) · [冰箱品类图](../apps/gtm-mcp/category-expert.md) · [竞争画像输入](#单款竞争画像-v1) |
| [PR-06](https://github.com/zssggle-rgb/catforge/issues/158) | 产品研究 · SKU | 单款能力与同档基准对照表 | 第2批 · 小奥第2批 | [经营答复独立验收](#经营答复独立验收-v1) · [分题开发回放](#pr-06) | [get_sku_profile](../apps/gtm-mcp/product-benchmark.md) · product_benchmark | [catforge-product-definition](../tools/openclaw/skills/catforge-product-definition/SKILL.md#单款同档能力对照) · [分题](../tools/openclaw/skills/catforge-product-definition/studies/PR-06.md) · [竞争画像输入](#单款竞争画像-v1) |
| [MR-01](https://github.com/zssggle-rgb/catforge/issues/159) | 市场研究 · 品牌 | 品牌市场地位图 | 本轮第4批 | [全图比较开发，待独立复核](#mr-01) | [get_market_size](../apps/gtm-mcp/market-size.md#mr-01-品牌市场地位) · 传 `brand`，默认 `view=size` | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/SKILL.md) |
| [MR-02](https://github.com/zssggle-rgb/catforge/issues/160) | 市场研究 · 品牌 | 品牌增长空间分布表 | 第5批 | [本轮开发与证据](#mr-02) | [get_market_size](../apps/gtm-mcp/market-size.md#同款销额分解与筛选对照) · opportunity | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/studies/MR-02.md) |
| [MR-03](https://github.com/zssggle-rgb/catforge/issues/161) | 市场研究 · 品类 | 品类市场地图 | 第1批 · 小奥第2批 | [分题开发回放](#mr-03) · [成交占比分流](expert-qa/delivery/MR-04.md#点名市场及渠道分母) · [战场分流](expert-qa/delivery/MR-03.md#战场目录与竞争) | [get_market_map](../apps/gtm-mcp/market-map.md) | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/SKILL.md) · [分题](../tools/openclaw/skills/catforge-market-map/studies/MR-03.md) |
| [MR-04](https://github.com/zssggle-rgb/catforge/issues/162) | 市场研究 · 品类 | 市场规模、结构与份额表 | 第2批 | [两期实图已核，入口修订待复核](#mr-04) · [战场分流](expert-qa/delivery/MR-04.md#战场份额与竞争) | [get_market_size](../apps/gtm-mcp/market-size.md) | [catforge-market-map · MR-04](../tools/openclaw/skills/catforge-market-map/studies/MR-04.md) |
| [MR-05](https://github.com/zssggle-rgb/catforge/issues/163) | 市场研究 · SKU | 单款市场位置表 | 本轮第2批 | [两期比较已隔离复核，简称限定渠道另验](#mr-05) | [get_market_map](../apps/gtm-mcp/market-map.md#mr-05-单款市场位置) · position | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/SKILL.md) |
| [MR-06](https://github.com/zssggle-rgb/catforge/issues/164) | 市场研究 · SKU | 单款市场空间情景表 | 本轮第2批 | [同档差距开发，待独立复核](#mr-06) | [get_market_map](../apps/gtm-mcp/market-map.md#mr-06-单款可争取空间) · space | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/SKILL.md) |
| [CI-01](https://github.com/zssggle-rgb/catforge/issues/165) | 消费者洞察 · 品牌 | 品牌服务人群画像 | 第4批 | [隔离验证](expert-qa/CI-01.md) · [小奥分题交付](expert-qa/delivery/CI-01.md) · [目录原名](expert-qa/delivery/CI-01.md#市场原名与人群条件) · [第四批联合](expert-qa/delivery/wave-4.md) | [get_brand_profile](../apps/gtm-mcp/brand-audience.md) · consumer_audience | [catforge-consumer-demand](../tools/openclaw/skills/catforge-consumer-demand/SKILL.md) · [分题规则](../tools/openclaw/skills/catforge-consumer-demand/studies/CI-01.md) |
| [CI-02](https://github.com/zssggle-rgb/catforge/issues/166) | 消费者洞察 · 品牌 | 品牌认知画像 | 待数据 | 待数据 | — | — |
| [CI-03](https://github.com/zssggle-rgb/catforge/issues/167) | 消费者洞察 · 品类 | 消费者洞察地图 | 第3批 | [隔离验证记录](expert-qa/CI-03.md) · [小奥分题交付](expert-qa/delivery/CI-03.md) · [联合回应](expert-qa/delivery/wave-3.md) | [get_consumer_map](../apps/gtm-mcp/consumer-map.md) · demand、demand_coverage | [catforge-consumer-demand](../tools/openclaw/skills/catforge-consumer-demand/SKILL.md) · [分题规则](../tools/openclaw/skills/catforge-consumer-demand/studies/CI-03.md) |
| [CI-04](https://github.com/zssggle-rgb/catforge/issues/168) | 消费者洞察 · SKU | 单款消费者需求画像 | 第1批 | [已隔离验证](#ci-04) · [飞书卡片](../tools/openclaw/feishu-expert/README.md) · [简报与交付](expert-qa/wave1-business.md#经理简报的交付与复验) | [get_sku_profile](../apps/gtm-mcp/consumer-demand.md) · consumer_demand | [catforge-consumer-demand](../tools/openclaw/skills/catforge-consumer-demand/SKILL.md) · [经理简报 1.3](expert-qa/four-brief.md) · [任务分流](expert-qa/task-routing.md) · [冰箱品类图](../apps/gtm-mcp/category-expert.md) · [竞争画像输入](#单款竞争画像-v1) |
| [CI-05](https://github.com/zssggle-rgb/catforge/issues/169) | 消费者洞察 · SKU | 单款消费者购买决策分析 | 第2批 | [原版验证](expert-qa/CI-05.md) · [本轮交付](expert-qa/delivery/CI-05.md) | [get_sku_profile](../apps/gtm-mcp/purchase-decision.md) · purchase_decision | [catforge-consumer-demand](../tools/openclaw/skills/catforge-consumer-demand/SKILL.md) · [分题指引](../tools/openclaw/skills/catforge-consumer-demand/studies/CI-05.md) · [竞争画像输入](#单款竞争画像-v1) |
| [CI-06](https://github.com/zssggle-rgb/catforge/issues/170) | 消费者洞察 · SKU | 单款用户评价分析 | 待数据 | 待数据 | — | — |
| [CR-01](https://github.com/zssggle-rgb/catforge/issues/171) | 竞争对手研究 · 品牌 | 竞争品牌画像 | 第4批 | [本轮交付与待验项](expert-qa/delivery/CR-01.md) | [get_market_size](../apps/gtm-mcp/competitor-profile.md) · competitor_profile | [catforge-competitor-profile](../tools/openclaw/skills/catforge-competitor-profile/studies/CR-01.md) |
| [CR-02](https://github.com/zssggle-rgb/catforge/issues/172) | 竞争对手研究 · 品牌 | 竞争品牌动作与策略研判表 | 第5批 | [三窗量价与观察末周](#cr-02) | [get_market_size](../apps/gtm-mcp/competitor-strategy.md) · competitor_strategy | [catforge-competitor-strategy](../tools/openclaw/skills/catforge-competitor-strategy/studies/CR-02.md) |
| [CR-03](https://github.com/zssggle-rgb/catforge/issues/173) | 竞争对手研究 · 品类 | 品类竞争格局图 | 第3批 | [同版实图已核，入口待复验](#cr-03) | [get_market_size](../apps/gtm-mcp/market-competition.md) · competition | [catforge-market-competition](../tools/openclaw/skills/catforge-market-competition/studies/CR-03.md) |
| [CR-04](https://github.com/zssggle-rgb/catforge/issues/174) | 竞争对手研究 · 品类 | 战场强弱与产品布局对照表 | 第4批 | [全范围对照待独立复核](#cr-04) | [get_product_value_map](../apps/gtm-mcp/battlefield-strength.md) · battlefield_strength | [catforge-battlefield-strength](../tools/openclaw/skills/catforge-battlefield-strength/studies/CR-04.md) |
| [CR-05](https://github.com/zssggle-rgb/catforge/issues/175) | 竞争对手研究 · SKU | 双向竞品关系表 | 第1批 | [七品类统一计算与双端回读](category-brain/cr05-product-board.md) · [独立复核通过，已隔离合入](#cr-05) · [飞书卡片](../tools/openclaw/feishu-expert/README.md) · [简报与交付](expert-qa/wave1-business.md#经理简报的交付与复验) · [经营联合复核](#经营联合复核) | [analyze_new_competitor_impact](../apps/gtm-mcp/competitor-relations.md) · own / competitor | [catforge-competitor-relations](../tools/openclaw/skills/catforge-competitor-relations/SKILL.md) · [经理简报 1.3](expert-qa/four-brief.md) · [任务分流](expert-qa/task-routing.md) · [对外 1.3](../apps/gtm-mcp/public-api.md) · [冰箱品类图](../apps/gtm-mcp/category-expert.md) · [竞争画像输入](#单款竞争画像-v1) |
| [CR-06](https://github.com/zssggle-rgb/catforge/issues/176) | 竞争对手研究 · SKU | 双品比较与单款竞品报告 | 第2批 | [单款竞品自动生成与审稿 v2](expert-qa/delivery/CR-06.md#单款竞品自动生成与审稿-v2) · [单款竞品六章决策报告 v1，七款离线复核](expert-qa/delivery/CR-06.md#单款竞品六章决策报告-v1) · [单款竞品业务报告 v3，独立小结、分段判断与按型号导出，业务待验](expert-qa/delivery/CR-06.md#单款竞品业务报告-v3) · [单款竞品报告 v1，隔离复跑](expert-qa/delivery/CR-06.md#单款竞品报告-v1) · [经营答复独立验收](#经营答复独立验收-v1) · [按双方购买理由复核 v1](expert-qa/delivery/CR-06.md#按双方购买理由复核-v1) · [证据补查与竞品重排对账，隔离验收](expert-qa/delivery/CR-06.md) · [经营取舍 v3，业务待核](expert-qa/delivery/BA-06.md#经营取舍-v3) · [经营问题独立复核 v1，隔离验收](expert-qa/delivery/BA-06.md#经营问题独立复核-v1) · [经营问题候选 v1，隔离验收](expert-qa/delivery/BA-06.md#经营问题候选与比较依据-v1) · [产品价值参与经营判断 v2，业务待核](expert-qa/delivery/BA-06.md#价值参与经营判断-v2) · [价值依据回查 v1，隔离复核](expert-qa/delivery/BA-06.md#价值比较依据回查-v1) · [独立复核通过，已隔离合入](#cr-06) · [飞书卡片](../tools/openclaw/feishu-expert/README.md) · [简报与交付](expert-qa/wave1-business.md#经理简报的交付与复验) | [compare_products](../apps/gtm-mcp/competitive-comparison.md) · competitive_comparison · [analyze_new_competitor_impact](../apps/gtm-mcp/public-api.md#单款竞品报告) · sku_report | [catforge-competitive-comparison](../tools/openclaw/skills/catforge-competitive-comparison/SKILL.md) · [经理简报 1.3](expert-qa/four-brief.md) · [任务分流](expert-qa/task-routing.md) · [对外 1.3](../apps/gtm-mcp/public-api.md) · [冰箱品类图](../apps/gtm-mcp/category-expert.md) · [竞争画像输入](#单款竞争画像-v1) |
| [CR-07](https://github.com/zssggle-rgb/catforge/issues/177) | 竞争对手研究 · SKU | 竞品动态与影响清单 | 第3批 | [经营答复独立验收](#经营答复独立验收-v1) · [独立复核通过，已隔离合入](#cr-07) · [经营简报1.3](expert-qa/operating-brief.md) · [飞书卡片](../tools/openclaw/feishu-expert/README.md) · [简报与交付](expert-qa/wave1-business.md#经理简报的交付与复验) | [analyze_new_competitor_impact](../apps/gtm-mcp/competitor-dynamics.md) · dynamics | [catforge-competitor-dynamics](../tools/openclaw/skills/catforge-competitor-dynamics/SKILL.md) · [任务分流](expert-qa/task-routing.md) · [对外 1.3](../apps/gtm-mcp/public-api.md) · [竞争画像输入](#单款竞争画像-v1) |
| [BA-01](https://github.com/zssggle-rgb/catforge/issues/178) | 经营分析 · 品牌 | 品牌经营表现与增长分解表 | 第5批 | [市场、份额与结构分解 1.0 · 待独立验图](#ba-01) · [联合复盘](expert-qa/delivery/wave-5.md) | [get_market_size](../apps/gtm-mcp/brand-performance.md) · brand_performance | [catforge-business-performance](../tools/openclaw/skills/catforge-business-performance/studies/BA-01.md) |
| [BA-02](https://github.com/zssggle-rgb/catforge/issues/179) | 经营分析 · 品牌 | 品牌经营风险与机会清单 | 第5批 | [持续风险、依赖与承接 1.0 · 待独立验图](#ba-02) · [联合复盘](expert-qa/delivery/wave-5.md) | [get_market_size](../apps/gtm-mcp/brand-risk.md) · brand_risk | [catforge-business-performance](../tools/openclaw/skills/catforge-business-performance/studies/BA-02.md) |
| [BA-03](https://github.com/zssggle-rgb/catforge/issues/180) | 经营分析 · 品类 | 品类经营环境变化报告 | 第5批 | [报送与同款变化 1.0 · 待独立验图](#ba-03) · [联合复盘](expert-qa/delivery/wave-5.md) | [get_market_size](../apps/gtm-mcp/market-environment.md) · environment | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/studies/BA-03.md) |
| [BA-04](https://github.com/zssggle-rgb/catforge/issues/181) | 经营分析 · 品类 | 产品组合增减贡献表 | 第3批 | [经营取舍 v3，业务待核](expert-qa/delivery/BA-06.md#经营取舍-v3) · [经营问题独立复核 v1，隔离验收](expert-qa/delivery/BA-06.md#经营问题独立复核-v1) · [经营问题候选 v1，隔离验收](expert-qa/delivery/BA-06.md#经营问题候选与比较依据-v1) · [组合共同裁决 v1，业务待核](expert-qa/delivery/BA-06.md#产品组合共同裁决-v1) · [共同经营输入 v1，隔离验收](expert-qa/delivery/BA-06.md#共同经营输入与竞争证据-v1) · [本品双向贡献 1.1 · 渠道问法待复核](#ba-04) · [活动名册](expert-qa/delivery/wave-5.md) | [get_market_size](../apps/gtm-mcp/portfolio-performance.md) · portfolio | [catforge-business-performance](../tools/openclaw/skills/catforge-business-performance/studies/BA-04.md) |
| [BA-05](https://github.com/zssggle-rgb/catforge/issues/182) | 经营分析 · SKU | 单品经营表现与渠道价格表 | 第1批 | [经营答复独立验收](#经营答复独立验收-v1) · [冰箱单品复验](#ba-05) · [经营简报1.3](expert-qa/operating-brief.md) · [飞书卡片](../tools/openclaw/feishu-expert/README.md) · [简报与交付](expert-qa/wave1-business.md#经理简报的交付与复验) · [经营联合复核](#经营联合复核) | [analyze_key_product_performance](../apps/gtm-mcp/business-performance.md) · business_performance | [catforge-business-performance](../tools/openclaw/skills/catforge-business-performance/SKILL.md) · [任务分流](expert-qa/task-routing.md) · [对外 1.3](../apps/gtm-mcp/public-api.md) |
| [BA-06](https://github.com/zssggle-rgb/catforge/issues/183) | 经营分析 · SKU | 单品经营诊断 | [分题经营裁决与独立审查 v1](#分题经营裁决与独立审查-v1) · [经营问题与备选方案 v1](#经营问题与备选方案-v1) · [重要经营事实与反例发现 v1](#重要经营事实与反例发现-v1) · [单品经营五问，冰箱九款复验](expert-qa/delivery/BA-06.md#单品经营五问) · [经营取舍 v3，业务待核](expert-qa/delivery/BA-06.md#经营取舍-v3) · [经营问题独立复核 v1，隔离验收](expert-qa/delivery/BA-06.md#经营问题独立复核-v1) · [经营问题候选 v1，隔离验收](expert-qa/delivery/BA-06.md#经营问题候选与比较依据-v1) · [产品价值参与经营判断 v2，业务待核](expert-qa/delivery/BA-06.md#价值参与经营判断-v2) · [价值依据回查 v1，隔离复核](expert-qa/delivery/BA-06.md#价值比较依据回查-v1) · [组合共同裁决 v1，业务待核](expert-qa/delivery/BA-06.md#产品组合共同裁决-v1) · [共同经营输入 v1，隔离验收](expert-qa/delivery/BA-06.md#共同经营输入与竞争证据-v1) · [共同经营决定 v1，旧答复核](expert-qa/delivery/BA-06.md#共同经营决定的组织与检查-v1) · [组合共同事实 v1，隔离验收](expert-qa/delivery/BA-06.md#产品组合共同经营事实-v1) · [经营判断 v9，业务待核](expert-qa/delivery/BA-06.md#经营判断-v9) · [经营趋势与竞争变化 v1，事实隔离验收](expert-qa/delivery/BA-06.md#经营趋势与竞争变化-v1) · [经营决定与核查 v8，业务待核](expert-qa/delivery/BA-06.md#经营决定与核查-v8) · [经营决策 v7，隔离复验](expert-qa/delivery/BA-06.md#经营决策-v7) · [经营优先级 v6，隔离复验](expert-qa/delivery/BA-06.md#经营优先级-v6) · [经营判断 v5，隔离复验](expert-qa/delivery/BA-06.md#经营判断-v5) · [购买理由研究 v1，隔离验收](expert-qa/delivery/BA-06.md#购买理由研究-v1) · [经营判断 v4，隔离复验](expert-qa/delivery/BA-06.md#经营判断-v4) · [双方价值证据 v1，隔离回放](expert-qa/delivery/BA-06.md#双方价值证据) | [经营答复独立验收](#经营答复独立验收-v1) · [量额分解 1.0 · 待独立验图](#ba-06) · [经营联合复核](#经营联合复核) | [analyze_key_product_performance](../apps/gtm-mcp/product-diagnosis.md) · diagnosis | [catforge-business-performance](../tools/openclaw/skills/catforge-business-performance/studies/BA-06.md) · [对外 1.3](../apps/gtm-mcp/public-api.md) · [竞争画像输入](#单款竞争画像-v1) |
| [BA-07](https://github.com/zssggle-rgb/catforge/issues/184) | 经营分析 · SKU | 单品经营动作复盘表 | 待数据 | 待数据 | — | — |
| [PI-01](https://github.com/zssggle-rgb/catforge/issues/185) | 产品创新 | 新品定义书 | 第5批 | [第六批交付与反例](expert-qa/delivery/PI-01.md) · 指定观察周须含年份 · [同题取舍](expert-qa/delivery/wave-6.md) | [get_product_value_map](../apps/gtm-mcp/new-product.md) · new_product | [catforge-product-definition](../tools/openclaw/skills/catforge-product-definition/studies/PI-01.md) · [竞争画像输入](#单款竞争画像-v1) |
| [PI-02](https://github.com/zssggle-rgb/catforge/issues/186) | 产品创新 | 产品迭代方案 | 第5批 | [迭代与成交渠道范围](expert-qa/delivery/PI-02.md) · [同题取舍](expert-qa/delivery/wave-6.md) | [compare_products](../apps/gtm-mcp/iteration-plan.md) · iteration_plan 1.1 | [双品迭代增补](../tools/openclaw/skills/catforge-competitive-comparison/studies/PI-02.md) · [竞争画像输入](#单款竞争画像-v1) |
| [PI-03](https://github.com/zssggle-rgb/catforge/issues/187) | 产品创新 | 产品布局方案 | 第6批 | [分题交付](expert-qa/delivery/PI-03.md) · [同题取舍](expert-qa/delivery/wave-6.md) | [get_market_size](../apps/gtm-mcp/portfolio-plan.md) · portfolio_plan、coverage_review | [catforge-market-map 分题](../tools/openclaw/skills/catforge-market-map/studies/PI-03.md) |
| [PS-01](https://github.com/zssggle-rgb/catforge/issues/188) | 价格策略 | 单品调价建议书 | 本轮第2批 | [经营答复独立验收](#经营答复独立验收-v1) · [保额门槛与撤回条件，待独立复核](#ps-01) · [经营联合复核](#经营联合复核) | [analyze_key_product_performance](../apps/gtm-mcp/price-adjustment.md) · price_adjustment | [catforge-business-performance](../tools/openclaw/skills/catforge-business-performance/studies/PS-01.md) · [竞争画像输入](#单款竞争画像-v1) |
| [PS-02](https://github.com/zssggle-rgb/catforge/issues/189) | 价格策略 | 促销方案 | 第5批 | [授权选款与试算](#ps-02) · [联合复盘](expert-qa/delivery/wave-5.md) | [get_market_size](../apps/gtm-mcp/promotion-plan.md) · promotion_plan | [catforge-business-performance](../tools/openclaw/skills/catforge-business-performance/SKILL.md) |
| [PS-03](https://github.com/zssggle-rgb/catforge/issues/190) | 价格策略 | 价格体系方案 | 第5批 | [冰箱价序与活动试算](#ps-03) · [联合复盘](expert-qa/delivery/wave-5.md) | [get_market_size](../apps/gtm-mcp/pricing-ladder.md) · pricing_ladder | [catforge-market-map](../tools/openclaw/skills/catforge-market-map/studies/PS-03.md) |
| [CS-01](https://github.com/zssggle-rgb/catforge/issues/191) | 传播策略 | 卖点调整方案 | 第3批 | [经营答复独立验收](#经营答复独立验收-v1) · [原研究已隔离合入，小奥第6批待复核](#cs-01) · [同题取舍](expert-qa/delivery/wave-6.md) · [经营联合复核](#经营联合复核) | [get_sku_profile](../apps/gtm-mcp/message-strategy.md) · message_strategy | [catforge-product-definition](../tools/openclaw/skills/catforge-product-definition/SKILL.md) · [分题](../tools/openclaw/skills/catforge-product-definition/studies/CS-01.md) · [竞争画像输入](#单款竞争画像-v1) |
| [CS-02](https://github.com/zssggle-rgb/catforge/issues/192) | 传播策略 | 宣传方案 | 第4批 | [本轮分题交付](#cs-02) · [同题取舍](expert-qa/delivery/wave-6.md) | [get_sku_profile](../apps/gtm-mcp/campaign.md) · campaign_plan 1.0 / 1.1 | [宣传方案 Skill](../tools/openclaw/skills/catforge-product-definition/studies/CS-02.md) · [竞争画像输入](#单款竞争画像-v1) |
| [CS-03](https://github.com/zssggle-rgb/catforge/issues/193) | 传播策略 | 分客群、分场景的内容脚本与文案 | 第5批 | [经营答复独立验收](#经营答复独立验收-v1) · [本轮分题交付](#cs-03) · [同题取舍](expert-qa/delivery/wave-6.md) | [get_sku_profile](../apps/gtm-mcp/content-script.md) · content_script 1.1 | [脚本 Skill](../tools/openclaw/skills/catforge-product-definition/studies/CS-03.md) · [竞争画像输入](#单款竞争画像-v1) |
| [EV-01](https://github.com/zssggle-rgb/catforge/issues/194) | 经营效果验证 | 原定目标与实际结果对照 | 待数据 | 待数据 | — | — |
| [EV-02](https://github.com/zssggle-rgb/catforge/issues/195) | 经营效果验证 | 逐项动作效果复盘 | 待数据 | 待数据 | — | — |
| [EV-03](https://github.com/zssggle-rgb/catforge/issues/196) | 经营效果验证 | 其他产品、产品组合及品牌整体影响分析 | 待数据 | 待数据 | — | — |
| [EV-04](https://github.com/zssggle-rgb/catforge/issues/197) | 经营效果验证 | 继续、调整或停止的建议及依据 | 待数据 | 待数据 | — | — |

### 新品的目标人群和产品线分工

[共用入口](../tools/openclaw/manager-answer/study.mjs)对“定义一款新冰箱，面向哪些人”优先核对 PI-01 的目标客群。单问某品牌现有产品服务谁沿用 CI-01。“哪些型号负责主销、升级或补位，哪些应当合并或退出”结合战场和价位提出时，由 PI-03 核实本品组合。查询竞争品牌的主销档位沿用 CR-01。另问品牌现状或对手时保留两项意图，先明确本次要核对的研究。分题须已安装且能按完整原问核对范围。

### 价格体系与相邻型号的价值

PS-03（#190）核对同周的价序。“价格关系怎么定”问的是各档关系，“相邻型号多提供什么价值才值得拉开价差”问的是加价依据。前者要区分 PS-01 单款试价，后者要区分 PR-01 品牌价值和 PR-03 品类价值地图。明确询问跨渠道价序时需要两个渠道和基准方向。渠道、品牌、业务周及活动授权由 PS-03 原问校验。另问单款调价或单独索要价值地图时继续分题。

### 产品价值与市场份额查询范围

| 共用入口 | 研究范围 | 验证方式 |
| --- | --- | --- |
| [PR-01 品牌产品价值](#pr-01) | 研究指定品牌的跨款支撑，保留品牌和价值编码 | [品牌与品类分流](expert-qa/delivery-contract.md#品牌与品类分流) |
| [PR-03 产品价值地图](#pr-03) | 研究品类供给与覆盖生意，保留目录原名和查询周期 | [原问及冲突用例](../tools/openclaw/manager-answer/study.test.mjs) |
| [MR-01 品牌市场地位](#mr-01) | 查看指定品牌在整个品类的份额和排名，保留所选渠道 | [品牌与品类分流](expert-qa/delivery-contract.md#品牌与品类分流) |
| [CI-03 消费者洞察地图](#ci-03) | 按客群、场景或关注点比较关联成交，同一需求口径分渠道列示 | [维度排名与品牌排名](expert-qa/delivery/CI-03.md#维度排名与品牌排名) |
| [BA-01 品牌增长来源](#ba-01) | 核实指定品牌、市场与渠道后判断增长来自哪里，独立的市场规模问题另行确认 | [增长来源与规模](expert-qa/delivery-contract.md#品牌增长来源与市场规模) |
| [MR-04 市场容量与份额](#mr-04) | 按品牌或细分市场查看构成，使用同一范围分母 | [品牌与市场对照](../tools/openclaw/manager-answer/study.test.mjs) |

### 竞争品牌布局与品类范围

| 共用入口 | 研究范围 | 验证方式 |
| --- | --- | --- |
| [CR-01 竞争品牌画像](#cr-01) | 仅在能够完整解释指定品牌的布局时保留原渠道与周期 | [分流规则](expert-qa/delivery-contract.md#竞争品牌布局与品类范围) |
| [MR-03 市场地图](#mr-03) | 查品类战场与目录成员，登记市场名不作品牌请求 | [市场名称用例](../tools/openclaw/manager-answer/study.test.mjs) |
| [CR-04 战场强弱](#cr-04) | 在同一战场内比较双方。另问成员或品牌地位时分开确认 | [强弱判断与目录](expert-qa/delivery-contract.md#战场强弱与目录) |
| [PR-04 产品布局](#pr-04) | 我方覆盖需确认渠道，不接受被拒的竞争品牌条件 | [我方与对手对照](../tools/openclaw/manager-answer/study.test.mjs) |
| [BA-03 经营环境变化](#ba-03) | 指定战场和“只看平台电商”时保留市场、编号、渠道和周窗。另问成员组成需确认 | [与市场地图的分工](expert-qa/delivery-contract.md#指定战场看经营变化) |

## PR-05

- **[冰箱品类图接入](../apps/gtm-mcp/category-expert.md)**　按本版卖点原文核对产品主张，单列所在市场、主打及可选主题。版本和独立验收见 [#336](https://github.com/zssggle-rgb/catforge/issues/336)。

- **任务与交付**　[#248](https://github.com/zssggle-rgb/catforge/issues/248) · [PR #249](https://github.com/zssggle-rgb/catforge/pull/249) 复用[任务与选款程序](../tools/openclaw/manager-answer/task.mjs)和[分流 Skill](../tools/openclaw/skills/catforge-expert-routing/SKILL.md)。单款配置、价值与宣传边界。不能代替竞品清单和需求研究。沿用简报 1.3，[隔离验收](expert-qa/task-routing.md)与上线分开。

- **[经理简报 1.3](expert-qa/four-brief.md)**　按原图核心组组织卖点、技术及标称条件。关心单项承诺时先核对资料冲突。复用该题 Skill 与 MCP 原视图，附加 `compact=true,plan=true,prompt`，按需读取 `record`。仅在冰箱隔离环境回放。

- **[竞争场景简报](expert-qa/wave1-business.md)**　附加 `compact=true`。按品牌和完整型号展示厂家定位、核心主张和相连卖点。缺分组时回到有来源的原文。仅冰箱隔离验证。 [飞书小奥](../tools/openclaw/feishu-expert/README.md)通过本轮简报生成卡片，按发言人保留短期追问。原题的图包、分析标识及重读方式不变。

**单款产品定义画像**　[单题验收与 PR](https://github.com/zssggle-rgb/catforge/issues/157) · [接口与样例](../apps/gtm-mcp/product-definition.md) · [报告程序](../apps/gtm-mcp/src/catforge_gtm/profile.py) · [测试](../apps/gtm-mcp/tests/test_profile.py)

- **来源与方法**　按需读取 T2 厂家定位、本款价值分组、卖点、原文及直接相连的配置。[read_product_definitions](../apps/gtm-mcp/src/catforge_gtm/definition.py) 支持单款及同版批量。程序保留分组和资料差异，Skill 指导选工具和表达。标称效果不能代替实测或顾客评价。
- **调用与复用**　`get_sku_profile` 传 `{"sku":"A","profile_type":"product_definition"}`。按项目、实例、来源、品类、SKU、数据版本和方法版本保存 `structuredContent.definition`（ProductDefinition 1.0）。供 PR-06、CI-05、CR-06、PR-03、CS-01 使用。
- **交付**　2026-12-19 已在隔离环境验证三款授权冰箱的 MCP、追问与程序重读。[PR #198](https://github.com/zssggle-rgb/catforge/pull/198) 已合入主干，尚未发布或在 OpenClaw 实机验证。详见单题验收。

## PR-06

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

**单款能力与同档基准对照表**　[问题范围](https://github.com/zssggle-rgb/catforge/issues/158) · [接口与样例](../apps/gtm-mcp/product-benchmark.md) · [冰箱隔离验收](expert-qa/PR-06.md)

- **来源与方法**　按需以 MR-03 确定冰箱基础市场、同渠道同周价格档和授权参考组。用 T2 字典与 PR-05 核对登记配置及产品主张，复用 T8 对同一安装条件的厂家原文判定。Skill 指导型号消歧、阈值选择、比较口径与补证顺序。
- **调用与复用**　`get_sku_profile` 使用 `profile_type=product_benchmark`，传入授权 SKU 和 MR-03 渠道。保存 `structuredContent.benchmark`（ProductBenchmark 1.0）。[read_product_benchmarks](../apps/gtm-mcp/src/catforge_gtm/benchmark.py) 同版批量读取，供 PR-02 汇总可比能力、PI-02 回查短板前提。调用方按授权保存，键包含项目、品类、数据、方法、渠道、条件和 SKU。
- **交付边界**　程序、MCP 和 Skill 随单题 PR 提交。按已知参考款的同条件证据比较，报告参与数、缺档及不可比项。体验、能效标准和登记单位缺口留待补证。OpenClaw 实机及业务验收待验证。
- **小奥交付**　[验收记录](expert-qa/delivery/PR-06.md) · [分题入口](../tools/openclaw/manager-answer/studies/PR-06.mjs)。复用完整 MR-03 和 PR-05 1.0。按请求返回同市场分档清单、逐条件门槛与多数敏感性。缺整张价带表单列 NoBandTable，只有明确要求的本款条件另取证，无同档名单或相对结论，不能直接供 PR-02、PI-02 比较。

## CI-01

[第四批联合研究](expert-qa/delivery/wave-4.md)沿用 CI-01 入口。显式 `joint=true` 时由 [BrandJoint 1.0](../apps/gtm-mcp/src/catforge_gtm/brand_joint.py)在分页前对照 PR-01 原栏、MR-01 份额和 MR-02 候选，点名对手才查 CR-01 及同场地位。核证后按 [分题 Skill](../tools/openclaw/skills/catforge-consumer-demand/studies/CI-01.md)呈现。

[品牌确认](expert-qa/delivery/CI-01.md#品牌名和查询条件)区分登记品牌和范围限制。未能确认时不进入 Skill 选句。

**品牌服务人群画像**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/165) · [程序和 MCP](../apps/gtm-mcp/brand-audience.md) · [隔离回放](expert-qa/CI-01.md)

[相邻问题分流](expert-qa/delivery/CI-01.md#市场原名与人群条件)仅在识别意图时忽略完整市场名称。名称外的人群条件、渠道与角色照原问核验。

- **来源与方法**　按同版授权目录的品类和登记品牌选款。批量复用 CI-04 的同题客群、任务及直接关联的关注点，按通用编码和 SKU 分别去重，保留本款未映射的人群。目录本品标记沿用原授权。
- **调用与复用**　`get_brand_profile` 传 `{"brand":"登记品牌","category_code":"REFRIGERATOR"}`，读取 `structuredContent.brand_audience`。按版本分页合并明细，与 `read_brand_audience` 或对应 CLI 生成的 BrandAudience 1.0 对齐。用同版 `get_sku_profile` 的 `consumer_demand` 回查具体人群及任务依据。
- **小奥交付**　[分题模块](../tools/openclaw/manager-answer/studies/CI-01.mjs)按原问限定品牌、品类和点名客群。[研究程序](../apps/gtm-mcp/src/catforge_gtm/brand_audience.py)查询时在分页前生成 CoverageComparison 1.1，分别核对可归类与全量分母、移去支持款后的覆盖、未归类款改写排序的可能及两组共同需求。[MCP 呈现层](../apps/gtm-mcp/src/catforge_gtm/brand_report.py)按同题引文提供代表款、交集、反例和追问。逐款明细按原版本翻页。[验证与边界](expert-qa/delivery/CI-01.md)。
- **交付边界**　冰箱品类隔离验证；产品覆盖记录可供人群和需求定位讨论，真实购买者结构及跨品类差异待对应资料。独立评审、部署与业务验收分别登记。

## CI-03

联合问在授权全品类和正式周表可用时调用 [demand_coverage](../apps/gtm-mcp/src/catforge_gtm/demand_coverage.py)。CoveragePage 1.0 返回同题客群与场景、各渠道去重成交、PR-04 双方回应和分档核查。由原 Skill 选择同题例证和原答。缺同版价带时撤回同档判断。见[联合交付与待验项](expert-qa/delivery/wave-3.md)。

**消费者洞察地图**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/167) · [调用说明](../apps/gtm-mcp/consumer-map.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/consumer_map.py) · [隔离回放](expert-qa/CI-03.md)

- **来源与方法**　以 MR-04 当前授权周表与全品类成员为基准。复用 CI-04 同题的客群、场景、任务、关注点及本款产品回应。按通用任务或同题通用关注点分组，保留关联、交集与缺失状态。按渠道、周和 SKU 去重对账。
- **调用与复用**　`get_consumer_map` 传 `{"category_code":"REFRIGERATOR"}`。保存 `structuredContent.consumer_map` 的同版完整页，或用 `read_consumer_map` 直接生成 ConsumerMap 1.0，供 PR-04、BA-03 和 PI-01 按成员与证据回查。
- **小奥分题交付**　[分题入口](../tools/openclaw/manager-answer/studies/CI-03.mjs)按品类、周窗、指定组及同题条件调用 demand 视图。[研究程序](../apps/gtm-mcp/src/catforge_gtm/consumer_insights.py)在分页前生成 DemandInsights 1.1，保留五维目录、适用客群、同题例证、分渠道量额排序、重复及新增覆盖。需求组与指定的客群、场景、关注点单维排名分开。与 PR-03 按同版 SKU、题节点及回应核对，交并成交使用 MR-04 同周事实。见[验证边界](expert-qa/delivery/CI-03.md)。
- **范围**　冰箱全品类隔离验证。分组覆盖对应的是关联机型及观察成交，实际偏好和购买动因需要消费者证据。

## BA-03

[第五批环境对照](expert-qa/delivery/wave-5.md)逐渠道绑定同期完整市场的齐报名单、量额与证据。缺独立原件时不计环境研究通过。

**品类经营环境变化报告**　[问题与 PR](https://github.com/zssggle-rgb/catforge/issues/180) · [调用说明](../apps/gtm-mcp/market-environment.md) · [研究程序](../apps/gtm-mcp/src/catforge_gtm/market_environment.py) · [冰箱回放](expert-qa/BA-03.md)

- **程序与时机**　MR-04 同版市场和周表、CI-03 需求关联及 CR-03 战场结果可用后，按提问范围在[研究层](../apps/gtm-mcp/src/catforge_gtm/environment_changes.py)分渠道核观察和齐报同款量额、五类报送、各组增减额与占比。另查本品和完整对手账目、集中度与头部信号、末周和共同名单。
- **调用与复用**　原问传 `get_market_size(category_code="REFRIGERATOR",view="environment",weeks=4)`。沿用 Environment 1.0 与分页 `shifts`，新增 `change_version=1.0` 的全范围 `changes` 与 `reviews`。BA-02 可结合 BA-01 用同版同周同渠道及成员证据复核。[分题程序](../tools/openclaw/manager-answer/studies/BA-03.mjs)与 [Skill](../tools/openclaw/skills/catforge-market-map/studies/BA-03.md)只选原发现和原答。
- **交付边界**　[本轮交付记录](expert-qa/delivery/BA-03.md)区分历史冰箱回放与合成检验。当前归属回看不能证明进退场、偏好改变或竞争因果。渠道、交叠分组不相加。待独立同版验图、正式发布与业务验收。

## CI-04

- **[冰箱品类图接入](../apps/gtm-mcp/category-expert.md)**　以同一选购问题的客群、场景、任务和直接卖点为依据。厂家重点与真实购买动机分开。版本和独立验收见 [#336](https://github.com/zssggle-rgb/catforge/issues/336)。

- **任务与交付**　[#248](https://github.com/zssggle-rgb/catforge/issues/248) · [PR #249](https://github.com/zssggle-rgb/catforge/pull/249) 复用[任务与选款程序](../tools/openclaw/manager-answer/task.mjs)和[分流 Skill](../tools/openclaw/skills/catforge-expert-routing/SKILL.md)。只回答目标人群及需求，保留图谱未覆盖和缺少实际购买证据的说明。沿用简报 1.3，[隔离验收](expert-qa/task-routing.md)与上线分开。

- **[经理简报 1.3](expert-qa/four-brief.md)**　在同题同标准下绑定客群、已有场景及产品回应。没有选购问题时不从厂家卖点补造人群。复用该题 Skill 与 MCP 原视图，附加 `compact=true,plan=true,prompt`，按需读取 `record`。仅在冰箱隔离环境回放。

- **[竞争场景简报](expert-qa/wave1-business.md)**　附加 `compact=true`。沿同题取人群、场景、任务、关注点与本款回应，区分资料不足与选型失败。仅冰箱隔离验证。 [飞书小奥](../tools/openclaw/feishu-expert/README.md)通过本轮简报生成卡片，按发言人保留短期追问。原题的图包、分析标识及重读方式不变。

**单款消费者需求画像**　[单题验收与 PR](https://github.com/zssggle-rgb/catforge/issues/168) · [接口与样例](../apps/gtm-mcp/consumer-demand.md) · [报告程序](../apps/gtm-mcp/src/catforge_gtm/demand_report.py) · [测试](../apps/gtm-mcp/tests/test_demand.py)

- **来源与方法**　按需读取 T2 的厂家目标人群、本款选购问题及直接关联的场景、任务、选择标准、产品回应和原文。[read_consumer_demands](../apps/gtm-mcp/src/catforge_gtm/demand.py) 支持同版批量查询。程序保留缺失关系，Skill 指导选用和解读。购买动因、真实买家构成和用户评价需另查。
- **调用与复用**　`get_sku_profile` 传 `{"sku":"A","profile_type":"consumer_demand"}`。保存 `structuredContent.demand`（ConsumerDemand 1.0）。与 PR-05 同版按 SKU 和节点对照，供 CI-05、CR-06、CI-03、CS-01、CI-01、PI-02、CI-06 使用。
- **交付**　2026-12-19 [PR #200](https://github.com/zssggle-rgb/catforge/pull/200) 已合入主干。隔离回放四款冰箱的 35 个选购问题及 40 条直接回应。保留场景和任务缺口，单独展示选择标准明列但未归入通用标签的客群。未上线，待 OpenClaw 实机验证。

## CI-05

**单款消费者购买决策分析**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/169) · [接口](../apps/gtm-mcp/purchase-decision.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/purchase_decision.py) · [隔离回放](expert-qa/CI-05.md)

- **来源与方法**　按本款同版读取 CI-04 和 PR-05。用图谱的核心及重点比较角色组织待核的入选条件与比较因素。按本款节点追溯对应的卖点和配置。已发布且授权的原评购买理由及具名选择另取，沿用 T7/T8 的观察契约。
- **调用与复用**　`get_sku_profile` 传 `{"sku":"A","profile_type":"purchase_decision"}`。记录 `structuredContent.purchase_decision`（PurchaseDecision 1.0），保存快照、上游方法版本、因素和证据。可供新产品定义、产品迭代和调研设计补充使用。
- **本轮交付**　[分题入口](../tools/openclaw/manager-answer/studies/CI-05.mjs)按单款原问选同题任务、入选条件、取舍或已核原话。查询时[呈现程序](../apps/gtm-mcp/src/catforge_gtm/purchase_decision_report.py)给出条件限制、独立正反事件、选择方向和缺口。[回执核对](../tools/openclaw/manager-answer/studies/CI-05-verify.mjs)检查授权主体、证据路径、三条追问及分析编号。分题 Skill 只选择已核补充、建议与首问。本轮按[验收记录](expert-qa/delivery/CI-05.md)另计。
- **交付边界**　冰箱隔离验证覆盖不同角色及弱资料案例。快照缺少可核验的买家原评及明确选择记录，实际购买理由、取舍和支付意愿待补证。独立评审、部署与业务验收分别登记。

## CR-02

**竞争品牌动作与策略研判表**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/172) · [调用](../apps/gtm-mcp/competitor-strategy.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/competitor_strategy.py) · [隔离验收](expert-qa/CR-02.md)

- **观察范围**　[已验三窗分解](https://github.com/zssggle-rgb/catforge/pull/311#issuecomment-7895065173)只用一个末周。指定周与最新业务周并列时先确认，窗长独立保留。登记市场名称原样传入，成交渠道只从名称外提取，缺省时分渠道核对。
- **来源与时机**　用 CR-01 同版冰箱品牌画像选择市场和机型，CR-07 读取同条件采价与同源文案变化，另取已登记上线周。成交按同渠道比较三个窗口均报齐量额的同一组机型。
- **调用与复用**　`get_market_size` 传 `{"category_code":"REFRIGERATOR","brand":"登记主品牌","view":"competitor_strategy","weeks":4}`。保存 `StrategyData 1.0` 和三个周窗、条件、动作证据及同成员分母。实际策略和配置历史作为待核项。
- **本轮交付**　[三窗复核](../apps/gtm-mcp/src/catforge_gtm/strategy_checks.py)按品牌、观察周及渠道生成 `strategy_checks 1.1`，保留全样本和同款、前期权重价格项、销量结构项、大盘方向、移除并列首款、动作去重与时间边界。[分题入口](../tools/openclaw/manager-answer/studies/CR-02.mjs)和[补充 Skill](../tools/openclaw/skills/catforge-competitor-strategy/studies/CR-02.md)保留完整品牌与门型，区分既往变化、单类机型限定与调整建议，固定反例与原答。
- **验收**　[本轮记录](expert-qa/delivery/CR-02.md)区分合成样本和待验实图。登记、采价和文案不能确认策略意图、权益或配置改版。旧版 [PR #236 · 8/10](https://github.com/zssggle-rgb/catforge/pull/236#issuecomment-7870377865) 已隔离合入 `ef922bc5fb7d`。

## CR-01

**竞争品牌画像**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/171) · [调用](../apps/gtm-mcp/competitor-profile.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/competitor_profile.py) · [隔离回放](expert-qa/CR-01.md)

- **来源与时机**　按登记主品牌复用 PR-03 产品价值、CI-01 的本款直接人群证据、MR-04 周成交。先核授权品牌和机型，再按基础市场与当前价带、观察渠道计算。列出系列未知和人群证据缺项。
- **调用与复用**　现有工具传 `{"category_code":"REFRIGERATOR","brand":"登记主品牌","view":"competitor_profile"}`。保存 `CompetitorProfile 1.0` 和同版机型、图入口、证据与渠道窗口，CR-02 读取品牌基线及成对比较范围。
- **交付**　冰箱 362 款授权底册，三种规模的品牌各自核对机型、人群、价值、基础市场与价位。实机和业务验收分别确认。
- **独立复核**　[PR #223 · 9/10](https://github.com/zssggle-rgb/catforge/pull/223#issuecomment-7869942084)，隔离合入 `b4900a626569`。
- **本轮交付**　[rank_brand_layouts](../apps/gtm-mcp/src/catforge_gtm/competitor_layout.py) 按查询窗口取同版 MR-04 机型周、PR-03 厂家引文和 CI-01 客群问题。原画像仍为 1.0，CR-01 报告新增布局分析 1.1。按渠道复核价带和战场的前两位、覆盖、关联销额和逐一移去品牌或首档主力款的变化。[分题入口](../tools/openclaw/manager-answer/studies/CR-01.mjs) 核验单一品牌、渠道、市场和业务周，活动期和单款指代需先澄清，保留 PR-04 无品牌布局的补渠道流程。[Skill](../tools/openclaw/skills/catforge-competitor-profile/studies/CR-01.md) 选择代表款、移除检验或系列原答。无档不推价位，战场可交叠。实图和相邻题联装见[验收记录](expert-qa/delivery/CR-01.md)。

## CR-06

- **[单款竞品自动生成与审稿 v2](expert-qa/delivery/CR-06.md#单款竞品自动生成与审稿-v2)**　工厂按授权 SKU 从品类包或完整 MCP 数据中取得对手、厂家原句、规格和成交，生成竞争判断与六章正文。逐款完成业务审稿、退回改写及终审，未通过的机型不交付。沿用原比较 Skill 和 MCP 1.3。未发布。

- **[单款竞品业务报告 v2](expert-qa/delivery/CR-06.md#单款竞品业务报告-v2)**　使用授权单品购买理由、厂家引文、CR-05 排名与 CR-07 同渠道成交。在工厂按比较组生成并复核产品判断，MCP 1.3 的 analyze_new_competitor_impact / sku_report 按查询合成八章和 sku-business-v2。复用原比较 Skill。油烟机 24 款、25 组隔离回放，未发布。

- **[单款竞品报告 v1](expert-qa/delivery/CR-06.md#单款竞品报告-v1)**　结合 CR-05、CR-07 与 BA-06 同门核对，按指定竞品或授权跟踪榜，在 MCP 1.3 查询时计算双向覆盖、卖点去重、固定样本及行动建议。见[调用示例](../apps/gtm-mcp/public-api.md#单款竞品报告)。七品类离线复跑，未发布。

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

- **[共同选择标准补查](expert-qa/delivery/CR-06.md)**　[#360](https://github.com/zssggle-rgb/catforge/issues/360) 仅供工厂隔离复核。首位方向缺严格比较路径时，按同战场和同选择标准对照双方有效原文。保留两侧范围，不改变原有竞品排序或专家调用。

- **[冰箱品类图接入](../apps/gtm-mcp/category-expert.md)**　由授权双方完整型号查询跟踪方向和逐项引文，指定比较不自动扩充主榜。版本和独立验收见 [#336](https://github.com/zssggle-rgb/catforge/issues/336)。

[#334](https://github.com/zssggle-rgb/catforge/issues/334) 对外 1.3 候选版在调用时复用本题程序，保留小奥 Skill。展示各共同选购问题、厂家回应及分渠道价差，分列当期和固定样本。[简报与全文契约](../apps/gtm-mcp/public-api.md)，验收限定冰箱，尚未切换公网。

- **任务与交付**　[#248](https://github.com/zssggle-rgb/catforge/issues/248) · [PR #249](https://github.com/zssggle-rgb/catforge/pull/249) 复用[任务与选款程序](../tools/openclaw/manager-answer/task.mjs)和[分流 Skill](../tools/openclaw/skills/catforge-expert-routing/SKILL.md)。两款分别选定。机身与柜位、方向、单位和阈值逐项核对。选购及成交合问必须同时保留。沿用简报 1.3，[隔离验收](expert-qa/task-routing.md)与上线分开。

- **[经理简报 1.3](expert-qa/four-brief.md)**　按同一测量方向和选择条件对齐两款，复用同周成交事实，区分当期观察范围和跨期固定样本。复用该题 Skill 与 MCP 原视图，附加 `compact=true,plan=true,prompt`，按需读取 `record`。仅在冰箱隔离环境回放。

- **[竞争场景简报](expert-qa/wave1-business.md)**　附加 `compact=true`。同渠道分列两款近期与长期量价、我品减竞品价差、共同选购问题及双方回应。仅冰箱隔离验证。 [飞书小奥](../tools/openclaw/feishu-expert/README.md)通过本轮简报生成卡片，按发言人保留短期追问。原题的图包、分析标识及重读方式不变。

**双品比较报告**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/176) · [调用说明](../apps/gtm-mcp/competitive-comparison.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/competitive_comparison.py) · [隔离回放](expert-qa/CR-06.md)

- **来源与时机**　指定准确的两款型号后，T8 配对共同关注点，CI-04 保留原题及回应，PR-05 读取产品价值与配置，BA-05 同窗口成交。两款属于同一基础市场时可在 MR-04 授权分母内比较近四周观察份额。
- **调用与复用**　`compare_products` 传 `{"own":"A","competitor":"X","view":"competitive_comparison"}`。保存 `CompetitiveComparison 1.0`、版本、渠道和窗口，PI-02 使用原题和回应，PS-01 使用同周窗量额、价格和可比份额。
- **交付**　冰箱五款、三组对照已回放，覆盖共同市场、不同市场和补充本品缺周。实际体验待 VOC，业务验收待登记。
- **独立复核**　[PR #217 · 9/10](https://github.com/zssggle-rgb/catforge/pull/217#issuecomment-7869514738)，隔离合入 `4b93eb809179`。

## CR-07

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

[#334](https://github.com/zssggle-rgb/catforge/issues/334) 对外 1.3 候选版在调用时复用本题程序，保留小奥 Skill。按具体竞品、我品和渠道复查连续压力，未报不当作未触发。[简报与全文契约](../apps/gtm-mcp/public-api.md)，验收限定冰箱，尚未切换公网。

- **任务与交付**　[#248](https://github.com/zssggle-rgb/catforge/issues/248) · [PR #249](https://github.com/zssggle-rgb/catforge/pull/249) 复用[任务与选款程序](../tools/openclaw/manager-answer/task.mjs)和[分流 Skill](../tools/openclaw/skills/catforge-expert-routing/SKILL.md)。动态压力与跟价保留指定我品集合，按渠道检验，缺对照不认定转单。沿用简报 1.3，[隔离验收](expert-qa/task-routing.md)与上线分开。

- [经营简报 1.3](expert-qa/operating-brief.md)　受限同版竞品和我品。按需以 focus=impact 或 prices 读取经营研究，复用 CR-05、周成交与固定样本、采价及两版资料。Skill 选核查顺序，后续问答复用结构化对照。只在冰箱隔离验收，不推断转单。

- **[竞争场景简报](expert-qa/wave1-business.md)**　附加 `compact=true`。分开三周压力信号、固定八周可比份额与末周恢复。简称多解分款观察，不合计销量。仅冰箱隔离验证。 [飞书小奥](../tools/openclaw/feishu-expert/README.md)通过本轮简报生成卡片，按发言人保留短期追问。原题的图包、分析标识及重读方式不变。

**竞品动态与影响清单**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/177) · [调用说明](../apps/gtm-mcp/competitor-dynamics.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/competitor_dynamics.py) · [隔离验收](expert-qa/CR-07.md)

- **来源与时机**　CR-05 反查定位相关我品，使用 BA-05/T8 的同渠道同周实际成交比较。连续三周价差和量差同向时标观察，另核三周同成员销量份额变化和同条件采价。动作记录及销量变化各自取证。
- **调用与复用**　`analyze_new_competitor_impact` 传 `{"competitor":"X","view":"dynamics"}`。调用方保存 `DynamicsData 1.0` 与关系来源、周窗、原价和原数量依据，给 BA-06、CR-02 同版复查。
- **交付**　冰箱回放三款竞品及两款我品。观察到连续压力信号及同条件报价差，厂家资料变更仍需成对同源记录。业务验收待登记。
- **独立复核**　[PR #219 · 8/10](https://github.com/zssggle-rgb/catforge/pull/219#issuecomment-7869183656)，隔离合入 `98c4f55fb725`。

## CR-04

**战场强弱与产品布局对照表**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/174) · [调用说明](../apps/gtm-mcp/battlefield-strength.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/battlefield_strength.py) · [隔离验收](expert-qa/CR-04.md)

- **来源与时机**　CR-03 提供战场成员与同渠道竞争基线，PR-03 给同版价值及原文方案，沿 MR-04 划分观察期成交价带。按发布的机型角色区分我品和竞品，方案需与同款战场题有直接联系。
- **调用与复用**　`get_product_value_map` 传 `{"category_code":"REFRIGERATOR","view":"battlefield_strength"}`，按版本翻页或选战场及渠道。保存 `StrengthMap 1.0`，PI-01、PI-03 复用同场、同价带成员、价值覆盖及候选方案。
- **本轮交付**　[全范围复核](../apps/gtm-mcp/src/catforge_gtm/strength_review.py)在筛选后、明细分页前生成 `position_review 1.1`。按渠道保留未分档分母、相邻反向、门槛变化、同一组我品和同题方案引文。[分题入口](../tools/openclaw/manager-answer/studies/CR-04.mjs)和[补充 Skill](../tools/openclaw/skills/catforge-battlefield-strength/studies/CR-04.md)保留基线、反例和原答。指定档位先澄清，点名品牌的同档或同价带产品比较交 PR-02。无正式价带只报覆盖，缺同条件实测不能判性能领先。
- **验收**　[本轮记录](expert-qa/delivery/CR-04.md)区分合成样本、待核实图与业务验收。旧版 [PR #225 · 9/10](https://github.com/zssggle-rgb/catforge/pull/225#issuecomment-7870172155) 已隔离合入 `04c327dbeb67`。

## CR-03

**品类竞争格局图**　[单题 Issue](https://github.com/zssggle-rgb/catforge/issues/173) · [接口与样例](../apps/gtm-mcp/market-competition.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/market_competition.py) · [隔离验收](expert-qa/CR-03.md)

- **来源与时机**　MR-04 的授权战场成员与同版正式周成交可用后，按战场和渠道计算量额、销额领先、集中度和接近品牌。同一批完备机型用于两期对照，分别保留当前全覆盖内观察与可比子样本。Skill 指导通过市场、战场和渠道定位，并按覆盖讲清变化。
- **调用与复用**　现有工具传 `{"category_code":"REFRIGERATOR","view":"competition"}`，固定版本与渠道分页。`CompetitionData 1.1` 在切页前按渠道对照全部战场，保留 `roster`、`channel_extremes`、观察品牌量额与两窗同款 `matched`。CR-04、BA-03 可按同一市场、战场、渠道、周窗和证据摘要复用 `current` 与 `comparable`。
- **本轮交付**　[分题入口](../tools/openclaw/manager-answer/studies/CR-03.mjs)与[回执核验](../tools/openclaw/manager-answer/studies/CR-03-verify.mjs)校对成员交集、未取整销额 HHI 两端、冠亚差和接近名单。原发现及追问沿用共用 PICK。覆盖变化、缺报和方向相反要明示。见[验收说明](expert-qa/delivery/CR-03.md)，[实图与原问已核](https://github.com/zssggle-rgb/catforge/pull/279#issuecomment-7892820050)，[相邻入口](expert-qa/delivery/CR-03.md#相邻入口复验)待复验。
- **历史验收**　[PR #211 · 9/10](https://github.com/zssggle-rgb/catforge/pull/211#issuecomment-7868765282) 的 1.0 版已隔离合入 `a276bc3fb647`，对账冰箱 362 款、20 场、两个观察渠道。旧版仅按当页读原发现。上线及业务验收待登记。

## MR-03

[跨品类隔离验证 #350](../tools/graph_refresh/README.md#跨品类刷新350) 按基础市场核定价位边界和实价例外。已核收的购买理由和引文用于战场归属，未见近期成交保留缺口。

[市场范围与产品布局](expert-qa/delivery-contract.md#市场范围与产品布局)区分市场成员和我方产品缺位，分别使用对应的研究程序。

**品类市场地图**　[单题验收与 PR](https://github.com/zssggle-rgb/catforge/issues/161) · [接口与样例](../apps/gtm-mcp/market-map.md) · [报告程序](../apps/gtm-mcp/src/catforge_gtm/market_report.py) · [测试](../apps/gtm-mcp/tests/test_market.py)

[战场目录与竞争](expert-qa/delivery/MR-03.md#战场目录与竞争)区分原名、成员查询与战场内竞争。编码本身不触发额外地图查询。

- **来源与方法**　按需从 T2 读基础市场规格、直接战场关系和本款选购问题，另取已发布补充市场、指标图分界和同周同渠道成交。按授权机型去重，分开统计补充、仅基础市场、未归属及冲突。Skill 指导调用和解读，无需模型重新分类。
- **调用与复用**　`get_market_map` 传 `{"category_code":"REFRIGERATOR"}`。MCP 读取 `structuredContent.market_map`（MarketPage 1.0），按版本和 offset 翻页。内部 [read_market_map](../apps/gtm-mcp/src/catforge_gtm/market.py) 输出选定范围完整 MarketMap 1.0，供 MR-04、PR-06 同版复用。成员数不能代替销量和市场份额。
- **交付**　2026-12-19 隔离回放授权冰箱、彩电两个品类，验证单款、战场交并差集、价格带、分页、追问和命令行。未上线，待 OpenClaw 实机验证。
- **小奥第二批**　[分题模块](../tools/openclaw/manager-answer/studies/MR-03.mjs) 按品类及原目录条件调用 `get_market_map`，显式传 `include_membership_summary=true`。保留 MarketMap 1.0，[入场统计](../apps/gtm-mcp/src/catforge_gtm/market_memberships.py) 在分页前复用覆盖和交集方法，输出 `participation` 1.0 的分布、最大值、并列款数、缺口及同款问题关系。按同版名单逐页重建可复用目录。核对市场、规格、同级证据、父市场及原追问后，由[分题 Skill](../tools/openclaw/skills/catforge-market-map/studies/MR-03.md) 选取原例。[开发回放](expert-qa/delivery/MR-03.md) 单列旧稿实测和本轮协议测试。当前版本的独立实图验收、集成及上线另计。

## BA-04

[第五批复用](expert-qa/delivery/wave-5.md)为四周与单周两份名册附上同一末周的市场成员和逐笔成交摘要。名单、身份或引用变更时不能联合试算。

**产品组合增减贡献表**　[问题与 PR](https://github.com/zssggle-rgb/catforge/issues/181) · [调用说明](../apps/gtm-mcp/portfolio-performance.md) · [研究程序](../apps/gtm-mcp/src/catforge_gtm/portfolio.py) · [冰箱回放](expert-qa/BA-04.md)

问某个渠道的产品组合增减时，按授权本品查贡献。问平台电商销售额时，按金额排序。参见[独立实图复核](https://github.com/zssggle-rgb/catforge/pull/270#issuecomment-7892256949)和[渠道入口回归](expert-qa/delivery/BA-04.md)。

- **程序与时机**　授权市场及本品名单和正式周成交可用后，复用 MR-04 同范围账本及相邻窗口，依 BA-05 单渠道量价口径复核同款。分别按单款、系列、登记上线、首次有量和价带对账到组合增减，观察覆盖与同成员可比变化分别列示。
- **调用与复用**　`get_market_size` 传 `{"category_code":"REFRIGERATOR","view":"portfolio","weeks":4}`。程序内 `read_portfolio` 输出 Portfolio 1.0，记录品类、市场、渠道、窗口、成员、证据和版次。供 BA-01、PI-03、PS-02、PS-03、EV-03 使用。
- **交付边界**　冰箱全授权范围回放，组合限定授权本品。Skill 指导核对覆盖和新增、延续观察的对照。进入监控池、登记上线、实际首销和退市分别取证，观察同步变化仅用于列排查线索。待独立验收及发布流程确认。
- **小奥第三批**　[分题入口](../tools/openclaw/manager-answer/studies/BA-04.mjs) 确认品类及条件，默认最近四周对前四周，原问传 `brand=容声`、`portfolio_focus=units_down`。[贡献程序](../apps/gtm-mcp/src/catforge_gtm/portfolio_contributions.py) 在翻页前按当版授权本品与事实主品牌取交集，观察份额沿用同渠道同期 MR-04 市场分母。ContributionData 1.1 保留完整名册、双向榜、并列、报送组和逐周换档证据。[回执核对](../tools/openclaw/manager-answer/studies/BA-04-verify.mjs) 校验名单、对象、窗口、同级引用和原答。[分题 Skill](../tools/openclaw/skills/catforge-business-performance/studies/BA-04.md) 只选已有内容。[交付记录](expert-qa/delivery/BA-04.md) 分列旧版回放、本轮合成验证和待完成的独立实图复核。未启用试价参数。

## PR-03

[品牌与品类分流](expert-qa/delivery-contract.md#品牌与品类分流)要求保留完整品类范围，不得删除原问中的品牌限制来查大盘。

**产品价值地图**　[子 Issue](https://github.com/zssggle-rgb/catforge/issues/155) · [接口](../apps/gtm-mcp/product-value-map.md) · [冰箱隔离验收](expert-qa/PR-03.md)

- **本轮交付**　[分题证据与验收边界](expert-qa/delivery/PR-03.md)。按需调用 [PR-03](../tools/openclaw/manager-answer/studies/PR-03.mjs) 及[分题 Skill](../tools/openclaw/skills/catforge-market-map/studies/PR-03.md)。传 `rank_by` 启用 [ValueAnalysis](../apps/gtm-mcp/src/catforge_gtm/value_findings.py)，按同版 MR-04 全名单、PR-05 同栏证据和去重周单元在分页前分渠道排序，保留量额覆盖、同款反向变化、未分档、例款、组间交并与新增范围。每次请求单独索引两期周记录，按原序核算和引用，同成员结果不跨请求复用。旧入参保留原回执格式。
- **来源与方法**　读取同版已发布通用卖点及直接厂家原文，按同款同栏对照 PR-05 的卖点与可回查的选购问题。按 MR-04 分渠道计算观察量额和价带，同价值同方案范围内按 SKU 去重，保留交集及未知覆盖。
- **调用与复用**　`get_product_value_map` 指定 `category_code`，用 `value_code` 查方案、用 `view=members` 查机型与证据。[read_product_value_map](../apps/gtm-mcp/src/catforge_gtm/product_value.py) 返回 ProductValueMap 1.0，由授权调用方按版本、期间及范围保存。供 PR-01、PR-04、CR-01、CR-04 使用。
- **交付边界**　冰箱全品类隔离回放。方案沿用有据的单款表述，近义方案归并需要业务复核。渠道量额是同范围观察结果，用户偏好和价值的实际贡献待独立验证。

## PR-01
[品牌与品类分流](expert-qa/delivery-contract.md#品牌与品类分流)只在品牌与品类两题均已安装时生效。具体品牌仍由本题校验。

**品牌价值与产品依据对照表**　[问题范围](https://github.com/zssggle-rgb/catforge/issues/153) · [调用说明](../apps/gtm-mcp/brand-product-value.md) · [历史验收](expert-qa/PR-01.md) · [本轮交付](expert-qa/delivery/PR-01.md)

- **来源与方法**　按需从同版 PR-03 地图取授权主品牌全部机型，核对角色、原文、方案和确认系列。[summarize_value_breadth](../apps/gtm-mcp/src/catforge_gtm/brand_value.py) 在切页前计算全品牌与有据款覆盖、并列、单款反例和删款后多数门槛。
- **调用与复用**　`get_product_value_map(category_code,brand)` 按价值编码或机型下钻。[BrandValuePage 1.1](../apps/gtm-mcp/src/catforge_gtm/brand_value_report.py) 保留本页和同版全局依据。内部 BrandProductValue 1.0 供 PR-02 核对成员。按授权范围与版本保存。[分题入口](../tools/openclaw/manager-answer/studies/PR-01.mjs) 核验回执，[Skill](../tools/openclaw/skills/catforge-market-map/studies/PR-01.md) 只选补充、建议和追问。
- **交付边界**　合成样本已测，当前头的冰箱实图、相邻口语分流及独立验收见原题记录。单次资料不能判持续性、跨品类一致性、消费者认知或技术实效。实机、部署和业务验收分开记录。

## PR-02

**品牌产品优势与短板**　[原问题](https://github.com/zssggle-rgb/catforge/issues/154) · [程序与调用](../apps/gtm-mcp/brand-capability.md) · [旧版记录](expert-qa/PR-02.md) · [本轮交付](expert-qa/delivery/PR-02.md)

- **来源与方法**　查询时按同版 PR-01 主品牌和确认系列取授权冰箱，核 PR-06 本款原文及同档全体其他款等级。指定对手另在同渠道、业务周、基础市场和共同档逐项计算双方已知数、未知项影响范围、单款依赖及反向档。系列样例和旗舰归属分别判断。
- **调用与复用**　原 `read_brand_capability`、CLI 和 MCP 单品牌 1.0 保留。`get_product_value_map` 的 `view=capabilities` 启用 `capability_insights` 返回 [CapabilityReview 1.1](../apps/gtm-mcp/src/catforge_gtm/capability_comparison_report.py)。可选 `compare_brand` 锁定对手。按授权、数据版本、品牌顺序、渠道、条件和页保存与重读。[小奥分题](../tools/openclaw/manager-answer/studies/PR-02.mjs)核验后由分题 Skill 选择补充、行动建议与原答次序。
- **交付边界**　整版缺价带时保留登记成员与可证使用限制，撤回比较分母和相对判断。配置只描述登记。系列、旗舰、安装表现和业务验收须分别取得依据。

## PR-04

第三批联合问复用 [PR-04 的直接回应核查](../apps/gtm-mcp/src/catforge_gtm/product_layout.py)。按同款、问题、标准及回应序号接入 CI-03 的 CoveragePage 1.0，分渠道回答，只在同档条件完整时比较。不新增独立工具。见[联合交付](expert-qa/delivery/wave-3.md)。

**产品布局、价值覆盖与空缺**　[问题范围](https://github.com/zssggle-rgb/catforge/issues/156) · [调用说明](../apps/gtm-mcp/product-layout.md) · [旧版验收](expert-qa/PR-04.md) · [本轮交付](expert-qa/delivery/PR-04.md)

- **来源与方法**　查询时按完整授权品类对齐 PR-03 与 CI-03 的同款、同题、选择标准、直接回应及厂家原栏。MR-04 同渠道单周成交分角色去重。核查同档四状态、组合交并、第三款承接、单款依赖和补证影响，保留未分档及未连线的机型。
- **调用与复用**　`get_consumer_map` 使用 `view=layout`、`channel` 和 `layout_insights=true`，由 [read_layout_study](../apps/gtm-mcp/src/catforge_gtm/layout_findings.py) 生成 ProductLayout 1.0 与 LayoutAnalysis 1.1。[分题入口](../tools/openclaw/manager-answer/studies/PR-04.mjs)校验同版回执，[Skill](../tools/openclaw/skills/catforge-market-map/studies/PR-04.md) 选择反例和原追问。旧接口及 PI-01、PI-03、PS-03 仍可用原结构。
- **交付边界**　旧冰箱 362 款的两渠道验收仅适用于原快照。本轮缺同版价带时只报同题供给、资料缺项及可核成交。系列须有确认登记，不能据此断言适配、购买原因或上下市。独立复核、部署与业务验收分列。

[市场范围与产品布局](expert-qa/delivery-contract.md#市场范围与产品布局)规定品类已明确时如何接续单渠道查询。分题未安装时不提供此接续。

## BA-05

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

同渠道周成交为[近期跟踪](../apps/gtm-mcp/src/catforge_gtm/business_watch.py)提供相邻四周和末周数据。按实际有销量周数识别零星成交，缺报不填零。结果由 BA-06、PS-01 和 CR-05 引用，原量价工具参数不变。

[#334](https://github.com/zssggle-rgb/catforge/issues/334) 对外 1.3 候选版在调用时复用本题程序，保留小奥 Skill。按分渠道相邻周、四周、十三周展示成交及链接报价。[简报与全文契约](../apps/gtm-mcp/public-api.md)，验收限定冰箱，尚未切换公网。

- **任务与交付**　[#248](https://github.com/zssggle-rgb/catforge/issues/248) · [PR #249](https://github.com/zssggle-rgb/catforge/pull/249) 复用[任务与选款程序](../tools/openclaw/manager-answer/task.mjs)和[分流 Skill](../tools/openclaw/skills/catforge-expert-routing/SKILL.md)。保留复盘、恢复、量额、价格等焦点。未授权平台和非支持日期不自动改为全渠道或默认期。沿用简报 1.3，[隔离验收](expert-qa/task-routing.md)与上线分开。

- [经营简报 1.3](expert-qa/operating-brief.md)　单款及显式多款按需研究。用授权周成交、报价与选购关系，复用市场参照、品牌减量贡献。Skill 选择对照和核查方向，后续诊断可读取同版结构化发现。只在冰箱隔离验收，不据此判定活动收益。

- **[竞争场景简报](expert-qa/wave1-business.md)**　附加 `compact=true`。按渠道展示近四周逐周成交、十三周与末周对照。链接到手报价保留采样期，缺报保留未知。仅冰箱隔离验证。 [飞书小奥](../tools/openclaw/feishu-expert/README.md)通过本轮简报生成卡片，按发言人保留短期追问。原题的图包、分析标识及重读方式不变。

- **#183 联动**　同一查询新增末周环比与四周集中度，保留缺周、零基期。采价时间支持原始本地时间及已知偏移量。冰箱隔离复验，未上线。

**单品经营表现与渠道价格表**　[单题验收与 PR](https://github.com/zssggle-rgb/catforge/issues/182) · [调用说明](../apps/gtm-mcp/business-performance.md) · [研究程序](../apps/gtm-mcp/src/catforge_gtm/business_performance.py) · [冰箱回放](expert-qa/BA-05.md)

- **来源与方法**　按需复用 T2 的授权、身份、版本与 T7 单渠道成交计算。依 MR-04 口径，渠道可加性未核时按渠道报告，跨渠道量额及变化留空。本品价格秩序与竞品搜索采价单列，回查店铺、时间、链接、条件和原始证据。Skill 指导读覆盖、分清成交价与监测报价、核实异常日期。官方店铺身份需要经营方证明。
- **调用与复用**　`analyze_key_product_performance` 传 `{"own":"A","view":"business_performance"}`，保存 `structuredContent.business_performance`（BusinessPerformance 1.0）。同版程序按授权身份读取，供 BA-04、BA-06、CR-06、CR-07、MR-05、PS-01、BA-07 复用。市场份额等待 MR-05 的相同市场、期间和渠道分母。
- **交付**　已在授权冰箱快照隔离回放。本品经 MCP 查完整型号、过滤渠道和追问，竞品经同版程序复用。独立评审、正式服务上线和业务验收另行跟踪。

## BA-06

经营目的确认和输入检查通过后，可用[分题经营裁决与独立审查](#分题经营裁决与独立审查-v1)做隔离盲测。每次提问独立保留版本、决定、反例作用和验收记录。正式服务仍沿用原入口。

同版经营事实通过复核后，可在隔离目录中[组织问题与备选方案](#经营问题与备选方案-v1)，保留支持依据、限制和改变选择的条件。直接比较题不引入动作。详见[验收记录](expert-qa/delivery/BA-06.md#经营问题与备选方案-v1)。

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

**经营动作优先级**　[#183](https://github.com/zssggle-rgb/catforge/issues/183) 在同版诊断的 `decision_inputs` 上生成[可核查选项](../tools/openclaw/manager-answer/action-options.mjs)，按主体、渠道、期间、目标和对照绑定。内部 `action-review-v3` 区分经营重点、对外动作、首项及备选核查。反方只检验必要前提，裁决给出先查理由和两种结果下的处置。旧答继续按原版复核。复用 BA-06 完整诊断及同一经营判断的入口见[无模型回放和独立验收](expert-qa/delivery/BA-06.md#经营动作优先级与直接测试)。隔离验证，未发布。

**单款经营前提复验**　[经营决策指引](../tools/openclaw/skills/catforge-business-performance/studies/operating-review.md)配合[周表反查](../tools/openclaw/manager-answer/counterevidence.mjs)、[初判、反方及裁决](../tools/openclaw/manager-answer/decision-review.mjs)和[独立复算](../tools/category_pipeline/check_operating_decisions.py)。内部回执 `premise-review-v2` 分开记录经营重点和执行前核查，保留反方引用与处置。[九款验证及限制](expert-qa/delivery/BA-06.md#单款经营前提复验)。

[单一行动取舍](../apps/gtm-mcp/src/catforge_gtm/business_priority.py)随现有完整诊断返回 `business_review`。程序核对固定样本量额份额、其余机型成交节奏和同品牌相对变化，给出独立参考。小奥的三轮审查从交易数据和证据自行选择行动，不读取该参考结论。成交集中不能单独推断供货问题。

[#334](https://github.com/zssggle-rgb/catforge/issues/334) 对外 1.3 候选版在调用时复用本题程序，保留小奥 Skill。保留市场项、相对项和固定样本份额，按诊断信号说明复查顺序。[简报与全文契约](../apps/gtm-mcp/public-api.md)，验收限定冰箱，尚未切换公网。

与 PS-01 [联合判断弱销与降价](expert-qa/delivery-contract.md#范围选款和联合问题)时，先核对弱销和恢复，再交付同款同渠道试算。缺渠道保留诊断。

**单品经营诊断**　[问题与 PR](https://github.com/zssggle-rgb/catforge/issues/183) · [调用说明](../apps/gtm-mcp/product-diagnosis.md) · [结构化计算](../apps/gtm-mcp/src/catforge_gtm/product_diagnosis.py) · [冰箱回放](expert-qa/BA-06.md)

- **程序与时机**　BA-05 成交、MR-05 市场位置与 CR-07 竞品动态同版可用后，逐渠道比较本款与大盘其他可比成员、具名同门及主要竞品。给出支持、反例和缺证，并可回查选购关系、份额分母和各自的周成交与采价时间。
- **调用与复用**　`analyze_key_product_performance` 指定 `own`、`view=diagnosis`，可加入具名 `sibling`。保存 Diagnosis 1.1，复用 BA-01、BA-02 与 MR-04 的完整可比名单和贡献计算。新增分渠道恢复、份额差距、减量排名、战场对照与两种目标的核查顺序。Skill 解释观察线索及补证，归因仍需活动、覆盖及消费者反馈。
- **交付边界**　冰箱授权样本。缺少同门、三周竞争信号或真实体验证据时保留相应未知。独立验收、正式发布和业务验收分别记录。
- **自主问答**　[PR #243](https://github.com/zssggle-rgb/catforge/pull/243) 在奥维 A 隔离回放五款和首款改写。`compact=true` 直接返回 `manager_report`，程序负责周期、差额、反例和复核条件。Skill 引导选题和补查，开放式补充仍需核证。
- **小奥第二批补接**　[分题入口](../tools/openclaw/manager-answer/studies/BA-06.mjs) 取完整诊断，原问按销量，保额按元。[分解与核验](../apps/gtm-mcp/src/catforge_gtm/diagnosis_findings.py) 在 Diagnosis 1.1 的完整回执增加 assessment 1.0。逐渠道核对 BA-05 原周窗和 MR-05 固定名单，按原份额拆分市场项及相对项。分别保留量额并列、末周恢复与竞争反例。选款和追问沿用同一版本，Skill 只选补充、核查和首问。[交付记录](expert-qa/delivery/BA-06.md) 分开列旧图证据、合成验收与待复核范围。

## CR-05

### 七品类前三竞品与反向查询

[统一竞品程序](category-brain/cr05-product-board.md)读取同批次配置、购买目的、周量价与已确认的机型身份，供新品类首次建榜、按品类更新和人工复核使用。发布的 `product-board-v1` 保留有序名单、反向索引和证据摘要。沿用上表的 Skill 与 MCP，补充对比型号不自动获得画像或监控权限。单独追加一周成交时复用已确认的购买理由，按新数据重排并独立核验。资料变动另行处理。

2026-12-28 在奥维 A 以建图和更新程序 `1f254725`、查询服务 `6efec6c9` 回读公网、飞书两端。七品类 2,757 款各有 3 款不同竞品，保留已确认的选择。反向复核另有 7 款顺序建议和 1 款候选替换建议。双端回读只验证该批次查询与已发布结果一致，独立业务评审仍按单题记录执行。

[多品类清单与回退](../apps/gtm-mcp/category-expert.md#多品类清单) 分品类绑定图包和复核记录。刷新时按全量程序复核主榜和反向关系，价格候选与正式关系分开。隔离验证不改变正式可用品类。

问近期优先关注对象时，小奥复用[主要跟踪名单及周成交](../apps/gtm-mcp/src/catforge_gtm/business_watch.py)。按本款均价上下 10% 和至少两周有销量筛选同渠道参照，带内优先看销量，带外看价差。此范围只用于选观察对象。原主榜顺序、反向关系和指定比较保持独立。完整证据在 `record.category.operating_watch`。

- **[冰箱品类图接入](../apps/gtm-mcp/category-expert.md)**　主要跟踪按本款名次展示，反向跟踪与广义关联分列。版本和独立验收见 [#336](https://github.com/zssggle-rgb/catforge/issues/336)。

[#334](https://github.com/zssggle-rgb/catforge/issues/334) 对外 1.3 候选版在调用时复用本题程序，保留小奥 Skill。区分我品正查和竞品反查，选购关系与原榜分别列示。[简报与全文契约](../apps/gtm-mcp/public-api.md)，验收限定冰箱，尚未切换公网。

- **任务与交付**　[#248](https://github.com/zssggle-rgb/catforge/issues/248) · [PR #249](https://github.com/zssggle-rgb/catforge/pull/249) 复用[任务与选款程序](../tools/openclaw/manager-answer/task.mjs)和[分流 Skill](../tools/openclaw/skills/catforge-expert-routing/SKILL.md)。限定原榜、对象和渠道。榜单问法即使点名两款也按关系读取。沿用简报 1.3，[隔离验收](expert-qa/task-routing.md)与上线分开。

- **[经理简报 1.3](expert-qa/four-brief.md)**　对照选购条件、双向关系和原榜，分开缺榜与仅上榜。按原问保留渠道、选购任务和指定型号。复用该题 Skill 与 MCP 原视图，附加 `compact=true,plan=true,prompt`，按需读取 `record`。仅在冰箱隔离环境回放。

- **[竞争场景简报](expert-qa/wave1-business.md)**　附加 `compact=true`。按双方榜单和选购方向归并同款，区分缺榜与未上榜，简称多解保留候选。仅冰箱隔离验证。 [飞书小奥](../tools/openclaw/feishu-expert/README.md)通过本轮简报生成卡片，按发言人保留短期追问。原题的图包、分析标识及重读方式不变。

**双向竞品关系表**　[单题 Issue 与 PR](https://github.com/zssggle-rgb/catforge/issues/175) · [调用说明](../apps/gtm-mcp/competitor-relations.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/impact.py) · [测试](../apps/gtm-mcp/tests/test_choices.py) · [冰箱回放](expert-qa/CR-05.md)

- **来源与方法**　按查询读取同版 T4 已发布的有向选购关系、补充关联与原榜。以授权角色与完整型号定位。选购关系保留两端任务、必要条件、证据与置信说明。原榜沿用发布范围、原名次和并列。
- **调用与复用**　同一 MCP 传 `{"own":"A","view":"both"}` 查我品，或 `{"competitor":"X","view":"both"}` 反查。程序内调用 `impact`，调用方保存 `OwnCompetitors 1.0` 及同版反查的 `matches`、`coverage` 和 `rankings`。CR-07 用同版 SKU、关系方向和证据定位受影响我品，再结合周成交与明确动作。
- **交付**　在隔离冰箱快照完成五款回放，16 款我品有原榜。记录并列、补充本品、未命中和证据缺口。主干合并、部署和业务验收分别由对应流程确认。
- **独立复核**　[PR #206 · 9/10](https://github.com/zssggle-rgb/catforge/pull/206#issuecomment-7868637966)，隔离合入 `2d34991114be`。

## MR-02

**品牌增长空间分布表**　[本轮交付](expert-qa/delivery/MR-02.md) · [历史冰箱验收](expert-qa/MR-02.md) · [调用说明](../apps/gtm-mcp/market-size.md#mr-02-品牌增长空间)

- **程序与时机**　同版 MR-04 成员、周成交与 MR-01 主品牌地位齐备后，[全表筛选](../apps/gtm-mcp/src/catforge_gtm/opportunity_review.py)按渠道核规模、可比覆盖、同款增速和相对品类份额。再分解同款品牌销额差、核对低基数和覆盖敏感性。每渠道对候选成员取并集。
- **调用与复用**　`get_market_size` 传 `view=opportunity`、`brand` 和品类。显式 `opportunity_review=true` 在 BrandOpportunity 1.0 上增加 OpportunityReview 1.0。[分题程序](../tools/openclaw/manager-answer/studies/MR-02.mjs)核全量、原页和原追问，[Skill](../tools/openclaw/skills/catforge-market-map/studies/MR-02.md)保留反例，可选并集容量。
- **验证边界**　本轮开发用合成数据，授权冰箱由独立会话串行复核。历史版本不补本版价带。准入、在售和供货均待核，单次低增长不能证明持续趋缓，历史分解不预测收益。
- **历史独立复核**　[PR #222 · 9/10](https://github.com/zssggle-rgb/catforge/pull/222#issuecomment-7870733835)，隔离合入 `7826a32b4ef8`。

## MR-01
[共用分流](expert-qa/delivery-contract.md#品牌与品类分流)保留单品牌的查询范围和原渠道，不改读全部品牌构成。

**品牌市场地位图**　[本轮交付](expert-qa/delivery/MR-01.md) · [历史冰箱验收](expert-qa/MR-01.md) · [调用说明](../apps/gtm-mcp/market-size.md#品牌地位全图与跨页证据)

- **程序与时机**　有同版 MR-04 的 `MarketStudy` 后，先按全体授权机型计算[观察位置](../apps/gtm-mcp/src/catforge_gtm/brand_position.py)，再按事实主品牌[核对各渠道基线、主力和相对强弱](../apps/gtm-mcp/src/catforge_gtm/brand_landscape.py)。品牌未知的成交保留在分母，量额分别排名。
- **调用与复用**　`get_market_size` 传 `category_code`、`brand`、`view=size`，显式 `brand_landscape=true` 返回 BrandPosition 1.0 的原行及 BrandLandscape 1.0。按同版保留全范围行、缺报、未归属、贡献、反向市场和可选两期同款位置。MR-02 和 BA-01 可核对同范围分母、排位及证据。
- **分题交付**　[入口与证据校验](../tools/openclaw/manager-answer/studies/MR-01.mjs)核对品牌、品类、渠道、窗口和全表与当页的对应关系。[分题 Skill](../tools/openclaw/skills/catforge-market-map/studies/MR-01.md)保留主力市场相对弱、跨渠道相反、量额排位不同及原追问。
- **验收边界**　按授权观察口径，角色、系列、店铺不替代登记主品牌。缺同版分档仍核实可用的基础市场与战场。同期差不作时间变化。开发合成验证与历史实测分列，本轮实图和业务验收待核。
- **历史独立复核**　[PR #210 · 9/10](https://github.com/zssggle-rgb/catforge/pull/210#issuecomment-7869033673)，隔离合入 `484c86a2a0fd`。

## BA-01

[第五批主答](expert-qa/delivery/wave-5.md)先锁同款品牌账与两期实际周。保留本次三条原追问。

**品牌经营表现与增长分解表**　[问题与 PR](https://github.com/zssggle-rgb/catforge/issues/178) · [调用说明](../apps/gtm-mcp/brand-performance.md) · [研究程序](../apps/gtm-mcp/src/catforge_gtm/brand_performance.py) · [冰箱回放](expert-qa/BA-01.md)

- **程序与时机**　同版 MR-01 观察位置和 BA-04 双向贡献方法可用后，查询时按事实主品牌全授权名单分渠道核齐报同款。[增长分解](../apps/gtm-mcp/src/catforge_gtm/brand_drivers.py) 按量额分市场与份额，按均价分结构与同款成交价，分页前核对全部单款、系列和基础市场，单列本品数。
- **调用与复用**　`get_market_size` 传品类、`brand`、`view=brand_performance` 和期间。沿用 BrandPerformance 1.0，增加 `driver_version=1.0`、`drivers`、`mix`、`contributions` 和报送名单，供 BA-02、EV-03 同版复用。[分题程序](../tools/openclaw/manager-answer/studies/BA-01.mjs) 核对查询、原证和原答，[Skill](../tools/openclaw/skills/catforge-business-performance/studies/BA-01.md) 限定 PICK 选择。
- **交付边界**　[本轮记录](expert-qa/delivery/BA-01.md) 区分历史冰箱回放与合成反例。零基期或缺报不算增速，无有效单款价格不外推结构。渠道合计、跨品类与经营归因另需证据。待独立验图、部署及业务验收。

## BA-02

[第五批首查](expert-qa/delivery/wave-5.md)按 operating_goal 生成 OperatingReview 1.0，分别核实全品牌与风险组内同目标首位。

**品牌经营风险与机会清单**　[问题与 PR](https://github.com/zssggle-rgb/catforge/issues/179) · [调用说明](../apps/gtm-mcp/brand-risk.md) · [研究程序](../apps/gtm-mcp/src/catforge_gtm/brand_risk.py) · [冰箱回放](expert-qa/BA-02.md)

- **程序与时机**　按需在同版 BA-01、BA-03 后逐渠道[核算影响](../apps/gtm-mcp/src/catforge_gtm/brand_exposure.py)。正负增量分母分开，比较两期与三期独立齐报名单、末周恢复、去首款敏感性及品牌承接。
- **调用与复用**　`get_market_size` 指定品类、`brand` 和 `view=brand_risk`，经理默认四周。保留 BrandRisk 1.0 与 share_path，增加 decision_version 1.0、全量 decisions、reviews 和分页 signals。[分题适配](../tools/openclaw/manager-answer/studies/BA-02.mjs)与 [Skill](../tools/openclaw/skills/catforge-business-performance/studies/BA-02.md)选择原发现和追问。
- **交付边界**　[实施与反例](expert-qa/delivery/BA-02.md)区分旧版实测和本轮合成验证。参照差用于排查。渠道可加性、跨品类依赖、实际偏好和动作效果需另证。独立实图、发布与业务验收分开记录。

## MR-04
[共用分流](expert-qa/delivery-contract.md#品牌与品类分流)保留各品牌构成与细分市场份额问法。

**市场规模、结构与份额表**　[验收记录](expert-qa/MR-04.md) · [调用说明](../apps/gtm-mcp/market-size.md)

[战场份额与竞争](expert-qa/delivery/MR-04.md#战场份额与竞争)按用户目标区分份额构成和战场领先者，保留原分母及合问澄清。

与 BA-04 通过[相同的市场名称规则](../tools/openclaw/manager-answer/studies/market-scope.mjs)区分目录名称和分析对象。仅在名称中出现“组合”或“新老款”时，仍按所问市场全体成员查成交。

- **第二批两期比较**　[本轮记录](expert-qa/delivery/MR-04.md) · [分题入口](../tools/openclaw/manager-answer/studies/MR-04.mjs) · [分题 Skill](../tools/openclaw/skills/catforge-market-map/studies/MR-04.md)。MR-03 同版成员和周表齐备后，`get_market_size` 传 `period_comparison=true`、`view=size` 和等长周窗。复用 `split_observation_change` 逐指标拆分观察差与同款及其余贡献，`compare_components` 在完整范围比较两期构成。[ComparisonPage 1.0](../apps/gtm-mcp/src/catforge_gtm/market_period_report.py) 保存分母、覆盖、份额差、分页前升降组及周证据摘要。卡片保留覆盖冲突和原答。缺同版价带时仅报未分档观察。[本轮独立实图复核](https://github.com/zssggle-rgb/catforge/pull/262#issuecomment-7891300546)已核 11 组及 22 页，[点名市场已实图复验](https://github.com/zssggle-rgb/catforge/pull/262#issuecomment-7891358506)，战场对外占比与渠道分母修订待复验。
- **程序与时机**　市场图和同批正式周成交可用后，[read_market_study](../apps/gtm-mcp/src/catforge_gtm/market_size.py) 读取完整 `MarketStudy` 1.0。按市场、战场交或并、渠道、窗口取分母，按品牌、机型、价带查构成。T2 提供成员和规格，周表提供各机型同渠道成交，T7/T8 共用其证据。
- **调用与复用**　`get_market_size({"category_code":"REFRIGERATOR","dimension":"brand"})`。文字简报和结构化回执共用计算，可用版本和渠道分页。MR-01、MR-02、MR-05、PR-03、CI-03、CR-03、BA-03、BA-04、CR-01、PI-01、PS-03 可复用成员、覆盖、同期分母和证据。
- **验证边界**　完整冰箱授权范围隔离对账，按渠道分别解释池内观察份额。跨渠道结构占比需要额外的渠道可加证据，本期份额的使用范围随冻结版本留档。部署及业务验收待登记。
- **独立复核**　[PR #204 · 9/10](https://github.com/zssggle-rgb/catforge/pull/204#issuecomment-7868408412)，隔离合入 `cf49f8b9599d`。

## PS-03

[第五批价序核查](expert-qa/delivery/wave-5.md)单列末周常态观察。双确认才比较假设价差，缺分界时不借其他版补档。

[内部试价授权](expert-qa/delivery-contract.md#选款的授权边界)按[实施前方案](https://github.com/zssggle-rgb/catforge/issues/190#issuecomment-7893736408)从 BA-04 独立核实点名款，只接受已确认的业务假设。普通聊天不开放试算。

**冰箱价格体系方案**　[验收](expert-qa/PS-03.md) · [调用](../apps/gtm-mcp/pricing-ladder.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/pricing_ladder.py)

- **来源与方法**　明确品类、品牌、成交周和渠道后，用 MR-04 的授权市场及交易、BA-04 的本品组合与 PR-04 的同题价值和需求。给出已发布价带、系列成交区间、相邻型号价差与同款同周跨渠道观察。保留机型全集及未知项。Skill 指导核对实际常规和活动价单、权利条件与成本。
- **调用与复用**　用 `get_market_size` 传 `view=pricing_ladder`、`category_code=REFRIGERATOR` 和 `channel`。保存 `structuredContent.pricing_ladder`（`PricingLadder` 1.0）及中文审核稿。可加事实主品牌和对照渠道，保持整类市场参考。本品价格政策与促销权限须由品牌方核实。
- **本轮交付**　[分题入口](../tools/openclaw/manager-answer/studies/PS-03.mjs)按原问锁定方向和范围。[核价程序](../apps/gtm-mcp/src/catforge_gtm/pricing_review.py)返回 `pricing_review` 1.0，按成交原量额区分反转、同价和收窄，核同题价值、区间交集及未分档反例。传已确认的 `pricing_trial` 和版本才代入假设并逐项撤回。[分题 Skill](../tools/openclaw/skills/catforge-market-map/studies/PS-03.md)仅选原发现与追问。缺整版分界时不判价序。[交付证据](expert-qa/delivery/PS-03.md)区分历史图、模拟周账、独立复核与实际经营验收。

## PS-01

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

[试算结果](../apps/gtm-mcp/src/catforge_gtm/price_adjustment_report.py)沿用逐分取整和逐台验算。未指定竞品时可用 `price_adjustment.operating_watch` 对照同渠道主榜价格，列示对方均价不变时的试价后价差。缺基数或成交零星时提示补核。保额门槛不能预测销量或利润。

跟随 BA-06 的条件试算沿用原始幅度和渠道。未指定幅度时标明默认情景。[选款、原条件及反例](../tools/openclaw/manager-answer/joint-study.test.mjs)。

- **#183 联动**　试算条件与调价结论分开。按渠道列明保持销额所需销量及相对基线台数，条件不足时提示补证。冰箱隔离复验，未上线。

**单品调价建议书**　[本轮交付](expert-qa/delivery/PS-01.md) · [历史验收](expert-qa/PS-01.md) · [调用说明](../apps/gtm-mcp/price-adjustment.md) · [分析程序](../apps/gtm-mcp/src/catforge_gtm/price_adjustment.py)

- **来源与方法**　授权本款与单一渠道确认后，按需读取同版 BA-05 最近四周量额、MR-05 基础市场位置及明确点名的 CR-06 竞品与同门。先核齐报与非零，再按未舍入均价试价并验算少一台不能持平。另列同量销额差、同门价序、竞品成交可比性与撤回条件。
- **调用与复用**　`analyze_key_product_performance` 的 `view=price_adjustment` 保留 `PriceAdjustment` 1.0 供 PS-02 复用。[报告](../apps/gtm-mcp/src/catforge_gtm/price_adjustment_report.py)另附 `price_decision`（PriceDecision 1.0）。[分题入口](../tools/openclaw/manager-answer/studies/PS-01.mjs)与 [Skill](../tools/openclaw/skills/catforge-business-performance/studies/PS-01.md)优先点名方向，按同款、渠道、幅度和版本重读。缺执行价、成本或弹性时不给收益承诺。真实回执、独立复核与业务验收分开记录。

## PS-02

[第五批活动条件](expert-qa/delivery/wave-5.md)仅在独立确认后核对近四周基线、活动期限及商家预算。普通聊天不生成优惠。

[促销选款与试算的独立名单](expert-qa/delivery-contract.md#选款的授权边界)按[实施前设计](https://github.com/zssggle-rgb/catforge/issues/189#issuecomment-7893950779)绑定 BA-04 四周全量本品。候选清单只用于筛选，计算活动条件时重新核对参加款和对照款。

**单渠道促销方案**　[单题验收](expert-qa/PS-02.md) · [调用说明](../apps/gtm-mcp/promotion-plan.md) · [分析程序](../apps/gtm-mcp/src/catforge_gtm/promotion_plan.py)

- **来源与方法**　选定本品、渠道和优惠后，用 BA-04 同版组合与 PS-01 单品成交基线，试算活动到手价、销额持平销量、预算用量及同门价序。分别保留标价、常规及活动到手价与观察成交。Skill 指导核对叠加规则、资源和停止条件。
- **调用与复用**　`get_market_size` 传 `view=promotion_plan` 和 `promotion_brief`，回传 `structuredContent.promotion_plan`（`PromotionPlan` 1.0）与中文稿。保存同渠道、同版本及参与机型。实际费用、渠道权益和销量效果另行核实。
- **本轮交付**　[分题入口](../tools/openclaw/manager-answer/studies/PS-02.mjs)先核目标、渠道和本次独立授权。未定款用互斥参数 `promotion_selection` 调 [select_candidates](../apps/gtm-mcp/src/catforge_gtm/promotion_selection.py)，得 PromotionSelection 1.0 的全量成员、冲量候选、排除理由和两期证据。已确认简报再读同版 BA-04 和 PS-01，另附 [PromotionReview 1.0](../apps/gtm-mcp/src/catforge_gtm/promotion_review.py) 的逐券承担、整台门槛、同场价序与整单预算。[分题 Skill](../tools/openclaw/skills/catforge-business-performance/studies/PS-02.md)只选已核原文。普通聊天无授权先澄清。[本轮记录](expert-qa/delivery/PS-02.md)区分模拟试算、实图与业务确认。

## MR-05

**单款市场位置表**　[本轮交付](expert-qa/delivery/MR-05.md) · [历史冰箱验收](expert-qa/MR-05.md) · [调用说明](../apps/gtm-mcp/market-map.md#mr-05-单款市场位置)

- **程序与时机**　同版 MR-04 分母和 BA-05 周成交可用后，运行 [read_product_position](../apps/gtm-mcp/src/catforge_gtm/product_position.py)。MR-03 提供本款市场、战场和选购依据。每个战场按同一成员和渠道核对量额、名次、份额及覆盖。
- **调用与复用**　`get_market_map` 传 `view=position`、`category_code`、`sku`。显式传 `position_comparison=true` 在 ProductPosition 1.0 增加前期 BA-05 Period 和 [PositionComparison 1.0](../apps/gtm-mcp/src/catforge_gtm/position_comparison.py)。MR-06、BA-06、PS-01 可复用同版同渠道窗口、量额、成员摘要与位置证据。
- **分题交付**　[入口与校验](../tools/openclaw/manager-answer/studies/MR-05.mjs)默认近四周对前四周，按[分题 Skill](../tools/openclaw/skills/catforge-market-map/studies/MR-05.md)保留成交、同款与观察分歧及原答追问。明确品类后按授权选款，点名战场优先。
- **验证边界**　观察排名只用该指标逐周报齐的机型，观察分母含部分周。同款组须两期每周量额完整且有其他可比款才判升降。重叠战场和不同渠道不相加。[两期比较独立复核](https://github.com/zssggle-rgb/catforge/pull/269#issuecomment-7892292977)已通过并合入隔离分支。[简称后限定成交渠道](expert-qa/delivery/MR-05.md#简称后限定成交渠道)只改入口，单独记录验证。未部署或真人验收。
- **历史独立复核**　[PR #216 · 9/10](https://github.com/zssggle-rgb/catforge/pull/216#issuecomment-7869457412)，隔离合入 `8779ffa7d39e`。

## MR-06

与 PS-01 合问时分别核对销量份额目标和保额调幅，保留各自的基准和限制。见[合问口径](expert-qa/delivery-contract.md#销量份额目标与保额调幅)及[实际适配器选款测试](../tools/openclaw/manager-answer/MR-06.test.mjs)。

**单款市场空间情景表**　[本轮交付](expert-qa/delivery/MR-06.md) · [历史冰箱验收](expert-qa/MR-06.md) · [调用说明](../apps/gtm-mcp/market-map.md#核对同档目标与差距)

- **程序与时机**　同版 MR-05 市场位置与 BA-05 成交可用后，运行 [read_product_space](../apps/gtm-mcp/src/catforge_gtm/product_space.py)。在本款基础市场或一到两个直接战场的成员并集中，逐渠道核对本款、同档参考款的周成交和分界依据。
- **调用与复用**　`get_market_map` 传 `view=space`、`category_code`、`sku`。显式传 `space_assessment=true` 在 ProductSpace 1.0 增加 SpaceAssessment 1.0，记录成员与证据摘要、参考款排除原因、带符号的百分点差、目标等效台数及达成状态。默认取参考销量份额中位数，可指定绝对销量份额。
- **分题交付**　[入口与校验](../tools/openclaw/manager-answer/studies/MR-06.mjs)核对品类、选款、渠道、周窗、战场和目标。[分题 Skill](../tools/openclaw/skills/catforge-market-map/studies/MR-06.md)保留观察现状、条件增量及反例，只选原追问。单问默认最新完整周，同问 MR-05 位置按同窗处理。
- **验证边界**　缺同版分档、缺有效周或少于两款同档参考，保留观察位置和缺口。基准齐备才按容量与本款均价固定计算，已达目标才可报零增量。当前快照缺同版价带，数值试算用合成对照。本轮实图复核、发布和业务验收待登记。
- **历史独立复核**　[PR #228 · 9/10](https://github.com/zssggle-rgb/catforge/pull/228#issuecomment-7869752088)，隔离合入 `80a56dcc56ba`。

## CS-01

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

[首屏演示](../apps/gtm-mcp/src/catforge_gtm/demonstration.py)沿用 `message_strategy`。无指定关注点时，核对本款核心主张、卖点成员和厂家引文，按选购标准、任务、场景和参数设计验证步骤。依据不足只给内部核验方法，保留暂缓状态和空文案。

[第六批联合取舍 1.0](expert-qa/delivery/wave-6.md)　单款问题由本题接入。只用选定路径的原文及条件，另核带来源日期的历史稿。

**单款卖点调整方案**　[单题验收](expert-qa/CS-01.md) · [调用与复用](../apps/gtm-mcp/message-strategy.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/message_strategy.py)

- **来源与方法**　确定传播对象后，用两份同版 T2 画像连接本款卖点、选择标准、客群、场景、利益、原文和配置。程序按证据提出首位、辅助、弱化和暂缓建议。专家 Skill 指导消歧、选用同题依据和表达限制。历史投放、实测效果和实际受众需独立证据。
- **调用与复用**　`get_sku_profile` 传 `profile_type=message_strategy` 直接返回 `structuredContent.strategy`（`MessageStrategy` 1.0）及中文审核稿。`build_message_strategy` 供研究程序处理同版 PR-05、CI-04 结果。调用方可保存 JSON 和审核稿，供 CS-02、CS-03 重读。
- **交付**　五款冰箱 MCP 隔离回放通过，含弱证据、场景缺失与仅厂家原文。主干、生产、OpenClaw 实机和业务验收待完成。
- **独立复核**　[PR #205 · 8/10](https://github.com/zssggle-rgb/catforge/pull/205#issuecomment-7868694794)，隔离合入 `83685d220f33`。
- **小奥第六批**　[分题模块](../tools/openclaw/manager-answer/studies/CS-01.mjs) 在单款卖点取舍时提取 `message_focus` 并锁定指定的 `focus_need`。原工具复用 PR-05、CI-04，由 `build_message_strategy` 逐条核对客群、场景和标准后排序。`MessageStrategy` 1.1 随原条件及数据版本保存，`selected_claim` 校验重读后的路径和引文。未传新字段沿用 1.0。[分题 Skill](../tools/openclaw/skills/catforge-product-definition/studies/CS-01.md) 选择补充与追问。[开发验证](expert-qa/delivery/CS-01.md) 已核构造样本，同版授权冰箱实测、独立评审、集成、部署与业务验收待确认。

## PI-01

[第六批联合取舍 1.0](expert-qa/delivery/wave-6.md)　对齐末周的任务、价值、同档直接回应和成交并集。与全线复核有交集才给补位试验。

**新品定义书**　[隔离验证](expert-qa/PI-01.md) · [调用说明](../apps/gtm-mcp/new-product.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/new_product.py)

- **来源与方法**　复用 PR-04 对照格、CI-03 需求和同题原文、MR-04 成交分母、CR-04 同档战场强弱。限定同授权、同版、同业务周及同观测渠道，按有证据的组合形成试制候选。
- **调用与复用**　`get_product_value_map` 传 `view=new_product`、品类、市场和渠道，按单周重建，可进一步收窄发布价带与需求键。保存 `structuredContent.new_product_plan`（NewProductPlan 1.1，兼读 1.0）。[判断程序](../apps/gtm-mcp/src/catforge_gtm/new_product_paths.py)复查同档去重成交、直接原文与撤主参照后的证据。[分题入口](../tools/openclaw/manager-answer/studies/PI-01.mjs)核验回执，[产品定义 Skill](../tools/openclaw/skills/catforge-product-definition/studies/PI-01.md)只选择原条目。
- **边界**　[第六批交付](expert-qa/delivery/PI-01.md)区分先用现款、改款验证、新品假设和补证。可查最新一周或指定一个完整业务周码（如 26W03）。若只给“第3周”，先补问年份，不推定为最新周。另问竞争品牌上新时先明确研究目标。缺本版价带不判断补档。资料不齐或仅当周无货不能视为产品缺陷。成本、价格、量产和真实需求待业务验证。

## PI-02

[第六批联合取舍 1.0](expert-qa/delivery/wave-6.md)　有明确对标和成交渠道才对比。没有对标也能按给定量法核本款，不用柜位净宽判机身超限。

**产品迭代方案**　[隔离回放](expert-qa/PI-02.md) · [调用说明](../apps/gtm-mcp/iteration-plan.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/iteration_plan.py)

- **来源与方法**　取得同版 PR-06 的现款条件、CI-04 的购买问题和 CR-06 的双品对照后，列保留、补强、新增与精简候选、证据、约束和样机验收条件。业务周、渠道、竞品和产品条件随结果保留。
- **调用与复用**　`compare_products` 传 `view=iteration_plan`，指定本品、竞品、已发布渠道和适用的安装条件。按请求计算，保留 `structuredContent.iteration_plan` 1.1 和来源分析编号，兼容读取 1.0。共用双品对照 Skill 及[分题增补](../tools/openclaw/skills/catforge-competitive-comparison/studies/PI-02.md)。
- **小奥交付**　[分题入口](../tools/openclaw/manager-answer/studies/PI-02.mjs) · [证据与验收](expert-qa/delivery/PI-02.md)。同版核对授权角色、原题和厂家引文、市场与同档证据。单独核指定对手，按明确失配、保留任务、补证、新增与精简试验排序。缺价格带表或本款未归档时不排改款顺序，明确指定的机身与取物条件只陈述单项。换款或换门槛需重算。
- **验证边界**　仅冰箱隔离样本。[渠道限定检查](../tools/openclaw/manager-answer/study-kit.mjs)识别指定门店、地区或自定价格段时先澄清，不能用整渠道代替局部数据。正式产品取舍需核对使用体验、成本和可制造性，本次给出待验证的候选与验收要求。

## PI-03

[第六批联合取舍 1.0](expert-qa/delivery/wave-6.md)　全线问题由本题接入。保留本期、对照期和末周，先查同题其他款与漏项，不执行撤换。

**独立确认入口**　[试算契约](expert-qa/delivery-contract.md)和[名单校验](../tools/openclaw/manager-answer/confirmed-pricing.mjs)要求同一连接先核完整 BA-04 名册，点名单撤与联撤互斥。普通观察不发起点名试算。[合成校验](../tools/openclaw/manager-answer/confirmed-pricing.test.mjs)覆盖身份和范围，真实授权、分题服务及覆盖结论单独验收。

**产品布局方案**　[隔离回放](expert-qa/PI-03.md) · [调用说明](../apps/gtm-mcp/portfolio-plan.md) · [程序](../apps/gtm-mcp/src/catforge_gtm/portfolio_plan.py)

- **来源与方法**　PR-04 按期末周定位同档覆盖，BA-04 按相邻等长窗口计算同渠道可比贡献，CR-04 说明当前战场强弱。复用获准的本品名单，给出角色、缺档、重叠和替换复核顺序。
- **调用与复用**　`get_market_size` 使用 `view=portfolio_plan`、品类和一个渠道，保存 `structuredContent.portfolio_plan`（PortfolioPlan 1.0）并重读。共用市场图 Skill。
- **边界**　冰箱隔离回放。实际改款、退出、替换影响、库存及制造资源须经独立确认。
- **第六批交付**　[分题入口](../tools/openclaw/manager-answer/studies/PI-03.mjs)按原问限定渠道、主品牌、市场和周窗。观察时核授权本品及并列主销，默认四周。独立确认后单撤读指定行，联撤按整组重算。[覆盖复核](../apps/gtm-mcp/src/catforge_gtm/portfolio_coverage_review.py)输出 PortfolioCoverageReview 1.0，按剩余全部本品核对同题、同档、战场、客群及场景的保留或失去，单列跨档假设和同门补供。缺价带只报同版组合事实。[回执核验](../tools/openclaw/manager-answer/studies/PI-03-verify.mjs)对账原件、成员、窗口、行动和证据。详见[交付记录](expert-qa/delivery/PI-03.md)。

## CS-02

**素材用途**　与 [CS-03](#cs-03) 共用[用途核对](../tools/openclaw/manager-answer/studies/CS-02.mjs)。渠道选择可以保留，内审、禁止广告、授权排除和另行审批等限制不得被一般许可覆盖。渠道撤回或待确认后又说可用，先核实当前状态。

[第六批联合取舍 1.0](expert-qa/delivery/wave-6.md)　仅按要求接续选定卖点。目标、传播渠道和可用物料与成交范围分开核。

**单款宣传方案**　[单题验收](expert-qa/CS-02.md) · [调用说明](../apps/gtm-mcp/campaign.md) · [分析程序](../apps/gtm-mcp/src/catforge_gtm/campaign.py)

- **本轮交付**　[开发证据](expert-qa/delivery/CS-02.md) · [分题程序](../tools/openclaw/manager-answer/studies/CS-02.mjs) · [Skill 增补](../tools/openclaw/skills/catforge-product-definition/studies/CS-02.md)。按原问传入 `message_focus` 取得 1.1。同版 CS-01 核实首位后，`build_campaign` 按目标、实物和使用许可生成共用资料、渠道任务、待补项、相对顺序和观察停止条件。`review_asset` 在下游复用前用同版原件和最新资源声明重算，撤证或撤展机则旧方案失效。`measure_campaign` 仅供已有合规观察样本的离线口径核对。没有效果反馈不评价成效。

- **来源与方法**　已有同款同版的 CS-01 卖点策略后，按传播目标和可用渠道组织核心信息、物料与投放阶段，保留资源声明、备选渠道和待补证据。Skill 负责按业务目标选择工具、识别输入条件和说明限制。
- **调用与复用**　`get_sku_profile` 传 `profile_type=campaign_plan`。`campaign_brief` 可传已有目标和渠道资源。调用方可保存 `structuredContent.campaign`（`CampaignPlan` 1.0）和中文报告，以版本及机型重读，供 CS-03 复用。
- **交付边界**　仅在冰箱快照验证，实际资源、预算、日期和传播结果须由品牌经理另行确认。主干、部署、OpenClaw 实机和业务验收状态单列。

## CS-03

本题封存答复可参加[经营答复独立验收](#经营答复独立验收-v1)，仅作开发复核。

**制作许可**　短视频、口播、详情页和导购稿沿用 [CS-02 的渠道及用途核对](#cs-02)。用途未对齐时先厘清许可范围，不生成对外制作安排。脚本中省略渠道名的撤回也参与冲突检查。

[第六批联合取舍 1.0](expert-qa/delivery/wave-6.md)　仅在要求写稿时接同一方案和授权。原文或许可撤回，停用相应台词和画面。

**按客群、场景及渠道出内容脚本**　[单题验收](expert-qa/CS-03.md) · [调用说明](../apps/gtm-mcp/content-script.md) · [分析程序](../apps/gtm-mcp/src/catforge_gtm/content_script.py)

- **来源与方法**　以同款同版 CS-01 首位卖点和 CS-02 传播目标、渠道为输入。按同题可选客群与场景组织开场、产品演示、证据及收尾。文案和制作说明分列，产品主张回查厂家原文及使用前提。Skill 指导消歧、确定采用的候选项和说明发布边界。
- **调用与复用**　`get_sku_profile` 传 `profile_type=content_script`，每次同版读取 PR-05、CI-04，重建 CS-01 首位路径和 CS-02 渠道任务。保存 `structuredContent.content_script` 1.1、输入条件、原答编号与制作状态。1.0 旧件可读，不能据此恢复制作许可。
- **小奥第六批**　[分题入口](../tools/openclaw/manager-answer/studies/CS-03.mjs)复用宣传方案的渠道和素材解析。[口播与制作](../apps/gtm-mcp/src/catforge_gtm/script_copy.py)按客群、场景、目标和渠道出稿，缺目标给三段预览与候选收尾。[原件核验](../tools/openclaw/manager-answer/studies/CS-03-verify.mjs)在 PICK 前核对产品句、原始字段、撤回和许可。[分题 Skill](../tools/openclaw/skills/catforge-product-definition/studies/CS-03.md)只选建议和追问。[交付记录](expert-qa/delivery/CS-03.md)区分历史原件、构造验收和实际业务证据。
- **交付边界**　仅验证冰箱快照，业务方仍需核实素材授权、演示条件与发布流程。主干、开放实机与业务验收状态另计。
