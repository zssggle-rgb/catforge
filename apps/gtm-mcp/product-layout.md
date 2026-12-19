# PR-04 产品布局、价值覆盖与空缺

[问题 #156](https://github.com/zssggle-rgb/catforge/issues/156) · [能力登记](../../docs/brand-manager-expert-capabilities.md#pr-04) · [市场地图 Skill](../../tools/openclaw/skills/catforge-market-map/SKILL.md#产品布局与覆盖)

在授权品类内，按本品名单、基础市场、同一观察渠道和业务周的价格带核对产品布局。只在同款同题有直接证据时连接 PR-03 的方案和 CI-03 的需求分组。系列使用确认登记，子品牌、机型前缀与商品标题作为独立资料处理。

调用 `catforge_gtm.product_layout.read_product_layout(snapshot, channel, week=..., version=...)`。业务周省略时使用 MR-04 当前周。程序核对 PR-03、CI-03 与 MR-04 的版本、周窗口、SKU 与节点；产物 ProductLayout 1.0 由授权调用方保管。命令行可以返回结构化地图或品牌经理的中文覆盖表。

```sh
PYTHONPATH=.:src python -B -m catforge_gtm.product_layout --release 受权快照.json --channel 专业电商 --report
```

| 状态 | 判断依据 |
| --- | --- |
| `covered` | 在本期本渠道同档范围找到本品，且需求和价值有同款、同题的直接证据。 |
| `no_own_in_observed_band` | 市场已经观察到该组合；在该基础市场的同渠道周表、已分档的本品中未见该档，且当前无待分档本品影响判断。结论限授权窗口。 |
| `observed_gap` | 有已分档本品，但当前同题证据未覆盖该价值与需求组合。仍需核查规格与覆盖的完整性。 |
| `data_unknown` | 本品缺价带、缺市场归属或同题证据不足，优先补证。 |

每个组合的成交按同周同渠道的成员集合去重，保留观察单元覆盖。不同组合可关联同一款，量额分列。重复定位候选保留本品相同市场和价带内的两两交集与并集。共同组合等于并集时标记当前已证组合相同，其他非空交集为部分重叠候选。

通过已有 MCP 回查证据。用同版 `get_product_value_map` 的 `value_code` 与 `view=members` 打开产品原文；用 `get_consumer_map` 的需求分组查同款问题；用 `get_market_size` 核对同周同渠道价格分档及量额。PR-04 无单独 MCP 工具。PI-01、PI-03、PS-03 可复用授权环境中保存的结构和未知范围。
