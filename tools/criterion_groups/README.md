# 品类通用关注点审阅

本程序按每款产品每道购买问题的每条选择标准，整理顾客实际比较的对象。输入是已有 SKU 画像和已审定的客群、场景、任务三份明细。归纳规则见[跨品类 skill](../../skills/catforge-common-criteria/SKILL.md)。

品类画像配置的 `common_criteria` 指向本品类的候选定义文件。定义文件包含 `category_code`、`project_id` 和至多 20 项 `groups`，每项填写 `code`、`name`、`definition`、`boundary`。换品类时使用该品类的输入和定义。部署绑定可从 [bindings.example.json](bindings.example.json) 复制。三个上游摘要均取各自已确认目录中 `核对.json` 的文件 SHA-256。相对路径以绑定文件目录为起点。

```sh
python3 tools/criterion_groups/criteria.py prepare --config "$PROFILE" --bindings "$BINDINGS"
python3 tools/criterion_groups/criteria.py review --config "$PROFILE" --bindings "$BINDINGS"
```

`prepare` 核对原画像、批次与上游文件，生成逐款标准依据和空工作单。用 skill 读依据、归纳定义并填写工作单。每个条目用购买问题编号、原关注点编号与题内标准序号共同标识。同款同题即使重复引用同一关注点，也保留各自的直接回应和比较前提。独立原关注点以空问题编号和序号 0 标识。

工作单保留模板里的来源信息。`catalogue_sha256` 为定义文件规范 JSON 的 SHA-256（键排序、UTF-8、无多余空白）。每项填写各候选编码和该项采纳的本题直接卖点，例如：

```json
{"groups":{"CAPACITY":["S2"],"EASE":[]},"reasons":{"CAPACITY":"S2 给出了这道题要求的容量值。","EASE":"本题提出操作负担，现有卖点只说明容量。"}}
```

无法归属的填 `{"groups":{},"reason":"具体原因"}`。如已核上游路径对本项涉及的具体指标仍有歧义，可在 `exclude_paths[编码]` 中逐项填写 `sid`、从该直接卖点下复制的 `path` 以及 `reason`。程序保留待核关系，仅从本项汇总中扣除。可在 `examples[编码]` 指定有本组直接依据的一对 `[SKU,标准键]`。

`review` 生成按去重 SKU 数排序的候选表、逐款归属、逐项卖点依据、逐款覆盖、缺口与待核、原标准无直接回应六张 CSV，以及带源批次、skill、定义、工作单和结果文件摘要的回执。明细保留原始限制、各项卖点的厂家引文和已关联参数。关注点数按款与原编号去重，选择标准数按出现次数计；复合标准可进入多个组，分组之间的计数允许重叠。

逐款归属的“证据可信度”说明本款有无直接厂家材料，取“本款直接依据”“缺直接依据”“未归属”。实际性能、测量条件及数值能否横向比较，须同时阅读“支持范围”。

工作单、定义和回执随审阅版一起保存。相同版次可以重复生成相同内容。输入、定义或处置变化时重做工作单并使用新版次。输出状态为 `candidate`。业务确认后交入图程序发布。
