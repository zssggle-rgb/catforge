# PI-03 冰箱产品线布局方案

[单题 Issue #187](https://github.com/zssggle-rgb/catforge/issues/187) · [隔离回放](../../docs/expert-qa/PI-03.md)

调用 `get_market_size`，传 `{"category_code":"REFRIGERATOR","view":"portfolio_plan","channel":"专业电商","weeks":4}`。增加 `market` 可查看一个授权基础市场。指定同一版本与业务周可重读。按渠道分别运行，方案中的各方向可重叠。

```sh
python ops/client.py --category REFRIGERATOR --market-size '{"view":"portfolio_plan","channel":"专业电商","weeks":4}' --report
```

读取并保存 `structuredContent.portfolio_plan`（PortfolioPlan 1.0）。`read_portfolio_plan` 复用同版 PR-04、BA-04 和 CR-04。按组合窗口的期末周取价格带和同题覆盖，在同一渠道的完整对照期看本品贡献。

直接调用 `build_portfolio_plan` 时，传入的 CR-04 结果须覆盖同一品类或指定基础市场的全量战场及授权成员，每个战场都须包含所选渠道的全量发布价带。范围不齐时程序会在生成候选前返回错误。

| 结构 | 解释 |
| --- | --- |
| `roles` | 本品名单内逐款分工。主销候选来自有同题覆盖且两期可比的机型，按本窗观察销量选取。更高价带且有共同需求可列升级验证，其余有证据的型号列为覆盖或补位。缺有效价带、关系或可比贡献时待核 |
| `gaps_to_investigate` | 先检查竞争侧有同题参考的观察缺档，再看待补资料的范围。全量证据可回查 PR-04 与 CR-04 |
| `replacement_reviews` | 本品同档部分重叠和可比销额下滑相交时列入替换复核，按变化和交集排序。保留候选机型、原系列状态、同档共同项和后续评估条件 |
| `gates` | 核对主销覆盖和供货稳定性，验证新品试销，最后按相同渠道和窗口检查现有组合再决定是否替换或退出 |

本期观察价位和任务关联用于拟定分工。缺席、缺资料和周成交为零分别看待。库存、实际首销、退市、确定系列与替代效应需要独立证据。
