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

## 哪些人群与场景对应的需求有成交，双方如何回应

`get_consumer_map({"category_code":"REFRIGERATOR","view":"demand_coverage","weeks":1,"limit":5})` 返回 CoverageReport。它沿用 CI-03 的 `consumer_map` 回执，提供独立的 CoveragePage 1.0 结构。省略 `channel` 时各已发布渠道分列。传一个已发布渠道时只列该渠道。可选 `week` 和 1 至 13 周的 `weeks`，多周不判断单周价带。不接受对比周、分组筛选或单维排序。

| 回执位置 | 复核方法 |
| --- | --- |
| `roster`、`missing`、`channels` | 核全体授权型号、角色、市场、缺失问题、各渠道去重分母和逐款实报。无组合的机型保留在 `unclassified`。 |
| `groups[].paths` | 按本款问题节点、适用客群、场景、选择标准、回应序号、卖点及同栏厂家原文回查。联合组键由客群码、场景码和任务或回退关注点编码生成。 |
| `groups[].sales` | 分渠道列关联机型、五项齐备、我品、对手、未证回应、去除一款主力及同档核查。量额各自保留实报格和应报格。 |
| `channels[].overlap`、`tied_totals`、`priority` | 最大交集的一个实例、同排名合计新增和全部并列优先核查档。按 SKU 并集重算，结合 `examples` 核实首页引用。无可比价带时优先项为空。 |

先算全量，再按组合翻页。续页传原条件、`version` 和 `next_offset`，每页可取 1 至 150 组。使用 [collect_coverage_pages](src/catforge_gtm/demand_coverage_report.py) 核实每页请求、签名、顺序及全量键摘要。`examples` 随各页保留，不能重复累计。追问沿用原请求及版本，以原分析编号和原题取回原答。

## 查看两组和指定条件下的覆盖

在 `get_consumer_map` 的 `view=demand` 下传入一个品类。默认末周，`week`、`weeks`、`compare_week` 沿用 MR-04 的业务周窗。所有观察渠道分列，不能传入单一 `channel`。例如以下请求比较两个需求组，限定同题场景，优先看销量。名称仅用于说明参数。

```json
{
  "category_code": "REFRIGERATOR",
  "view": "demand",
  "group_name": "控制用电",
  "compare_group": "节能",
  "path_filter": {"scene": "炎热天气"},
  "metric": "units",
  "limit": 5
}
```

- 首组用 `group` 传已确认的 `task:编码` 或 `concern:编码`，也可改用 `group_name`。后者及 `compare_group` 优先精确匹配，再查至少两字的唯一片段。重名时读取 `insights.clarification` 核对依据和编码，重新提交。未点名时按最大 SKU 交集示例，保留所有并列对。
- `path_filter` 可组合 `audience`、`scene`、`concern` 的通用编码或全名，以及 `value` 的产品利益原文。全部条件须落在同款同题，关注点和利益还须共用适用于该客群的标准。详情页仍列原组成员，筛选结果另见 `matching`、`filtered_market` 与 `filtered_union`。
- `metric` 为 `both`、`units` 或 `revenue`，决定先读哪项。量额均保留实报格数。每个指标仅在本渠道品类分母为正且组内有记录时排名，缺报保留未知。并列各组扣除同一批高位组，合计另取并集。
- 问“冰箱哪些客群的成交规模最大？”用 `{"category_code":"REFRIGERATOR","rank_dimension":"audience"}`，也可用 `scene` 或 `concern` 按场景或关注点看。单维排名覆盖全品类，不同时限定具体组或路径。此时 `market_examples` 和 `comparison` 按所选维度的通用编码定位 `dimensions`，`dimension_focus` 提供一个同题实例。即使该题缺少任务和关注点，已登记的客群、场景仍计入各自的单维范围。省略此参数时按需求组排序。

`structuredContent.insights` 为 DemandInsights 1.1。以下结果在逐页剪裁同题明细之前生成。

| 字段 | 核对方法 |
| --- | --- |
| `dimensions`、`dimension_markets` | 全品类客群、场景、任务、关注点和产品利益各自的关联题数、链接摘要及机型成交。用 `market_index` 查同一组成员，单维信息不可任意组合。不同款的本地利益编码不可通用。 |
| `path_coverage` | 按组依次检查有通用客群、场景、任务、适用关注点、同标准产品利益的题数。查 `example` 的 SKU、题节点、标准及原文，`complete_market` 只统计有完整路径的机型。 |
| `market_examples` | 分渠道及量额看 `order`、`unranked`。各组的 `additional_skus` 和 `current` 表示去掉所有更高组后新增关联的机型及其本期观察量额。并列层合计见 `tied_totals`。与 PR-03 对账时 `evidence_sha256` 和 `evidence_examples` 均沿用 MR-04 的整段查询周窗，包含存在的对照周。 |
| `comparison` | `shared`、`left_only`、`right_only`、`union` 各自重取同渠道同周成交。共有机型中再列 `same_question_skus`。将右组加到左组时仅算右侧独有，不预测增销。 |

总览页长 1 至 20。翻页可换页长，须传原版本，沿用其余条件，按 `next_offset` 顺序取至空。使用 `consumer_map_report.collect_consumer_members` 读取无筛选的完整报告序列，核对成员、周版、同题链接、五维目录与分页连续性。只取首页时只使用服务端全量汇总，不能把页面中的 `members` 当作全品类。详见[本轮交付记录](../../docs/expert-qa/delivery/CI-03.md)。
