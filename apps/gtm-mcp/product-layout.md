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

## MCP 直接读取

统一入口 `get_consumer_map` 支持 `view=layout`。指定品类、已发布渠道和可选业务周。默认展示覆盖表，切换 `section=members` 查看机型与证据节点，切换 `section=overlaps` 查看定位重叠的两两交集。布局页最多 150 条，返回 `next_offset` 时使用同版、同渠道、同周和同专题翻页。

```json
{"name":"get_consumer_map","arguments":{"category_code":"REFRIGERATOR","view":"layout","channel":"专业电商","section":"coverage","limit":15}}
```

`structuredContent.product_layout` 内含全局覆盖状态、授权成员数、未知范围和当前专题的分页记录。三个专题全部翻页后可重建 ProductLayout 1.0。通过同版 `get_product_value_map` 的 `value_code` 和 `view=members` 回查产品原文，通过需求地图查同款问题，通过 `get_market_size` 核对价格分档及量额。PI-01、PI-03、PS-03 可复用授权环境中保存的结构和未知范围。

## 分角色核查与优先项

```json
{"name":"get_consumer_map","arguments":{"category_code":"REFRIGERATOR","view":"layout","channel":"专业电商","section":"coverage","layout_insights":true}}
```

授权品类全表先核查，明细按专题分页。一次只传一个周表渠道与一个业务周，周省略时用最新周。不接受指定组、多周或对比周。缺价带时允许读取已发布周表渠道，保留量额缺报和同题供给，停止判断同档缺位及定位重合。

- `analysis` 为 LayoutAnalysis 1.1。按 `roster` 核对身份、系列登记、归属及价格证据。用 `groups[].own/reference` 作下标读取 `observations` 中的机型集合、当前量额、各自覆盖和 MR-04 证据摘要。`authorized_market` 是本次授权分母，`supply_union`、`priority_union`、`unlinked_demand` 各指独立去重集合，彼此可能重叠。
- `groups` 先按原覆盖表给同档组合，再列 `unbanded` 同题画像。后者不进价带状态统计。`priority` 按有共同条件的参考机型销额降序，并列同基准扣除前序并集。`checks` 列待核本品、相关组合及仅余该款待核的数量。`cases` 可反查问题、选择标准、直接卖点节点、同栏原文及逐款核查理由。`overlap` 给交并比最高的同档本品对、各自独有及扣除其余同档本品后可能失去的组合。
- 用 `product_layout_report.collect_layout_pages(first, query, fetch, limit=150)` 分别校验三个专题。传首页 LayoutReport、原 ConsumerMapRequest 和同授权读取函数。固定版本与条件，按每次返回的 `next_offset` 继续，允许切换页长。缺页、错版、错序或回执摘要不符时停止。
- 默认不请求扩展字段，保留原请求及回执结构。推荐追问沿用原查询、版本、`analysis_id` 与问题全文，更换条件须重查。
