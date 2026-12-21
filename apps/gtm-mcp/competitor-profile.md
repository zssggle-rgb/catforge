# CR-01 竞争品牌定位与产品布局

[原题 #171](https://github.com/zssggle-rgb/catforge/issues/171) · [能力登记](../../docs/brand-manager-expert-capabilities.md#cr-01)

用 `get_market_size`，传 `{"category_code":"REFRIGERATOR","view":"competitor_profile","brand":"登记主品牌名"}`。品牌须在该品类的授权竞品池出现。可指定基础市场、渠道及周窗。为了比较多个品牌，沿用同一快照版本、渠道和周窗。品牌认定按登记主品牌，机型各自的我品与竞品角色仍保留。

| 研究维度 | 结果字段 | 解释范围 |
| --- | --- | --- |
| 产品价值 | `value_groups`、`members[].values` | 直接价值按机型覆盖对比，PR-03 保留厂家原句及方案。可回查哪款产品支撑品牌位置 |
| 目标人群 | `audience_groups`、`no_common_audience_skus` | 按与选购题直接相连的厂家/选购资料计机型，返回问题节点和证据。购买者构成需额外数据 |
| 市场与价带 | `layouts[].market_mix`、`price_mix` | 在选中品牌的授权机型内按渠道汇总量、额、构成和缺档。价带沿用 MR-04 固定规则，布局依据当前观察窗 |
| 系列 | `series_groups`、`series_unknown_skus` | 复用型号登记的产品系列字段，保留唯一匹配及参数出处。本次冰箱字段未报。完整型号和子品牌分列 |

保存 `CompetitorProfile 1.0`，包括品类、品牌键、版本、原文证据、渠道和周窗。CR-02 用作同口径的竞争品牌基线；比较策略变化须另取同角色、等长可比窗口及具体动作。

## 布局分析 1.1

`get_market_size` 使用 `view=competitor_profile`、`category_code` 和单一登记主品牌 `brand`。可传 `market`、`channel`、`week` 和 `weeks`。按已发布业务周查询，默认一周，最长十三周。不传渠道时分渠道列示。完整返回，不传分页偏移或战场筛选。指定基础市场后，分母仅含该市场的该品牌机型。

原始 `CompetitorProfile 1.0` 继续用于 CR-02。新报告用 `layout_version=1.1` 标记增补，`layout_comparison` 可按原分析编号、授权范围、图版和周表版本归档。旧回执只有原画像时，仅使用已有发现。

| 结构 | 复核方法 |
| --- | --- |
| `rules`、`price_channels`、`price_period` | 按市场的已发布切点和标签，对量额都为正的机型周定档。价格恰在切点进入上一价格区间的相邻高档。无已发布价带不推档。 |
| `channels[].rows`、`reported_skus`、`complete_skus` | 本渠道观察窗的品牌周行。前一名单至少报过一次销额，后一名单逐周量额均有记录。零和缺报分开。 |
| `bands`、`fields` | `cells` 是本渠道 `rows` 的零基索引。价带按市场与档名，战场按市场与战场编码分组。多周跨档按周分配。战场按机型归属，覆盖可交叠。每组单列机型、正额款、组内销额主力、量额和品牌内部构成。 |
| `band_ranking`、`field_ranking`、`removals` | 前两位使用各自分组的索引，保留并列。第一位并列时领先差为零，缺次位时不构造差值。按每款全窗销额识别品牌主力，补查首档内主力，分别删除该机型的全部周行再重排。无正额分母时不排。 |
| `both_skus`、`value_only`、`audience_only`、`shared` | 两类证据先核同款。再按战场问题节点、客群证据和厂家方案关联取同题交集。例证由 `example`、`value`、`proof_index` 与 `solution_index` 回查机型原文。单边证据不足以认定人群偏好。 |

详见[交付与验证](../../docs/expert-qa/delivery/CR-01.md)。
