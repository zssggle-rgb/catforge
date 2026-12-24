# 品类目标客群

[通用客群 skill](../../skills/catforge-common-audiences/SKILL.md)使用同一批次的逐款五维 JSON、执行记录和运行清单。程序验证每款文件的 SHA-256、品类和事实快照，从已有记录取厂家客群原句、解析客群和购买决策。接入新品类时，在画像配置中以 `common_audiences` 指向该品类的候选分类定义。

部署绑定包含 `profiles`（已核验批次目录）、`output`（私有输出目录）、`decisions`（逐款语义工作单）和 `edition`（审阅版名）。路径相对于绑定文件。按 SKU 和解析客群编号作决定；编号在本款内有效。业务数据和逐批工作单单独随交付物保存。

```sh
python3 tools/audience_groups/audiences.py prepare --config "$PROFILE_CONFIG" --bindings "$BINDINGS"
python3 tools/audience_groups/audiences.py review --config "$PROFILE_CONFIG" --bindings "$BINDINGS"
```

`prepare` 在 `output/inputs/<批次摘要>` 生成全量阅读表、原文证据和工作单模板。阅读全批后定义最多 20 个有实际成员的客群，每类保存编码、定义、边界、选择标准与卖点的可复核表达。按不同品类的选购语境填写这些表达。分类文件中的 `criterion` 和 `point` 同时成立才采用现成的直接回应；`context` 可进一步限定购买语境，`exclude` 和 `exclude_criterion` 排除容易误认的卖点和标准。

把分类文件规范 JSON 的 SHA-256（与共用发布器的 `hash_of` 一致）填入工作单的 `catalogue_sha256`，在 `members[SKU][本款客群编号]` 填归属编码列表。空列表表示保留定位、暂不归类。程序校验所有引用厂家客群栏的解析项均已处理。其他来源的解析人群保留在处置表。可在 `path_reviews` 中以 `SKU/本款客群编号/通用编码/购买问题/关注点/解析卖点` 登记 `include` 和 `reason`；必须有原件中的同款直接路径。可选的 `examples[编码]` 为四项列表，依次指 SKU、问题编号、关注点编号和卖点编号。

`review` 生成完整 Markdown 阅读稿、候选表、按款表、逐项归属、支撑路径、解析客群处置和带 SHA-256 的清单。同款同类只计一次。支撑路径保留选择标准、具体引文、源表定位和适用条件；数量仅表示本批厂家定位和文案支撑的覆盖。相同输入可重复执行，同版异内容拒绝覆盖。更新资料或调整定义后用新版本重算，保留前版。业务确认后可按版本包读取归属和证据。
