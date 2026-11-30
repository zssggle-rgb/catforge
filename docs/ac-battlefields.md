# 空调价值战场图谱

2026 年 10 月审核快照包含 19 个战场、453 款 SKU、915 组归属与 1,322 条逐渠道依据。每款可同时属于多个战场。范围与原始输入指纹见 [Issue #26](https://github.com/zssggle-rgb/catforge/issues/26)。

生成器读取授权数据环境中的 `图谱输入.json`。其 `profiles` 按战场编码保存名字、购买情境、客群、场景、任务、关注点、卖点、可比机型与匹数、预算及入围条件。`skus` 按型号编码保存本款规格、制冷适用面积、面积来源及全部战场编码。`evidence` 每行对应一个 SKU 在一个渠道入围一个战场，含成交均价、依据类型、原文摘要、来源标识及原图谱引用。`source_hashes` 记录定位、参数、量价、基础图谱、复核规则和名单的 SHA-256。

本期确认版输入 SHA-256 为 `6c89b67c8d867ca8a93f7de6ab279b3a05b5195912921f3e602f58d06c3aa089`。相应的审核版逐渠道证据表 SHA-256 为 `82ecdd940f947b6b82a9085b2339b5185397d20bb67b520b1a23b1b792498eaa`。原始逐款商业数据保存在授权环境。

```sh
python3 scripts/export_ac_battlefield_graph.py "$REVIEWED_INPUT" "$STAGE" --sha256 "$REVIEWED_SHA256"
```

测试脑总入口为 `analysis/ac-battlefields-2026-10`。例如 `wiki/concepts/ac-battlefield-s07` 保存 S07 定义及需求、卖点概念引用，`analysis/ac-battlefield-2026-10-s07` 保存当月成员、区分机型和渠道的价格区间及入围依据。成员页引用既有的 SKU、参数、成交观察和宣传槽位。从 SKU 的反向引用中筛选本期战场成员页，即可获得其全部价值战场。读取成员页时按 SKU 去重，渠道记录保留原粒度。

投递沿用测试脑规范目录的[导入与双向回读流程](ac-claim-family-graph.md)。核验器可直接读取本生成器的清单，逐项比对正文、元数据、正向与反向引用。只按入围关系计数，不分配跨战场销量及销额。
