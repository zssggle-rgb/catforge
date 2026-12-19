# CR-02 竞争品牌动作与策略研判

[单题 #172](https://github.com/zssggle-rgb/catforge/issues/172) · [CR-01 品牌画像](competitor-profile.md) · [CR-07 竞品动态](competitor-dynamics.md)

调用 `get_market_size`，传 `{"category_code":"REFRIGERATOR","view":"competitor_strategy","brand":"登记主品牌","weeks":4}`。可加 `market`、`channel`、`week` 或锁定 `version`。同一竞争品牌下的系列、价值与目标人群沿用同版 CR-01 画像。

- **成交与布局观察**　按渠道取等长周窗。三期相邻时，用每期每周量额均齐全的同一批机型比较各基础市场占本品牌观察销额的比例。构成连续上升或下降且累计变化至少 5 个百分点，列为持续观察变化。各组的量、额、量加权成交均价和证据摘要可回查。没有三个相邻窗口时保留已知期间的对照。
- **可核动作或线索**　`observed_actions` 区分登记上线周、同条件相邻日的报价变化和有同源前后版本的文案变更。登记日期需和实际可售或首销凭证合读。跨渠道的销量变化单列。报价和成交不能直接推断促销、配置改款或品牌调价决策。
- **策略研判**　`strategy_shift` 留在待验证，`configuration_history` 标明配置历史缺口。核查可能的经营重点时，先按市场、价位、人群和方案查具体产品，再核查近同期的新品、促销、库存、可购与渠道权益。用更长同口径历史及对照窗口验证延续性。
- **复用**　`StrategyData 1.0` 保留画像版本、成员、三个窗口、同条件采价和厂家源记录。结果限定授权冰箱数据，各渠道成交不直接相加。
