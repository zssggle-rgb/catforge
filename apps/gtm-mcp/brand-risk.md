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
- `concentration` 的首位保留所有并列型号。前三款合计只取三款，同增额按编码稳定取位。每个首款占正增量至少一半时提示依赖，`after_one_leader` 只扣一款的增量，不能当作真实停售。若量额方向相反或观察与同款份额反向，先核覆盖与商品结构。
- `decision_version=1.0` 的 `decisions` 在翻页前核全组。两期 `matched` 和相邻三期 `three` 分别冻结齐报交集，保存每期业务周、组及品牌量额、销额份额、同成员和证据摘要。`exposure_cny` 仅对三期连续失份额的基础市场和战场计算。它等于本期组额按上期份额折算的销额减实际品牌额，不能当成已丢订单。组内最大减额款另用两期交集。
- `reviews` 按渠道以零起始的 `risk`、`opportunity` 指向完整 decisions，缺项为 null。`priority_signals` 按相同顺序保存对应的原信号。先核两期反向、观察冲突及末周恢复，再列持续项，按参照差、组额、份额变动和稳定键排序。逐一移去三期本期销额并列首款，趋势消失或基数不足均单列。双升组按承接、未跟上和缺样本分层，跳过已占风险位的同组，保留下一条与交叠数。单周双升而长窗不支持仅作观察。

完整结果用 `read_brand_risk(snapshot, study, brand, environment)` 生成 BrandRisk 1.0。核对 BA-01、BA-03 同版、同渠道、同范围及窗口输入。按 SKU、期内周序核对各期周行 ID 摘要，整段摘要先按窗口排列。翻页保持原参数及 `version`，传相应 `next_offset`。仅 signals 切页，追问用本页原参数、原分析标识和推荐原句。经理入口默认四周，未指定长度但给定业务周时为单周。渠道间可加性、跨品类依赖与实际行为因果须独立核实。

## 第五批经营复盘

仅 `view=brand_risk` 可选 `operating_goal=units` 或 `revenue`。默认不传，保留独立风险回执及原分析号。指定目标后 `operating_review.checks` 逐渠道返回同目标的全品牌正负向首位、风险组内首位、并列、齐报机型、原环境与风险索引、品牌账和全组环境摘要，及可引用的首查建议。由全名单排序后再按原方式分页。价格与优惠不属于该请求。见[联合复盘](../../docs/expert-qa/delivery/wave-5.md)。
