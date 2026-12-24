# 发布品类用户任务图谱

使用品类画像配置和一份已确认的[用户任务审阅包](../task_groups/README.md)，共用同一个发布入口。程序核对任务定义、逐款归属、关系依据、SKU 覆盖和缺直接卖点五张表。部署者在[绑定文件](bindings.example.json)填写已确认版本的 `核对.json` 文件 SHA-256、事实和三个上游图谱的归档路径、发布目录及目标脑登记文件。品类配置的 `task_graph` 指向共享图名、图编码及来源模板。所有部署相对路径相对于绑定文件。

| 起点 | 可查内容 |
|---|---|
| 品类、通用任务 | 任务定义、边界、关联 SKU 和逐款原任务。SKU 与通用任务之间保留所有贡献该归属的任务编号 |
| SKU、本款解析任务 | 全部原任务、厂家引文、归属理由、原场景、原直接卖点、比较前提、缺失说明 |
| 已确认的任务归属 | 直接回应这一目标的本款解析卖点，具体到购买问题的客群，及对应的使用场景。每条证据标明 SKU、原任务和通用任务编码 |
| 通用场景、客群、本款解析卖点 | 从已有页面反查有证据的任务。可继续从解析卖点追到厂家原文、本款属性，从原场景查其既有的通用场景归属 |

按配置运行以下命令。首条返回不可变归档目录，作为后续命令的 `PACKAGE`。发布和核验使用登记文件固定的脑实例和来源，在目标写锁内检查解析卖点、客群、场景图的当前版本。

```sh
python3 tools/task_graph/task_graph.py build --config "$PROFILE" --bindings "$BINDINGS"
python3 tools/task_graph/task_graph.py publish --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/task_graph/task_graph.py verify --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/task_graph/task_graph.py query --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE" --sku "$SKU" --code "$CODE"
```

`query` 支持从 `--code`、`--sku`、`--scene`（通用场景）、`--audience` 或 `--sku ... --point ...` 进入，原任务使用 `--sku ... --task ...`。指定通用任务时仅返回该归属的证据，单查本款卖点还能看到它作为原任务支撑或比较前提的角色。按客群或场景查到的记录保留关系类型、问题、标准、解析场景编号、客群编号和原依据，复合任务的各项归属分别可查。

`verify` 对照获批表读取任务页、SKU 归属和逐行关系证据，并沿两个方向核对归档的所有边。同包可重复发布。换版时填写新 `edition`、获批摘要和当前批次的 `previous`。换脑时先恢复同批事实及三个上游归档，再用新目标配置重放任务包。本程序不需要 LLM。
