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
