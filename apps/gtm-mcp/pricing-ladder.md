# PS-03 冰箱价格体系

[问题 #190](https://github.com/zssggle-rgb/catforge/issues/190) · [能力登记](../../docs/brand-manager-expert-capabilities.md#ps-03)

在授权冰箱品类的同一业务周，按主品牌、基础市场、系列、完整型号和渠道核对价格阶梯。市场参考保留整类授权名单，本品观察组合可按事实主品牌收窄。价带采用已发布分界；系列范围及相邻价差取已观察成交，实际常规与活动价格按核准价单、渠道权益和成本审核。

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","view":"pricing_ladder","channel":"专业电商","compare_channel":"平台电商"}}
```

`brand` 可传主品牌原名。只传一个渠道也可读取；`compare_channel` 加入另一已发布渠道的同款同周价差。`week` 缺省为最新发布周。同题续问保持 `version` 和原筛选条件。

回执 `structuredContent.pricing_ladder`（`PricingLadder` 1.0）可保存重读。`members` 是整类机型、渠道周成交原始证据和同题价值组合。`tiers` 显示每个基础市场发布的价格区间、市场与本品成员，按未四舍五入的成交均价分档，恰在分界上的值属于较高价带。`series_ranges` 汇总同品牌、市场、确认系列的观察区间，`adjacent` 显示相邻型号价差、共享和独有的已观察价值组合以及另一渠道的价序。未知系列、价带和缺交易的机型保留待核项。渠道不相加。

系列资料不完整时，`brand_market_ranges` 同时提供同品牌同基础市场的观察区间。相邻参考标为 `brand_market_reference`，用于查价序和产品价值，系列身份保留待核。

内部程序 `read_pricing_ladder` 复用完整 MR-04 周成交账本、BA-04 本品组合和 PR-04 布局。`build_pricing_ladder` 以同周同版结果复算。常规核价参考同款观察区间及相邻价值。双方同题依据齐全且有足够价差时，`promotion_reference` 给出两款观察价之间、按分计的上档活动试算区间。执行前核对实际常规价、权益、渠道补贴、毛利和价序。缺少可证组合或价差时区间留空。

## 价序复核

`structuredContent.pricing_review` 1.0 保留全量比较。主渠道按未取整的周成交额除以周销量确定参照顺序，再比较同款对照渠道价差。主渠道同价无高低，对照同价与反转分别标记。另一渠道缺数保留未知。风险按受影响 SKU 并集汇总周销额。确认系列的交集区分重叠、相接和分离。缺整版分界不出价序、重叠或缺档判断。个别零量、零额和缺报在 `missing_price` 单列。

## 已确认活动假设

仅 `pricing_ladder` 可在固定 `version` 的请求中增加 `pricing_trial`。下例是模拟条件，需先按同版 BA-04 授权本品名册、同一市场、原问及活动确认逐款核实。普通聊天不会创建试价凭证。

```json
{"items":[
  {"role":"upper","sku":"A","model":"XY-505A","brand":"样牌","channel":"专业电商","basis_cny":"3199","source":{"kind":"hypothesis"},"valid_from":"2026-12-21","valid_until":"2026-12-28","can_stack":true,"discounts":[{"kind":"amount","value":"150","condition":"直减"},{"kind":"amount","value":"80","condition":"平台券"}]},
  {"role":"lower","sku":"B","model":"XY-600B","brand":"样牌","channel":"专业电商","basis_cny":"2999","source":{"kind":"hypothesis"},"valid_from":"2026-12-21","valid_until":"2026-12-28","can_stack":null,"candidate_cny":"2899"}
]}
```

每款必填正基准价、角色及同一有效期，到手价和一至三项优惠二选一。金额为最多两位小数的十进制字符串。比例为零到一之间的小数，最多八位。`amount` 减金额，`discount` 乘应付比例，`reduction` 减去相应比例。按输入顺序逐项四舍五入到分。仅明确可叠加时组合减免。互斥或未知时每次仅测一项。禁止用 PS-01、PS-02 裸分析编号代替复核。

上例两款同时替入后分别为 2969 和 2899 元。单撤低档候选价后差为 −30 元，高档也撤回则恢复原假设。程序另核同品牌同市场内所有受影响的有档参照款。`withdrawals` 每条只撤一个条件，索引从零开始，撤单一候选价时为 null。未确认权益、规格、成本与实际执行价时只供核价。更改任何条件须重开分析。
