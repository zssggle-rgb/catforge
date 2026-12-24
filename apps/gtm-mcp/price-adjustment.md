# PS-01 单品调价建议书

[问题 #188](https://github.com/zssggle-rgb/catforge/issues/188) · [能力登记](../../docs/brand-manager-expert-capabilities.md#ps-01)

授权我品和单一成交渠道下，比较维持、上调试行、下调试行。列出参考价位、销量持平时的销额、保持当前销额所需销量、同门价序与恢复条件。初步建议维持当前核准价格。试价前核对当前到手价、成本、渠道权益与库存。

```json
{"name":"analyze_key_product_performance","arguments":{"own":"A","view":"price_adjustment","channel":"专业电商","category_code":"REFRIGERATOR","competitor":"X","sibling":"B","price_step_pct":"5"}}
```

竞品、同门与试算幅度为选填。按完整型号使用 `lookup=model`。命令行可用 `python ops/client.py --own A X --lookup sku --channel 专业电商 --price-adjustment --sibling B --report`。工具回执为中文建议书及 `structuredContent.price_adjustment`（`PriceAdjustment` 1.0）。续问保持原参数和 `version`。

- BA-05 提供近四周本款量价与证据，MR-05 提供同周同渠道基础市场位置及覆盖，CR-06 提供同窗口竞品成交。异市场竞品供背景核对。可用 `read_price_adjustment` 读取同版输入，或用 `build_price_adjustment` 复算已保存回执。
- 缺省以历史成交均价上下各试算 5%，以分为单位取整。保持销量时用原销量乘试算价；保持销额所需销量用基线销额除以试算价并向上取整。维持情景使用原基线。量价结果属于试算，实际弹性与毛利待补。
- 提供同门款时核对试算价与观察价序。试行前确认价格、渠道、库存、权益和毛利。四个完整业务周后按同条件复查，价序或毛利触发已约定阈值、销量低于对应持平门槛时恢复核准原价。失去可比条件时暂停并复查。

缺失关键量额时保留缺口。PS-02 可重读同版基线、试算价、销量门槛、同门风险和恢复条件，补促销权益、费用与周期。

另附 `structuredContent.price_decision`（PriceDecision 1.0）。`default_step` 区分未传幅度和显式 5%。`anchor_gaps` 保留零量、零额、缺报及来源缺口。`thresholds` 按 action 对应原价档，给出台数差、同量销额差、少一台及达标时的销额、同门价序变化。维持档沿用原始量额，按分取整未实际变化的档位不作调价建议。

`competitor_status` 区分未指定、无可核均价、仅供背景及同市场可比。只有同市场且两者都有均价时才给本款减竞品的差额。权益与可执行价格另核。新增报告由 Writer 重新绑定证据、分析编号和三个追问，原分析不得冒用新编号。[交付记录](../../docs/expert-qa/delivery/PS-01.md)
