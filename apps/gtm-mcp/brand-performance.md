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

## 经营分解 1.0

经理原问“容声冰箱增长靠大盘、份额还是产品结构？”按最近四周对比前四周。明确单个末周且未指定长度时看一周。原 MCP 未传 `weeks` 时仍默认一周。指定基础市场用登记全名。战场、价带、子品牌替换和门店过滤不纳入本视图。

- `channels[].reporting` 分两期齐报、仅本期有行、仅前期有行、两边有行但不全、均无行。先核观察量额或观察份额与同款是否反向。两期观察排名均限同一市场和渠道当期有值的具名品牌。
- `drivers` 依次解释销量和销额。令品牌为 X，市场为 M。保持前期份额的本期预期值为 X₀×M₁/M₀。预期值减 X₀ 是大盘项，X₁ 减预期值是份额项。分母均为正才分解。保留反向、等大和净零对冲。
- `contributions` 复用 BA-04 同向合计和前三名次，保留并列。`mix.products` 按原分页顺序保存所有款的型号、身份、同款变化、增减名次、同向占比、量权重、单价和证据。与授权本品名单相同才直接对账 BA-04。取下一页时带回原参数与版本，把 `offset` 改为原 `next_offset`。各页引用各自的分析编号。
- `mix` 对每款用未取整的成交额除以销量。结构项用销量权重变化乘前期单价，同款成交价项用本期销量权重乘单价变化。两项分别乘本期总量，再加销量变化乘前期品牌均价，回到品牌净销额差。任一同款缺正销量或正销额则整套分解留空。该视角与大盘和份额解释同一笔净变化。

详见[交付说明与反例](../../docs/expert-qa/delivery/BA-01.md)。观察变化不证明主动调价、产品替代或需求成因。
