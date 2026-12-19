# BA-05 单品经营表现与渠道价格

[问题 #182](https://github.com/zssggle-rgb/catforge/issues/182) · [结构化程序](src/catforge_gtm/business_performance.py)

在 `tools/list` 确认 `analyze_key_product_performance` 可用。单款经营问题传 `view: "business_performance"`。用授权我品编码，或传完整型号和 `lookup: "model"`。多品类服务可用 `category_code` 锁定品类。用 `channel` 筛选成交周表。

```json
{"own":"A","view":"business_performance","channel":"专业电商"}
```

同门对照使用默认视图，单品量价视图只接收一款。CLI 可传 `--own A --lookup sku --business-performance --report`。保存 `structuredContent.business_performance`（BusinessPerformance 1.0）。内部按同一版本从 `read_business_performance(snapshot, selector, channel=..., version=...)` 读授权我品或竞品。追问保持原查询参数，回传 `version`、`analysis_id`。

| 输出 | 如何使用 |
| --- | --- |
| `identity`、`role`、`in_pool`、`scope`、`weekly_edition` | 核对完整型号、授权角色、监控池身份、项目与品类、周表版本。 |
| `retail.observations`、`retail.totals`、`retail.channels` | 回查已发布渠道周成交、来源行或内容摘要。成交均价按同口径总销额除总销量。只有查询范围为单渠道时返回 `retail.totals` 中的量价。 |
| `total_basis`、`total_trend`、`channel_trends` | 各渠道最近 4 周和 13 周分别对照同长度前一段，按发布截止周对齐。缺周保留空值，真实零销量照记。基期缺报或为零时留空增幅。各渠道最低周均价限有量额证据的发布周。渠道可加性未核时 `total_trend` 留空，查看逐渠道完整窗口与覆盖。 |
| `offers` | 按来源、平台、店铺、链接和记录的权益及可购条件列报价。保留页面价、到手价、采样时间、权益、库存和上下架字段。空白条件待核。同一采样时点报价冲突则剔除该条件日的低价计算。 |
| `low_cny`、`low_runs` | 每组按日取最低有效观测价，列组内最低价及连续采样日。重复采样按日去重，断日拆段。跨度内未观测天数与同一条件组对应。连续命中只说明在这些日期采到了该价。 |
| `share`、`share_gap` | 等 MR-05 提供同渠道、同业务周、同品类与细分集合的分母与覆盖。复用本题相同范围的单款量额，保留份额依据。 |

本品价格秩序记录与搜索采价分别保留。京东自营店按渠道处理，京东旗舰店只有经经营方证据核实后才能标官方。当前已授权事实包缺少该凭证，候选身份留待核。店铺报价与周成交各自按来源日期呈现。跨年同期需要额外同口径周表。

按项目、实例、品类、SKU、周表、事实、版本和方法版本保存。BA-04 和 BA-06 可复用成交明细及覆盖，MR-05 可复用同范围分子，CR-06、CR-07 和 PS-01 可复用量价及价格证据。变化解释、调价及动作验证需要相应任务的独立依据。
