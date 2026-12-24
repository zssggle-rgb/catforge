# 从 SKU 解析结果归纳品类用户任务

用[通用任务 skill](../../skills/catforge-common-tasks/SKILL.md)处理逐款任务。品类画像配置通过 `common_tasks` 引用品类定义文件。部署绑定分别指定 `profiles`、`audiences`、`scenes`、两份已确认清单的 `approved_audiences_sha256` 和 `approved_scenes_sha256`、`decisions`、`output` 和 `edition`。相对路径按绑定文件所在目录解析。

```sh
python3 tools/task_groups/tasks.py prepare --config "$PROFILE" --bindings "$BINDINGS"
python3 tools/task_groups/tasks.py review --config "$PROFILE" --bindings "$BINDINGS"
```

`prepare` 读取画像执行清单并校验每款解析文件、厂家引文和两个上游批次，生成逐款任务依据和工作单模板。skill 依据这些材料拟定至多 20 项定义并填写工作单。品类定义有 `category_code`、`project_id` 及 `groups`，每组有 `code`、`name`、`definition`、`boundary`。工作单填入定义文件规范 JSON 的 `catalogue_sha256`，保留输入批次字段。

下面是一款产品一条原任务的工作单值。多个归属分别选择本款直接卖点并说明理由。仅有原生任务、没有直接卖点时，可单归属并填写 `gap`。未归类用空 `groups` 和 `reason`。原边存在但不足以支撑候选目标时，在归属中选择空 `points` 并说明原因。

```json
{"groups":{"FOOD":{"points":["S2"],"reason":"本款该项承诺直接回应保鲜时长。"}}}
```

对同一购买问题、任务关联的标准及任务直接卖点，客群按已确认的逐款客群路径回配。场景还需本款“场景对应任务”关系及已确认场景路径。语境客群随原路径带出。若原场景与任务已有直接边、归属语义明确但没有共同标准，可在该任务归属的 `scenes` 提供 `uid`、`code`、本款 `quote` 和 `reason`。比较前提按每条前提自带的目标任务编号保留。工作单的 `examples[code]` 可以指定一个真实的 `[SKU,任务编号,卖点编号]`。

若本题直接表达了某类人群的需求，可在该任务归属的 `audiences` 中填 `qid`、`aid`、`code`、问题原句 `quote` 和理由 `reason`。程序核对原任务是否在该题、该题是否指向这个本款客群、该客群是否确有获批定位。这种关系即使缺卖点也可成立，独立标记为“本题需求对应客群”。

`review` 逐条核对引用，生成候选表、逐款任务归属、全 SKU 覆盖、关系依据、原任务缺直接边清单和哈希回执。各类中的任务按 SKU 与原编号计，型号在类内去重，相同客群或场景的覆盖数也在类内按款去重。输出为 candidate。私有归属工作单随审阅包保存，数据更新后重新 prepare，按新摘要复核归属再生成新版本。
