# BA-02 品牌经营风险与机会

[问题 #179](https://github.com/zssggle-rgb/catforge/issues/179) · [结构化计算](src/catforge_gtm/brand_risk.py) · [冰箱验收](../../docs/expert-qa/BA-02.md)

在 `get_market_size` 指定已授权品类、事实主品牌及 `view: "brand_risk"`。可进一步指定基础市场、观察渠道和 `weeks`（1–13）。默认用相邻等长窗口。提供历史末周时同时核查较早窗口是否与前两段连续。

```json
{"category_code":"REFRIGERATOR","brand":"样例品牌","view":"brand_risk","weeks":4}
```

CLI 可执行 `python -m ops.client --category REFRIGERATOR --market-size '{"brand":"样例品牌","view":"brand_risk","weeks":4}' --report`。

- `concentration` 按渠道分拆 BA-01 本品牌机型的可比销额净变化。正负增量各自取绝对金额的合计作分母，分别给占正向增量的首款、前三款及占负向增量的前三款。缺齐报样本或没有相应方向的增量时比例留空。
- `signals` 保留市场规模、市场结构变化、品牌可比份额变化、样本数和复查条件。基础市场及战场连续失份额要三段相邻窗口共同报齐的同一品牌和市场机型，且份额两次下降。缺第三段或品牌覆盖时仅说明有依据的两期方向。
- `growing_scope` 采用 BA-03 的同成员销额增、市场结构占比增同时出现的市场、战场或需求关联组。每项附品牌承接的可比覆盖及下一等长窗口的核查条件。需求关联货品增长需要消费证据才能进一步解释偏好。
- `priority_signals` 先看连续失份额，按各组同渠道的观察权重排序并保留份额路径，再比较增长线索及两期下滑。战场和需求组可能重叠，逐组阅读。品类依赖与跨渠道依赖分别标为当前可验证范围，缺相应分母时留空。

完整结果用 `read_brand_risk(snapshot, study, brand, environment)` 生成 BrandRisk 1.0。核对 BA-01、BA-03 同版、同渠道、同范围及窗口输入。返回证据摘要可用同版上游和授权周事实重算。翻页保持原参数及 `version`，传相应 `next_offset`。追问用原分析标识。
