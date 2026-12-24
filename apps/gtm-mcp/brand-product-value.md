# PR-01 品牌产品价值画像

[子 Issue #153](https://github.com/zssggle-rgb/catforge/issues/153) · [能力登记](../../docs/brand-manager-expert-capabilities.md#pr-01) · [工具调用](product-value-map.md)

使用同一版本 PR-03 产品价值地图，按授权品类的登记主品牌归集价值、产品和方案原文。品牌覆盖分别列出产品数、有直接价值依据的产品数、方案待核款和系列待核款。授权本品身份来自名单，子品牌按登记保留。

## 调用

在统一 MCP 的 `get_product_value_map` 请求中传 `category_code` 与 `brand`。传 `value_code` 聚焦一个已经查到的价值。加 `view=members` 查看该品牌机型和证据。翻页沿用原参数，按 `next_offset` 使用返回版本。完整结构可由授权调用者保存与重读。

```json
{"name":"get_product_value_map","arguments":{"category_code":"REFRIGERATOR","brand":"授权目录中的主品牌原名","limit":10}}
```

| 字段 | 口径 |
| --- | --- |
| `values[].skus`、`solutions` | 本品牌与 PR-03 对应价值和方案的机型集合交集。每款在同价值和同方案内各计一次。 |
| `values[].basis` | `multiple_series` 至少有两个确认系列；`one_series` 当前所有有据产品只指向同一确认系列；`series_unresolved` 现有系列资料不足以做前两项判断。 |
| `members[].series` | 只认可同款已确认字段 `product_series`，回查登记原值、来源和冲突。未发布或缺记录保留待核；型号前缀、子品牌和产品形态均独立呈现。 |
| `longitudinal_evidence` | 本次快照可以核对同一价值由哪些在册产品提供。持续性需用多期同口径产品证据复核。 |

`catforge_gtm.brand_value.read_brand_product_value` 可直接生成 BrandProductValue 1.0；`project_brand_product_value` 重用已取得的同版全量 ProductValueMap，输出包含所有授权品牌成员与原文。由调用方按项目、实例、来源、品类、品牌、数据版本和方法版本保存。PR-02 可用画像确认品牌的产品与系列分母。同版较多在册机型支持一项价值只说明当前覆盖，消费者认知由 CI-02 的独立证据支持。本次隔离验证范围为冰箱。

## 品牌页 1.1

`get_product_value_map` 沿用 `view=solutions` 或 `view=members`。页长 1 至 15。点名用同版的 `value_code`，该值只收窄待比较的价值和支持款明细。全局概况 `value_breadth` 保留主品牌分母，切页时按同一 `brand`、`category_code`、`version`、`view`、`value_code` 带回 `offset=next_offset`。遇到空游标停止。程序可用 `collect_brand_pages` 核对连续性和明细。版本、授权名单或证据有变时重新查询。

| 字段 | 解释 |
| --- | --- |
| `authorized`、`mapped`、`roster` | N 款登记主品牌产品，K 款有直接价值证据。逐款保留型号、角色、系列和原栏。品牌不明的款数另列。 |
| `rows[].supported`、`upper_supported` | M 款直接支持。对比 M/N 与 M/K。K 为零时只报缺口。固定已核资料，假设 N−K 款都能补齐此项，支持数最多 M+N−K。 |
| `top_codes`、`common_codes`、`single_codes` | 同支持数的首位项全部保留。至少 3 款且 M=K 才算有据款共同项。单款特例单列。 |
| `broad_codes`、`rows[].after_removal` | 删去任意一款支持产品，剩余 M−1 至少为 2 且严格超过 (N−1)/2 才列广覆盖候选。 |
| `rows[].widest_solutions`、`examples` | 同一价值按方案标识聚合。例证的 `sku`、`proof_index`、`solution_index` 回到 `roster` 的对应价值原文和方案。无方案时索引为空。 |

`matches` 在方案视图指价值项数，在成员视图指机型数。例证里关联了参数也不代表实测。旧 1.0 页只展示已有发现。新旧页不能混接。详见[交付记录](../../docs/expert-qa/delivery/PR-01.md)。
