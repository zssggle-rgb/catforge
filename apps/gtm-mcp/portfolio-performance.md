# BA-04 产品组合经营表现

[问题 #181](https://github.com/zssggle-rgb/catforge/issues/181) · [结构化计算](src/catforge_gtm/portfolio.py) · [验收记录](../../docs/expert-qa/BA-04.md)

在 `tools/list` 确认 `get_market_size` 可用。传品类和 `view: "portfolio"`。需要市场图及正式周表。可用已发布的 `market`、`fields` 和 `operation` 缩小市场范围，组合只含该范围内的授权本品。CLI 可调用 `python -m ops.client --category REFRIGERATOR --market-size '{"view":"portfolio","weeks":4}' --report`。

```json
{"category_code":"REFRIGERATOR","view":"portfolio","weeks":4,"channel":"专业电商"}
```

`weeks` 可选 1–13，省略用一周。默认对比前一个等长窗口，或用 `week`、`compare_week` 指定不重叠的完整窗口末周。默认逐渠道展示。查 SKU 贡献的下一页时，传相同参数及 `next_offset`、`channel`、`version`。分组和组合合计适用于完整选中范围。相同窗口和条件下的追问沿用 `analysis_id`。

| 输出 | 口径 |
| --- | --- |
| `category_coverage`、`market_coverage`、`portfolio_coverage` | 区分全授权品类、选择的市场及授权本品。战场交并按 SKU 去重，保留补充、仅基础市场、交叠及未知归属。 |
| `channels[].own`、`channels[].market` | 分别给本品组合与 MR-04 所选市场的观察量额和覆盖。两期观察量额可能对应不同报告名单。 |
| `matched_change`、`products` | 只用同一渠道、两期每周量额均齐全的机型计算增减贡献，量额分别对账到可比组合净变化。缺报机型列出观察记录但不计其未知贡献。 |
| `groups` | 分别按产品系列、登记上线、观察状态和价带归集同一组可比机型。各维度单独对账。价带按 MR-04 发布分界逐款、逐周及逐渠道归档，款数可能重复、事实只归一档。无依据时列未知或未分档。 |
| `members`、`products[].first_positive` | 当页型号与证据。系列和上线周来自明确发布的事实栏。首次有量指同渠道、正式周表截至本期的最早正销量记录。它与当前入池、实际上市及退市分别保存和验证。 |

两个时间窗现有登记状态和市场名单按同一冻结版本回看。成交首次有量与老款同步走弱时，可核对应周、渠道覆盖、市场表现、库存和权益，再判断是否值得调查替代。同向变化与新款放量而总量上升也是需要检查的样例。

程序内用 `read_portfolio(snapshot, study, selection, brand=..., channel=...)` 保存完整 Portfolio 1.0。使用 `read_market_study` 建同版窗，品牌参数只缩小授权本品组合。与 BA-05 同范围的分渠道单款量额可对账。报告可供 BA-01、PI-03、PS-02、PS-03、EV-03 复用。

## 指定品牌或查看双向贡献

```json
{"category_code":"REFRIGERATOR","view":"portfolio","brand":"容声","weeks":4,"portfolio_focus":"units_down"}
```

小奥按原问明确传入四周。MCP 的默认周数仍为一。指定 `brand` 或 `portfolio_focus` 时返回 ContributionReport 1.1。两项都省略时沿用原报告。品牌只取事实主品牌与当版授权本品的交集，无交集会明确报错。可另选一个基础市场。指定品牌时不能再选战场或归属状态。全本品按战场筛选可省略品牌并显式传 `portfolio_focus`。

| 字段 | 读取方法 |
| --- | --- |
| `portfolio_focus` | 默认 `overview`。可选 `units_down`、`units_up`、`revenue_down`、`revenue_up`、`turn`、`series`、`band`，影响首屏重点。 |
| `roster`、`market_members_sha256` | 本品的 SKU、型号、主品牌、市场、系列、登记上线周和成员摘要。市场摘要按筛选后全市场 SKU 排序得到，品牌不缩小分母。 |
| `channels[].order`、`products` | 全量 SKU 顺序、可比差额、同渠道首见周和依据摘要。按销额绝对变化分页。原明细及其成员在本页，按 `next_offset` 传给下一页的 `offset`，带原参数、版本和单渠道。 |
| `drivers` | 每个渠道分别给销量减增与销额减增，按同向绝对差降序。正向总和减去负向绝对总和等于净变化。贡献率分母是本方向合计。返回前三名及其所有并列、前后值与周证据。 |
| `reporting_groups`、`opposite_metrics` | 两期逐周量额齐报、仅本期有行、仅前期有行、两期均有行但未齐、均无行。分组保留已知值。观察差和同款差异向时明确标记对应指标。 |
| `current_units_share_pct` 等 | 分子用当期本品观察量或额，分母用同渠道同窗口所选完整市场的同指标观察值。无分子或无有效分母时未知。 |
| `band_changes` | 只看齐报款。两期有效档各唯一才可判同档或明确换档。多档混合和无有效档另列。缺周版对应分界或渠道依据时为 null，价带成交只列未分档。 |

追问用原分析编号、同版参数和对应原问题，关闭采样。翻页、改窗口或改品牌都要重新读取。试价、促销、去留与同门替代结论不在本次输出内。详见[本轮核验](../../docs/expert-qa/delivery/BA-04.md)。
