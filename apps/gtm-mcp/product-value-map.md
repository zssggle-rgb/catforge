# PR-03 产品价值地图

[问题 #155](https://github.com/zssggle-rgb/catforge/issues/155) · [能力登记](../../docs/brand-manager-expert-capabilities.md#pr-03) · [智能体调用指引](../../tools/openclaw/skills/catforge-market-map/SKILL.md#产品价值地图)

目录按已发布的通用卖点展示产品提供的价值。每项价值可查看本款方案、机型、原文、同范围的观察成交及价带。直接关联的本款选购问题可用 CI-04 核对。

## MCP

从统一 `/mcp/gtm` 的 `tools/list` 确认 `get_product_value_map`。接口需要同版通用卖点图、产品定义、市场归属及授权周表。示例为 `tools/call` 的 params。

```json
{"name":"get_product_value_map","arguments":{"category_code":"REFRIGERATOR","limit":10}}
```

目录给出 `values[].definition.code`。带 `value_code` 可按覆盖款数查看该价值的方案表述，随后用 `view:"members"` 回查授权机型、直接原文、方案和选购问题节点。目录及明细均以 `next_offset` 翻页，保留原参数、`version` 和窗口，下一页的 `offset` 取返回值。省略 `value_code` 查询成员时含未知和补充资料，可逐页核对全品类。追问按原条件提供 `version` 及 `follow_up`。

可用 `week`、`weeks` 和 `compare_week` 指定 MR-04 的同长周窗口。省略时使用授权周表最新周与紧邻前一周。按成交单元的实际均价应用已发布价带分界，缺量额、无分界或无成交的记录保留未分档或未知。

| 字段 | 业务解释 |
| --- | --- |
| `authorized`、`mapped`、`multiple_values` | 授权总机型与直接关联覆盖。一款可同时关联多项价值。 |
| `claim_review_missing`、`no_confirmed_value` | 通用卖点缺审阅与审阅后没有直接证据两类待核。 |
| `selected`、`solutions`、`members` | 选定价值及本页方案或成员；方案基于同款同栏、同一原文覆盖下的 PR-05 解析卖点。同值内明确同名的表述合并，近义和技术同义项保持原样待审。 |
| `intersects` | 两项价值的机型交集和去重并集数量。 |
| `retail[].channel`、`retail[].bands` | 同一已售机型每周每渠道计一次。各行提供量额、有效记录及分母。服务对单个价值或方案独立归集，不累加重叠方案。不同渠道并列展示。 |

## 程序与下游

`catforge_gtm.product_value.read_product_value_map(snapshot, selection, version=version)` 一次返回 ProductValueMap 1.0 全量结构。`ProductValueMap.model_validate_json()` 支持从授权保存结果重读。调用方按项目、实例、品类、来源、图和数据版本、业务窗口及授权范围归档。

PR-01 读取品牌成员及价值、产品方案和证据。PR-04 将方案与本品授权角色、价带及 CI-03 需求图对照。具体选购问题及关联路径可按同版 SKU 和本款节点回查 CI-04。方案呈现的是厂家表达与标称能力，价值成交仅为伴随这些机型的观察规模，购买理由、价值带来的量额贡献和实际收益需独立证据。

## 全图排序和交并

在品类的 `solutions` 或 `members` 视图传 `rank_by` 启用 [分题研究](../../docs/expert-qa/delivery/PR-03.md)。按渠道观察销额用 `revenue`，销量用 `units`，供给广度用 `members`。不传时保留原目录、原字段和追问签名。单渠道、品牌或战场限制不能用于此视图。

```json
{"name":"get_product_value_map","arguments":{"category_code":"REFRIGERATOR","view":"solutions","rank_by":"revenue","weeks":4}}
```

- 按 `value_code` 或唯一 `value_title` 选定价值，排序对象改为该价值的方案。用 `compare_codes` 指定有序的两个价值编码，已选定价值时改用两个方案编号。省略时默认取共现机型最多的一对。
- `analysis.groups` 保留全组索引与机型清单。`analysis.rankings[].rows` 为渠道排序，包含原渠道观察、同款、新增和反向信号。首两行、指定组、首个方向相反的组及当页组可核 `detail` 的价带与例款。`analysis.overlap` 给出共有、合并及左右独有四个范围的机型和成交依据。
- 在同一授权会话，用 `collect_value_pages(first, query, fetch, limit=15)` 按实际页长复读。首件和 `fetch` 返回值均为 `ValueMapReport`，入参为 `ValueMapRequest`。逐页核对查询签名、版本、选中价值、机型和目录顺序。禁止以缺页结果宣称全图排名。
