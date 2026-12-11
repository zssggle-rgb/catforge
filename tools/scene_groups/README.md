# 品类通用场景候选

本程序读取同一批次的 SKU 解析结果、执行回执及获批客群审阅包。品类画像配置用 `common_scenes` 指向本品类的候选定义文件。程序和[归纳 skill](../../skills/catforge-common-scenes/SKILL.md)供各品类共用。

部署绑定使用 JSON。`profiles` 指定已校验的逐款输入目录，`audiences` 指定获批客群包，`approved_audiences_sha256` 为该包内 `核对.json` 文件摘要。`decisions` 指定工作单，`output` 指定私有输出目录，`edition` 指定候选版名。路径均相对绑定文件。两个命令均通过本地文件运行。

```sh
python3 tools/scene_groups/scenes.py prepare --config "$PROFILE" --bindings "$BINDINGS"
python3 tools/scene_groups/scenes.py review --config "$PROFILE" --bindings "$BINDINGS"
```

`prepare` 校验每款文件及批次摘要，为每个解析场景列出本款原文、购买问题、引用该场景的关注点、直接卖点、比较前提和该题可回查的客群。用 skill 归纳分类，给每类填写编码、名称、定义及边界，再逐项填写工作单。`catalogue_sha256` 使用共用 `hash_of` 的规范 JSON 摘要。归属在 `decisions[SKU][本款场景编号]` 下表示。

```json
{"groups":{"场景编码":{"paths":["Q1/C2/S3"]}}}
```

同款场景可选多类，每类只列适用的直接支撑路径。场景有原文但缺少本类直接卖点时，用空 `paths` 和 `reason` 保留归属。暂不归类的记录写为 `{"groups":{},"reason":"具体原因"}`。每款缺场景时填空字典。

获批客群直接支撑按 SKU、解析客群、问题、关注点、卖点五项精确连接。若同题多客群中只有部分适用于当前处境，在该归属的 `audience_filter[路径]` 记录 `codes` 和 `reason`。若所选客群由本题语境独立支持，在 `context[路径]` 列出 `aid`、客群 `code`、实际 `quote` 和 `reason`。同款定位及原句必须可验证。型号代表例可在 `examples[编码]` 指定两组 `[SKU,场景编号,购买问题,关注点,卖点]`。

`review` 输出候选表、逐款归属、全部 SKU 覆盖、逐路径买点证据、代表例和阅读稿。场景按本款编号计数，SKU 在每类内去重。每种关系保留获批批次、引文及支持范围。同版可重复运行，输入变更时以新版重算。本阶段的结果状态为 candidate，发布由后续程序消费用户确认的版本。
