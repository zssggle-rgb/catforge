# CR-05 双向竞品关系

[业务问题 #175](https://github.com/zssggle-rgb/catforge/issues/175) · [能力登记](../../docs/brand-manager-expert-capabilities.md#cr-05)

先确认品类及完整型号。从我品查对手传 `{"own":"A","view":"both"}`。从竞品反查哪些我品与它竞争传 `{"competitor":"X","view":"both"}`。支持全型号（`lookup:"model"`）、编码（默认）、原榜范围 `top_n`（1–10）及快照锁定 `version`。每次只选一个起点。反查可加 `own_skus` 缩小责任清单。

| 视图 | 我品入口 | 竞品入口 |
| --- | --- | --- |
| 选购关系 `choices` | `choices.rows` 含两端独立的有向边。先显示从我品出发的直接、方案、场景，再列仅来自竞品的入向边。类型内依编码稳定排序 | `matches` 含双向证据并按我品去重。用 `coverage`、`uncovered_own`、`no_link_own` 回查覆盖 |
| 原榜 `rankings` | `rankings.rows` 含至少一向命中的记录及两侧状态。两份 `*_status` 按全部授权竞品统计。两侧分别读原榜名次、并列人数、批次和发布范围 | `comparisons` 按各款我品展开。用 `purchase_questions` 回查有双方证据的购买问题 |
| 合读 `both` | 选购关系和原榜各自保留，可按竞品 SKU 对照 | 原榜在 `rankings` 内，和选购结果口径独立 |

默认 `auto` 优先绑定的选购关系，旧快照可继续用原榜。选购边的 `rationale.decision` 提供购买任务、必需条件、偏好和取舍。阅读前先看 `rationale.anchor` 和 `rationale.peer` 的完整型号及原文线索。两向边有各自的证据，报价限于边所述期间和渠道。选购图类型无榜单名次。按原榜筛选时保留前 N 名边界上的并列与原名次，发布截断及待核单列。

保存 `method_version`、`scope`、`version` 和整份结构化结果，给 CR-07 读取同版边和名单。固定件可按已解析 SKU 或完整型号复查相同结果。要查真实周成交与双品差异，继续使用 T7/T8 并对齐渠道与周次。当前结果说明本版同次选购候选和榜单收录。未命中、超出前 N、缺榜及无证据权限各自保留，购买意愿和转单需额外证据。
