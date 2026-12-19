# MR-04 市场容量、结构与份额

[问题 #162](https://github.com/zssggle-rgb/catforge/issues/162) · [市场地图](market-map.md) · [冰箱验收](../../docs/expert-qa/MR-04.md)

先用 MR-03 取得基础市场与战场编码。查看 `tools/list` 中的 `get_market_size`。需要授权市场地图及正式周表。

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","week":"26W50","compare_week":"26W49","dimension":"brand"}}
```

也可执行 `python ops/client.py --category REFRIGERATOR --market-size '{"dimension":"brand"}' --report`。

| 需求 | 工具参数 |
| --- | --- |
| 品类概览 | 传品类代码。默认用周表最新一周，按基础市场展示构成 |
| 指定窗口 | `week` 和 `compare_week` 为本期及对比期末周，`weeks` 为每期周数（1–13）。默认对比紧邻本期的等长完整窗口 |
| 细分市场或战场 | `market` 传目录全名，可加一个战场编码到 `fields`。传两个编码可按 `operation` 取交集、并集或两侧差集 |
| 定位资料缺口 | `coverage` 可选 `base_only`、`unassigned`、`conflict`。仅基础市场可同时指定市场 |
| 构成及翻页 | `dimension` 可选 `market`、`brand`、`sku`、`price_band`。明细按观察销额排序，`limit` 默认 5。翻页固定渠道、原版本及筛选条件，取该渠道的 `next_offset` |

`structuredContent` 保留项目、品类、事实快照、图谱版本、周表版本、窗口、成员范围和各观察渠道的指标。每个渠道均可回查 `current`、`previous`、`growth`、`components`。Text 和结构化回执共用同一计算。追问沿用本页参数、版本和 `analysis_id`。

- 量额分别按已知值求和，分别列出已知记录数和预期的机型 × 周数。空白维持未知，源表给出的零保留。观察量额是池内可见量额。
- 份额以所选范围、当期、同渠道内相同指标的观察合计为分母。销额缺失不会影响可用销量的求和。无可用分母或分母为零，份额留空。渠道分别展示，跨渠道合计和渠道份额需要额外确认范围可加。
- 增长取两期同渠道每周都有销量和销额的相同机型，并报告样本数及两期分子分母。前期为零时增速留空。成员按当前冻结地图回看，对比期归属当时是否相同仍待核。
- 每个战场按该场成员计实际成交。交叉对照取交集或并集，并集内每个机型、周、渠道仅计一次。补充机型计入基础市场，缺市场归属或冲突在品类分母内单列。没有分配估算。
- 价带使用指标图公布的固定分界和对应渠道。每个机型、周、渠道按未四舍五入的成交均价分档，缺依据的交易归入未分档。多周中同款可能跨档。价带款数适用于单档覆盖，其合计可能重复。

## 程序复用

```python
from catforge_gtm.market_size import (
    MarketSlice, SizingFilter, channel_sizes, composition, market_members, read_market_study,
)

study = read_market_study(snapshot, SizingFilter(week="26W50"), version=snapshot.version)
members = market_members(study, MarketSlice(market=market_name, fields=(field_code,)))
for channel in channel_sizes(study, members):
    brands = composition(study, members, channel, "brand")
```

研究程序可保存 `MarketStudy` 1.0，其中完整授权 `market_map` 和窗口内去重的 `observations` 可按机型、周、渠道重读，保留证据 ID、来源行或内容摘要。渠道结果的证据摘要按同一列表顺序复核。复用前核对版本、方法、授权、比较窗口和选择条件。
