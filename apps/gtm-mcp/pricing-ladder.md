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
