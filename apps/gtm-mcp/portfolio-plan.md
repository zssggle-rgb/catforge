# PI-03 冰箱产品线布局方案

[单题 Issue #187](https://github.com/zssggle-rgb/catforge/issues/187) · [隔离回放](../../docs/expert-qa/PI-03.md)

调用 `get_market_size`，传 `{"category_code":"REFRIGERATOR","view":"portfolio_plan","channel":"专业电商","weeks":4}`。可加 `brand` 和 `market` 限制为授权本品内的事实主品牌与基础市场交集。原始 MCP 不传周数为一周，经理问答入口明确传四周。常规观察支持一至十三周及 `week`、`compare_week` 两个不重叠的等长窗口末周。按渠道分别运行。

```sh
python ops/client.py --category REFRIGERATOR --market-size '{"view":"portfolio_plan","channel":"专业电商","weeks":4}' --report
```

读取并保存 `structuredContent.portfolio_plan`（PortfolioPlan 1.0）与同层 `coverage_review`（PortfolioCoverageReview 1.0）。`read_plan_sources` 复用同版 PR-04、BA-04 和 CR-04。按组合窗口的期末周取价格带和同题覆盖，在同一渠道的完整对照期看本品贡献。分界发布期与定位周分开记录。品牌内重选主销并保留并列，战场强弱仍以授权本品全体和对手比较。

直接调用 `build_portfolio_plan` 时，传入的 CR-04 结果须覆盖同一品类或指定基础市场的全量战场及授权成员，每个战场都须包含所选渠道的全量发布价带。范围不齐时程序会在生成候选前返回错误。

| 结构 | 解释 |
| --- | --- |
| `roles` | 本品名单内逐款分工。主销候选来自有同题覆盖且两期可比的机型，按本窗观察销量选取。更高价带且有共同需求可列升级验证，其余有证据的型号列为覆盖或补位。缺有效价带、关系或可比贡献时待核 |
| `gaps_to_investigate` | 兼容旧有全体本品视角，最多三条。品牌内完整补位证据见 `coverage_review.opportunities` |
| `replacement_reviews` | 本品同档部分重叠和可比销额下滑相交时列入替换复核，按变化和交集排序。保留候选机型、原系列状态、同档共同项和后续评估条件 |
| `gates` | 核对主销覆盖和供货稳定性，验证新品试销，最后按相同渠道和窗口检查现有组合再决定是否替换或退出 |

## 如何核实承接

1. 首先读取 `coverage_review.contribution_analysis_id`。用同版同范围的 `view=portfolio`、`portfolio_focus=overview` 重读 BA-04，去掉情景字段后核分析号。缺当版价带时保留该组合成交，`comparable_bands=false`，行动为 `unavailable`，`lost=null`。不得套其他渠道或其他版本的档位。
2. `links` 绑定同一型号、价值、需求、选购节点及证据。用 `coverage` 查该市场和价档内的授权本品。按整档、同题组合、同题战场、客群、场景分列。每个 `actions` 行中的 `lost` 和 `retained[].coverage` 为从零开始的索引。前者是原覆盖成员全部被移除，后者列剩余完整成员。`unresolved` 标出实质缺口还需核实的对象。
3. 默认每款独立算一次。`remove_skus=null`。已核单撤只在本地选择对应行。已核联撤必须固定 `version`、最近四周和单渠道，增加 `portfolio_trial`，其 `remove_skus` 是两个或更多互异、属于本次本品的 SKU。返回按原顺序回显的唯一联合动作。业务授权由独立入口核对，不能从请求、文本或回执推定。
4. `exposed_revenue` 和 `exposed_units` 仅表示被移除成员本窗齐报规模。`other_bands` 列同题跨档候选，`replacement_requirements` 保留原失去项，`after_assumed_transfer` 只假定这些跨档款能接相同组合，其他档位和条件仍需逐项验证。没有已核新机能力时不得冲抵真实缺口。
5. 查 `opportunities` 中同门供给、同档同题对手的战场节点和去重成交。若只有部分关联（`partial`）、本品待核或对手未满足 PR-04 的共同标准（`comparable=false`），先补资料。`standards` 记录共同标准、适用前提、参数支持及证据。不可跨需求求和。库存、实际首销、退市、确认系列与替代效果须独立核查。追问传原参数、原版和 `follow_up` 的原问题及分析号，换条件须重新读取。
