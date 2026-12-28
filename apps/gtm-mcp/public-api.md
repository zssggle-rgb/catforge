# GTM 对外 MCP 1.3 第一期

[合同跟踪 #334](https://github.com/zssggle-rgb/catforge/issues/334) · [冰箱品类图接入及跟踪方向 #336](category-expert.md)

同一个 `/mcp/gtm`，沿用 Bearer 身份与 Streamable HTTP。保持原认证和 MCP 协议协商。
初始化、列工具、调用、收流和关闭会话都使用同一个 `CatForge-API-Version` 请求头。未传或传 `1.2` 使用原契约。
显式 `1.3` 使用新契约。修改版本需重新初始化，未知版本或重复版本头返回 HTTP 400。旧 /ai 别名沿用原规则。

两进程分别发布。公网单元设置 `CATFORGE_PUBLIC_API=1.3`，仅发布下列四个只读工具。两个版本共用授权清单和周成交数据。启用品类图包时，1.3 的冰箱专家结果单独绑定图版。旧客户端继续使用原来的 1.2 数据入口。
设为 `1.2` 可以只保留旧契约。原公网单元的 8765 端口未配置时默认只提供 1.2。旧程序回退时忽略该环境变量。
小奥进程使用原入口，不设置该变量。隔离验收端口可显式传 `--public-api 1.3`。不要将专家进程接入公网。

| 工具 | 1.3 输入 | 业务成果 |
| --- | --- | --- |
| query_monitored_products | 空参列品类。指定 category_code 后可用 product、channel、offset、limit、weeks、end_week | 角色与入池、周销量、销额、均价与环比。weeks 为 1 到 52，end_week 为 YYWww。默认简报最新周，直接全文为全部发布周。翻页沿用原筛选和 version，换页重取分析号。 |
| analyze_new_competitor_impact | own 或 competitor 二选一。view 取 auto、choices、rankings、both、dynamics 或 sku_report。own_skus 仅收窄反查，top_n 默认 10，含并列。dynamics 需要 competitor，可选 channel。sku_report 要求 own、channel | CR-05 方向和榜单，CR-07 同渠道压力，[CR-06 单款竞品报告](#单款竞品报告)。 |
| analyze_key_product_performance | own、可选 channel，view 取 overview、business_performance 或 diagnosis。总览与诊断允许 sibling | BA-05 分渠道多周期量价，BA-06 优先核查渠道、份额与变化拆解。 |
| compare_products | own 和 competitor、可选 channel，view 取 overview 或 competitive_comparison | CR-06 同题产品回应与同周期成交，区分当期观察和八周固定样本。 |

## 单款竞争画像

1.3 的 `analyze_new_competitor_impact` 增加 `competition_profile`。传我品、品类和单渠道，默认取当前授权比较组的核心判断和六章。仅查询已发布的结果，指定其他竞品请用下节的 `sku_report`。不支持替换画像中的对手。

```json
{"category_code":"DEMO","own":"A","channel":"电商","view":"competition_profile","question_id":"CS-01","detail":"full"}
```

- 按专家问题传 `question_id`。可选 PR-05、PR-06、CI-04、CI-05、CR-05、CR-06、CR-07、BA-06、PI-01、PI-02、PS-01、CS-01 至 CS-03。默认 CR-06。其他题只取所需判断，完整回答仍需核对该题的其他依据。
- 仅取一个业务问题时，将示例中的 `question_id` 换成 `profile_dimension`。可选 landscape 竞争态势、tradeoffs 选购风险、value 用户价值、strength 卖点称重、market 量价变化、watch 预警与行动。两种筛选互斥。
- 完整结果取 `data.competition_profile`。先读 `answers[]` 的 purpose、conclusion、explanation，再按 `elements[].kind` 定位细项。例如 value 的 fields 含“高价值卖点”“用户所得”“竞争边界”。roles 为每个对手的角色，switch 为逐对手改选条件。两者用 target_sku 关联。gaps 与 remedy、watch 与 response、latent 与 demonstration 在同一 decision 内按 source_row 关联。
- `context` 内 primary、challenge、weekly 分别是首要对手、最强反例和逐周参照，weekly 为空时不取整期周对照。peers 与 alternatives 区分入选和外围型号。只在 context 定义的品类、型号、比较组、渠道、周次、版本下解释。layer 区分需求适配、竞争比较、当期表现、行动建议。supported_by 给出对应型号和可回查摘要。
- 传单一渠道查 `analyze_key_product_performance` 的 overview 或 diagnosis 时，在本款未指定同门、存在同版授权画像的情况下分别补 PR-05、BA-06 判断。未发布时维持原查询。没有可用画像时单独查询返回 unavailable，原有分析锁失效时为 stale_analysis。
- 简报不下发画像明细。全文沿用相同条件和分析锁。读取示例中的编码、品类和渠道需换为实际授权值。见[问题与依赖](../../docs/expert-qa/sku-competition-knowledge.md)和[发布流程](ops/README.md#单款竞争画像)。

## 单款竞品报告

可选的 `data.sku_report.business.desk` 为渠道业务综合结果。其 `chapters` 从核心判断（0）到八章（1 至 8），每行依次为标题、判断、决定和依据代号。`business.desk_references` 将产品代号映射至主品、竞品或补充观察的编码，将原句代号映射至 `evidence_index`。榜外观察的 `context.alternatives` 按原选样方向提供本期 `weekly_prices` 及带来源的 `passages`，不会扩大原榜份额分母。可选 `business.desk.images` 仅列经复审的参数图摘要、完整机型、来源、资料期、判断和限制。图片代号通过 `desk_references` 对应原图摘要，不返回图片地址。补充规格用于产品选型，不能据此认定历史成交配置。工作台正文直接使用 `summary`、`report.findings` 和 `report.sections`，技术依据留在详情。审阅与当前成交或产品证据不符时不采用，仍可按当前有效数据提供基础分析。缺周、配置冲突等限制见 `gaps`，`ok` 只表示接口数据完整性。

完整报告按 `report.sections[].body` 展示章节小结，`table.rows` 从第一条明细起完整展示。小结概括本章说明的业务问题。行动建议仍保留在明细中。渠道综合结果中的 `business.desk.summaries` 以 1 至 8 的章节号为键，`text` 为小结，`rows` 指向同章 `chapters` 的依据行，从 1 起计。旧版无独立小结时可仅有表格，此时 `body` 为空串。不得从表中另取首行充作小结。

在工具声明包含 `sku_report` 的 1.3 环境使用 `analyze_new_competitor_impact`。示例编码需换成当前授权编码。

```json
{"view":"sku_report","category_code":"RANGE_HOOD","own":"A","peer_skus":["X","Y"],"channel":"专业电商","detail":"full"}
```

指定 1 至 10 款不同竞品，或省略 `peer_skus` 使用正向榜中名次不超过 `top_n` 且具备完整分析授权和画像的竞品。指定比较不补位、不改原榜。只接受一个成交渠道，使用发布日历末八个连续周。仅监测机型不会取得分析权限。变更机型、顺序、榜单范围或渠道均需重取简报。

| 页面 | 全文读取路径 | 使用范围 |
| --- | --- | --- |
| 产品对比 | report.findings、data.sku_report.business.decisions、risks、alerts、recommendations | 按 kind 取对手、风险。business.market 另给成交角色与跟踪条件。competitor_roles 保留原榜依据 |
| 用户价值 | data.sku_report.business.decisions | 需求、体验、主推、守住、加分、门槛、激活、补强。每项读取 title、judgment、action、subjects |
| 卖点称重 | data.sku_report.business.decisions | 主推、守住、加分和组合。只给传播与验证次序，原 selling_point_analysis 供审计 |
| 量价对比 | data.sku_report.business.market、price_action、trading | 以 sku 关联 price_volume_analysis.trades。complete 只代表跨期成交记录完整性，周度压力可单独判读 |
| 追溯 | data.sku_report.evidence_index、graph_version、board_version，外层 version、provenance.weekly_version、gaps | 用各项 evidence 中的键定位本款购买理由、问题、卖点和原句。证据仅供内部比较 |

简报读取 `summary`、`report.findings` 和 `data.related_competitors`。全文保留结构化数据及八节文字。必须保留 `partial` 与具体缺口。无单项直接依据时不能从未覆盖推导产品缺失，单看主题重合或样本均价不能断言替代、性能胜负或偏好。

`data.sku_report.business.method` 按绑定结果返回 `sku-business-v2` 或 `sku-business-v3`。产品结论按 decisions[].evidence 逐项展开同级 evidence_index。assessment 分问题记录可用范围，缺依据时不填充卖点。基础研究仍保留 sku-competition-v1。未绑定专家成果或摘要失配时仅提供有依据的对照和成交，显式 partial。参见[工厂运行与只读绑定](ops/README.md#单款竞品业务报告)。

新增字段均位于 `data.sku_report`。旧版本没有这些字段时维持原有显示。

- `business.rivals[]` 同时列出产品角色、成交角色、认定依据和量价影响。按 sku 与既有 `competitor_roles` 关联，原榜不变。
- `context.specifications` 按 sku 读取已授权参数及来源。`context.contrasts` 仅比较相同字段、单位和适用范围，差值为本款减对手。参数差值不代表用户利益强弱。
- `context.alternatives` 是独立观察名单，不计入指定组份额。跨规格只在所选产品成交预算区间、有共同主打时观察，增长只比较同组且两期均完整的产品。共同主打不证明双方实际达成同一结果。
- v3 的 `business.decisions` 增加定位、专题、行动。按 `evidence` 关联双方引文。第四章采用已审阅的主题，第八章列明决策条件。若无可验证的定位、专题或对应行动，保留有据部分并返回缺口。销售额持平情景不表示利润持平，也不预测降价后的实际销量。

## 读报告

1. 传 category_code 和授权 SKU。完整型号可传 lookup=model。冰箱支持品牌加容量。多解返回 choose_model，按 field 展示 options，确认后带 version 和双方编码重新发起原问题。不能合并销量或代选第一项。
2. 首次默认为 detail=brief。正文从 content 的 text 读取，页面按 structuredContent 的 summary、report.findings、report.next_checks、gaps、follow_ups 渲染。图表取 data，金额单位元，pct 为百分数。可空指标缺报为 null，实报零保留零。周环比只用相邻完整周，前周零销量不算增幅。
3. 展开时用原工具和参数，追加 detail=full、version、analysis_id。report.sections 可含 table.columns 和 table.rows。evidence_refs 对应 provenance.evidence 的 id。数据版、方法、身份、条件、授权或题组变动导致 stale_analysis 时重取简报。不要拼接新旧结果。
4. 三项分析在有可答内容时附三组问题和答案。直接展示或以原条件和 version 加 `"follow_up":{"analysis_id":"原分析号","key":"Q1"}` 重查 reply。自由提问用 `"ai":true` 和 question 代替 key，复用客户端采样和依据检查，无支持时返回 fallback。displayed_summary 用于避免重复，续问需保持一致。普通简报和全文由程序确定，不依赖 OpenClaw。
5. ok、partial 分别表示可答、部分可答。unavailable 表示范围内未匹配，unsupported_view 表示缺少相应品类能力或授权。非法参数用 MCP isError。选款、版本过期均不返回分析。单款竞品报告的降价情景仅演算维持销额所需的销量。

## 调用示例

以下是 tools/call 的 params。以选定的完整型号为准，业务周与数字由所选图版决定。

```json
{
  "name": "compare_products",
  "arguments": {
    "category_code": "REFRIGERATOR",
    "own": "BCD-505Q50CZLBD",
    "competitor": "BCD-502WFP9CZXG1",
    "lookup": "model",
    "view": "competitive_comparison",
    "detail": "brief"
  }
}
```

回归入口为 [test_public_api.py](tests/test_public_api.py)。发布前另需在目标网关确认请求头转发、两种凭据、原客户端长会话及七品类清单。
