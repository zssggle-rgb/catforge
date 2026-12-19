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
