# BA-01 品牌经营表现与增长来源

[问题 #178](https://github.com/zssggle-rgb/catforge/issues/178) · [结构化计算](src/catforge_gtm/brand_performance.py) · [冰箱验收](../../docs/expert-qa/BA-01.md)

在 `get_market_size` 指定授权品类、事实主品牌原名和 `view: "brand_performance"`。可指定 `market`、`channel` 及等长窗口 `weeks`（1–13）。默认对照前一段，`week`、`compare_week` 可选择不重叠的业务窗口末周。

```json
{"category_code":"REFRIGERATOR","brand":"样例品牌","view":"brand_performance","weeks":4}
```

CLI 可执行 `python -m ops.client --category REFRIGERATOR --market-size '{"brand":"样例品牌","view":"brand_performance","weeks":4}' --report`。

- `current_position`、`previous_position` 复用 MR-01 的各期品牌观察量额、市场分母、覆盖和排名。各期观察份额中的报量名单可能变化。可比份额变化读 `matched`。
- `matched` 使用两期每个周、同渠道量额齐备的品牌和市场机型。分开返回销量、销额、加权成交均价、两项份额及变化。基期为零或缺失留空相对增速，缺有效市场分母留空份额。
- `base_markets`、`series`、`products` 分别将可比净变化对账至各维度。未知系列、未归属市场保留。各维度和渠道各自解释，渠道缺可加性时保留整体贡献未知。品类范围只包含指定品类。
- 品牌口径使用该品类授权名册的事实主品牌，另保留其中授权本品款数。同一品牌下的所有授权产品与授权本品名单分别具名。对一个渠道翻页，带回同一 `version`、`offset` 和原查询条件。追问沿用原 `analysis_id`。

内用 `read_brand_performance(snapshot, study, brand)` 得 BrandPerformance 1.0。保存时期、品类、渠道、范围、身份、版次、观察分母和增长来源，供 BA-02 和 EV-03 复核。
