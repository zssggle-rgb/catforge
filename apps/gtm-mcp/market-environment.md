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
