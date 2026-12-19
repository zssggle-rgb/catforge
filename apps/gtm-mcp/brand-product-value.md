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
