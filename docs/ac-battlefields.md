# 空调价值战场图谱

2026 年 10 月审核快照包含 19 个战场、453 款 SKU、915 组归属与 1,322 条逐渠道依据。每款可同时属于多个战场。范围与原始输入指纹见 [Issue #26](https://github.com/zssggle-rgb/catforge/issues/26)。

## 从原始 SKU 事实计算归属

`scripts/match_ac_battlefields.py` 是匹配入口。仓库内的 `scripts/ac_battlefields/profiles.json` 保存本期 19 个市场的画像和基础语义规则。匹配器按渠道用未取整的成交均价检查预算，并检查机型、匹数、客群与具体宣传。S07、S08、S18 另外检查本款购买定位。空间适配、入门配机推定与同型号官方补证均保留各自的来源。每个渠道独立检查全部 19 个市场。

在授权环境准备 UTF-8 JSON 输入清单。下列路径可相对于清单文件，也可传绝对路径。

```json
{
  "period": "2026-10",
  "positioning": "数据/空调10月完整定位与卖点来源对照.csv",
  "parameters": "数据/空调453款_本款参数原表.csv",
  "trades": "数据/空调453款_型号与量价.csv",
  "audience": "图谱/客群",
  "demand": "图谱/场景任务关注点",
  "claims": "图谱/卖点",
  "supplements": "本期型号补证.json"
}
```

三个图谱目录各含 `manifest.json`，需求和卖点目录还提供清单列出的 Markdown 页。型号补证文件与定位及参数原表以 SHA-256 绑定。`records` 以 SKU 编码为键，每项指定准确的 `model`，按已有核查加入 `mixed_claims`、`unknown_hp`、`form`、`retail_size`、`size_options` 或附来源的 `claims`。审核批次使用随该批数据保存的原文件。

```sh
python3 scripts/match_ac_battlefields.py --inputs "$INPUTS" --output "$OUT/all.json" \
  --verify scripts/ac_battlefields/review-2026-10.json
python3 scripts/match_ac_battlefields.py --inputs "$INPUTS" --output "$OUT/one.json" --sku "$SKU"
```

`skus` 给出每款的战场清单和逐渠道的 19 项判定，`evidence` 给出入围的成交价、依据类别、原始出处和理由。单款模式仍使用整批 SKU 的价格计算同渠道、同匹数低价四分位。首次试算保存为候选。全量核验模式比对输入指纹、每个 SKU 的确切归属以及逐渠道证据表的全部八个字段，成功后在结果上标记与审核版一致。

“原图谱及宣传”归属同时保留购买情境及其来源槽位。一款 SKU 在两个战场共用一条卖点时，可分别核查各自的购买情境。

默认运行匹配器生成新一版候选。其 `entry_contract` 为 `ac-purchases-v1`，`purchase_profiles` 保存实际使用的画像维度、购买理由和边界。每条入场证据的 `purchases` 记录理由编码、名称、主打或兼顾、原文、来源、已关联子任务及卖点主题。竞品程序按这份全量输出找同场成员并比较共同理由。新方案将 S05 称为「家庭房间长期使用与舒适升级」，须举出具体改善依据。S15 区分大空间覆盖与一般风量，S16 区分新风换气与室内净化、选配功能及风道宣传。

传入历史审核文件复现原有八列证据及名单。新的购买理由回执另外绑定逐渠道全部理由及原文的指纹。只在独立复核后将新结果标记为审核版。

2026 年 10 月，453 款、668 个 SKU 与渠道组合共检查 12,692 次，得到 915 组 SKU 与战场归属和 1,322 条渠道入围依据。审核清单只在运算后用于校验结果。其他月份须提供对应批次的数据、画像及补证后另行验证。

## 将审核结果导出为图谱

导出器读取授权数据环境中的 `图谱输入.json`。其 `profiles` 按战场编码保存名字、购买情境、客群、场景、任务、关注点、卖点、可比机型与匹数、预算及入围条件。`skus` 按型号编码保存本款规格、制冷适用面积、面积来源及全部战场编码。`evidence` 每行对应一个 SKU 在一个渠道入围一个战场，含成交均价、依据类型、原文摘要、来源标识及原图谱引用。`source_hashes` 记录定位、参数、量价、基础图谱、复核规则和名单的 SHA-256。

本期确认版输入 SHA-256 为 `6c89b67c8d867ca8a93f7de6ab279b3a05b5195912921f3e602f58d06c3aa089`。相应的审核版逐渠道证据表 SHA-256 为 `82ecdd940f947b6b82a9085b2339b5185397d20bb67b520b1a23b1b792498eaa`。原始逐款商业数据保存在授权环境。

```sh
python3 scripts/export_ac_battlefield_graph.py "$REVIEWED_INPUT" "$STAGE" --sha256 "$REVIEWED_SHA256"
```

测试脑总入口为 `analysis/ac-battlefields-2026-10`。例如 `wiki/concepts/ac-battlefield-s07` 保存 S07 定义及需求、卖点概念引用，`analysis/ac-battlefield-2026-10-s07` 保存当月成员、区分机型和渠道的价格区间及入围依据。成员页引用既有的 SKU、参数、成交观察和宣传槽位。从 SKU 的反向引用中筛选本期战场成员页，即可获得其全部价值战场。读取成员页时按 SKU 去重，渠道记录保留原粒度。

投递沿用测试脑规范目录的[导入与双向回读流程](ac-claim-family-graph.md)。核验器可直接读取本生成器的清单，逐项比对正文、元数据、正向与反向引用。只按入围关系计数，不分配跨战场销量及销额。
