# CI-03 消费者洞察地图及对应市场空间

[单题 Issue #167](https://github.com/zssggle-rgb/catforge/issues/167) · [隔离回放](../../docs/expert-qa/CI-03.md)

使用 `get_consumer_map` 传 `{"category_code":"REFRIGERATOR"}`。可指定业务周、等长对比期以及需求分组 `group`。翻页沿用 `version` 及 `next_offset`。业务摘要和问答随结果返回。单款详情可用相同版本的 `get_sku_profile` 的 `consumer_demand` 回查。

```sh
python ops/client.py --category REFRIGERATOR --consumer-map '{}' --report
```

内置程序 `read_consumer_map(snapshot, selection, version=...)` 输出完整 ConsumerMap 1.0。授权环境可保存 JSON 并用 `ConsumerMap.model_validate_json` 重读。MCP 的 `structuredContent.consumer_map` 保留全局分母和所选分组资料，逐页返回 `members` 与 `groups[].links`。总览页合并这两项明细后可还原完整地图。

| 字段 | 用途 |
| --- | --- |
| `members` | 全体授权 SKU 的 CI-04 结构，含完整型号、同题人群、场景、任务、标准、产品回应和原文 |
| `groups` | 按共同任务编码分组。未关联通用任务时用同题通用关注点分组。产品价值保留同题直接关联的产品分组原文 |
| `intersections`、`multiple_groups` | 非空分组两两交集及重复覆盖的具体机型。组内每款只计一次，跨组取并集时再去重 |
| `no_questions`、`ungrouped`、`missing_common_by_dimension` | 缺选购问题、缺分组和按问题计的人群、场景、任务、关注点及价值关系缺口 |
| `category_channels`、`groups[].channels`、`ungrouped_channels` | 复用 MR-04 同版、同周、同渠道的观察销量、销额和分母。分组覆盖多组时成交仍保留在各组，汇总按并集重算 |

地图描述产品资料支持的人群、需要与供应对应关系。分组市场空间是所关联机型的渠道观察成交，实际购买动因、偏好强度和人群规模需要相应消费者证据。没有跨渠道可加依据时，联合份额留空。
