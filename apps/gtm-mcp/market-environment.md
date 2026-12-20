# BA-03 品类经营环境变化

[问题 #180](https://github.com/zssggle-rgb/catforge/issues/180) · [结构化计算](src/catforge_gtm/market_environment.py) · [验收记录](../../docs/expert-qa/BA-03.md)

用 `get_market_size` 传已授权品类和 `view: "environment"`。可先用市场地图定位基础市场与战场。默认最新一周对比前一周，`weeks` 可选 1–13。指定 `week` 和 `compare_week` 可比较不重叠的完整窗口。

```json
{"category_code":"REFRIGERATOR","view":"environment","weeks":4,"channel":"专业电商"}
```

CLI 可用 `python -m ops.client --category REFRIGERATOR --market-size '{"view":"environment","weeks":4}' --report`。

- 查看 `coverage`、`own_members`、重叠数及 `unclassified_demand_members`，再读按选择范围、基础市场、战场、需求组分开的 `shifts`。翻页维持所有原参数，传 `channel`、`version` 和 `next_offset`。`highlights` 根据整个选择范围给各组中销额和结构占比均上行的优先核查项。
- 每条渠道结果给 MR-04 观察量额、覆盖与 `market` 同成员对照。增长与结构的分子分母取同一渠道和两期都报齐的成员。当前与对比期沿用同一冻结成员。多个战场或需求组可能包含同一款，份额变化逐组解释。
- `own` 查看授权本品在组内的同成员份额变化。`gaining_rivals` 查非本品品牌在同范围的销额增量和份额变化。没有基期、品牌或可比证据时保留缺口。战场原成员范围能够匹配时，`competition` 带上 CR-03 的同期头部集中与接近状况。
- CI-03 的需求组用于定位相关货品变化。历次有效关系、偏好变化、实际购买动因及竞争动作需各自取证。已发布结果不用于判断用户偏好变化或份额增长原因。

程序内从同一版本取得 `MarketStudy` 与 `ConsumerMap`，再调用 `read_environment(snapshot, study, consumer)`。完整结构化成果为 Environment 1.0，含品类、窗口、版本、逐渠道证据和可复用的所有组。BA-02 可结合 BA-01 选择重点经营风险和机会。

## 经营环境变化明细 1.0

经理原问默认看四周，明确单个末周且未指定长度时看一周。限定战场需同时提供已发布的市场原名与战场编号。首次查询不指定渠道时各渠道独立呈现。原始工具未传 `weeks` 时仍按一周。

- `changes` 按完整分组、渠道顺序展开，`reviews` 的下标从零开始，指向同一回执的 `changes`。即使 `shifts` 翻页，全部渠道内的摘要、增减排序与并列、证据指针不变。单渠道重新取第一页后才按原版翻页。切换渠道或页码需绑定新 `analysis_id`。
- `reporting.groups` 依次为两期齐报、仅本期有行、仅前期有行、两期有行但不齐、均无行。按款周分别看销量和销额的已报格数。两窗都报齐量额才进入同款集合。可核时 `reporting_delta` 等于观察差减同款差，等于其余各类记录可见值两期之差。缺前窗或缺同款保留空值。
- `direction` 使用未舍入的同款销额差及占范围比重变化。与范围同集的组不判转移。授权本品 `own`、全部具名非本品 `rivals` 和未知品牌 `unbranded` 的分母改用同组可比销额。原 `gaining_rivals` 仍只列增额品牌。只在同名单、完整战场时附 `competition` 和可核的 `head_changes`。
- `contrast` 对照末周和紧邻前周，`common_long` 与 `common_short` 取两套齐报名单的交集，分别重算组和范围。只有末周出现的双升留待下一完整窗口复核。成员、关系与周证据摘要用于回查，完整同款周证据在对应的 `shifts`。

原问、反例与待验边界见[本轮交付说明](../../docs/expert-qa/delivery/BA-03.md)。
