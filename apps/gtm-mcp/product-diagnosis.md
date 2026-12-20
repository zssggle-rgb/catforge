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

内部用 `read_diagnosis(snapshot, own_selector, sibling_selector, channel=..., version=...)` 取得 Diagnosis 1.1。结构化内容保留事实与周表版本、同版市场位置、各款身份、报价时点、逐渠道覆盖及证据。续问沿用同一 `version`、`analysis_id` 与调用条件。

冰箱可用品牌加机型数字前缀查询，如 `{"own":"容声505","lookup":"model","view":"diagnosis"}`。只有授权本品唯一匹配时才展开，多个候选时先请用户明确。单品类服务不传 category_code。

智能体建议在该请求加 `"compact": true`。简报与完整结果使用相同的 analysis_id、版本和追问。简报保留机型、经营结论、证据、复查周与缺口，省略逐条成交、报价和完整档案。需要核查原始数字时按相同参数及版本去掉 compact，按证据来源给出的完整报告路径读取。保留 compact 可继续使用简报追问。

- 简报的 `manager_report` 是程序生成的品牌经理正文。普通请求的 `content[0].text` 与之相同，追问请求的文本直接给出该题回答。前端可直接显示正文，避免模型二次转录数字。保留结构化证据供下钻，分析不依赖模型重算。
- `own.channel_trends` 含近十三周、四周、一周环比及末周占比。采价缺偏移量时保留本地时间，不能当 UTC 使用。
- `channels[].market.units/revenue` 用同市场连续八周量额完整的固定样本。份额分母包含本款，其他机型增速扣除本款。末周沿用相同名单。差额等于本期实际值减去本期市场总量或总额乘前四周本款相应份额。差额不代表丢单、销量预测或利润。缺期、无可比样本或分母为零时跳过对应判断。
- `investigate_channels` 收录量额份额双降且最新周仍有缺口的渠道，按销额差距排序。`largest_unit_gaps` 按销量负差额列并列最大者。两者均在可比范围内判断。单周恢复仍需维持性验证。
- `channels[].brand` 在授权品类同款中计算品牌销额份额变化及单款降额排名，未分页。战场各用自己的同款集合，不能相加。未指定同门不推断替代。竞品逆势、持续价量差、实际转单须分别判读。
- 仍使用原 MCP 工具，扩展字段和方法版本供调用方识别。严格客户端应刷新 tools/list，重新生成旧版续问。
