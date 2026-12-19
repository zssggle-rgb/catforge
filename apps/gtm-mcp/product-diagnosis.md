# BA-06 单品经营诊断

[问题 #183](https://github.com/zssggle-rgb/catforge/issues/183) · [结构化计算](src/catforge_gtm/product_diagnosis.py) · [冰箱验收](../../docs/expert-qa/BA-06.md)

在 `analyze_key_product_performance` 传一个授权我品及 `view: "diagnosis"`。可传另一款授权同门 `sibling` 和成交渠道 `channel`。按完整型号传入时两个型号都使用 `lookup: "model"`。CLI 可执行 `python -m ops.client --own A --sibling B --lookup sku --diagnosis --report`。

```json
{"own":"A","sibling":"B","view":"diagnosis","channel":"专业电商"}
```

- BA-05 提供本款和同门的近四周及等长基期、逐周证据以及各自的完整覆盖。没有具名同门时保持该项未知。
- MR-05 提供基础市场、当前观察份额及排名。诊断使用同渠道、两期齐报的市场成员。大盘方向扣除本款，少于一款其他可比机型时暂无法核对。诊断份额变化用相同的两期齐报市场分母。
- 主要对照款优先从已发布双向直接关系选择，其次从有依据的原榜命中选择，最多三款。保留候选数量和实际关系依据。逐款报告同期量额同向或反向，并独立列出 CR-07 的连续周价差、销量差、份额方向和报价或文案证据。
- `channels[].checks` 返回支持线索、反例、混合或未知。支持状态说明证据方向可复核。对体验变化继续查同款、同窗口的 VOC，对经营动作继续查对应平台与采样条件。成交均价与报价分列。

内部用 `read_diagnosis(snapshot, own_selector, sibling_selector, channel=..., version=...)` 取得 Diagnosis 1.0。结构化内容保留事实与周表版本、同版市场位置、各款身份、报价时点、逐渠道覆盖及证据。续问沿用同一 `version`、`analysis_id` 与调用条件。
