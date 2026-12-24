# SKU 解析卖点入图

此入口直接读取选定批次已保存的分析 JSON 和执行回执。SKU 的卖点条目取自 `items`，厂家原文取自每条卖点的 `evidence`，本款属性连接取自 `relations` 中已有的“关联本款参数”。某项卖点只关联了厂家原文，就只发布这项来源关系。程序按项目、品类和事实快照核对引用后写入配置指定的团队脑，模型调用次数为零。

## 配置与执行

画像配置通过 `parsed_graph` 指向共用图配置，通过 `category_research_config` 引用研究、字段字典及事实配置。部署绑定使用 JSON，可填写以下内容。路径相对于绑定文件，`data_root` 是复用画像配置中的 `output`、`research` 相对路径时的数据根目录。

| 字段 | 含义 |
| --- | --- |
| `publication`、`skus` | 单款或小范围写 `trial` 并显式列出 SKU。试跑有独立的当前版本入口。完整品类发布用 `category`，程序核对是否覆盖事实包的整个名单。 |
| `profiles` | 选用的已有批次目录，包含运行清单、逐款执行记录与五维分析。连接依据以该目录中的结果版本和摘要为准。 |
| `research` | 批次清单登记了字段字典时，读取同版研究与字典并验证摘要，为已有参数边带上字段说明。早期未登记字典的批次直接按已保存的厂家引文、参数原值和关系证据入图。 |
| `facts`、`packages` | 已发布事实包的目录和新图包保存目录。 |
| `edition`、`previous` | 本次版本名。第一次发布可省略 `previous`，更新已有入口时填上个包的 `batch_key`。 |
| `target` | 已登记的目标脑配置，含预期实例 ID。来源和预期脑名沿用事实图配置，可在绑定中指定。 |

接入新品类时，品类画像配置引用对应的品类研究和事实配置，并继续引用共用的 `parsed-selling-points.json`。在部署绑定中填写该品类的已有结果目录、对应事实包、版本和目标脑。SKU 名单来自配置选定的运行清单。图名和图编码由配置中的品类名称与编码生成；各品类使用同一程序和三类业务关系。

### 日常更新

在仓库根目录执行一条发布命令。它根据绑定读取已有 SKU 结果、核对原件摘要、生成版本包，随后写入目标脑。程序仅写入缺少的页面和关系，完成自检后切换当前版本。重试同一批次时沿用同一绑定。上游数据更新后，在绑定中指定新输入、版本名和前一版标识。

```sh
python3 tools/parsed_graph/parsed.py publish --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --timings
```

`--timings` 可省略。启用后标准输出包含 `timings_seconds`。其中 `prepare` 是读取输入并组包（指定归档包时为载入包），`native_write` 是提交缺少的页面和关系，`publish_other` 包含目标连接、等待发布锁、自检、当前版本切换及回执处理，`total` 是合计秒数。耗时只在本次命令输出中显示。输入冲突或写入失败时命令以非零状态退出。

### 按需操作

预览版本包用 `build`，迁移或回放已有版本用带 `--package` 的 `publish`，独立复核用 `verify`。查询单款用 `query`，需要逐款对照原 JSON 时用 `audit`。

```sh
python3 tools/parsed_graph/parsed.py build --config "$PROFILE_CONFIG" --bindings "$BINDINGS"
python3 tools/parsed_graph/parsed.py publish --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/parsed_graph/parsed.py verify --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/parsed_graph/parsed.py query --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE" --sku "$SKU"
python3 tools/parsed_graph/parsed.py audit --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE" --report-dir "$REPORT_DIR"
```

## 证据与回查

| 查询方向 | 可回查的内容 |
| --- | --- |
| SKU → 有解析卖点 → 解析卖点 | 同款条目编号、名称、含义、主次、厂家明示或归纳、行业知识编号、候选状态与结果版本。 |
| 解析卖点 → 提炼自 → 厂家原文 | 定位、目标人群或原始卖点的事实编号、原表、行、栏目和精确引文。同一栏的多个引文保存在同一条关系上。 |
| 解析卖点 → 关联本款参数 → 参数 | 已核验的参数原值、源表、字段解释边界及原始关系引用的证据。查询可区分卖点的来源栏目与参数关系实际引用的栏目。 |

`query` 读取指定版本的真实页面和关系，从 SKU 返回全部解析项，再从厂家原文和参数反查解析项，逐边比对归档证据并报告是否为当前发布版本。原表只登记功能有无时，具体技术和效果仍回查本款厂家说明。

`audit` 对当前发布版本执行只读验收。它校验运行清单和逐款原 JSON 的 SHA-256，在测试脑按起点和终点分别读取关系，再逐款核对卖点编号与内容、厂家栏目与引文、属性原值、关系的证据引用和适用条件。`逐款核对.csv` 保留原件、正查、反查的数量及各款差异原因，`核对汇总.json` 给出总数与差异名单。成功退出表示清单中的每款均通过。缺少参数关联的卖点按原件保留。

本款条目编号只在该份分析结果内有效。身份包含品类、事实批次、SKU、结果摘要和本款编号。修订上游结果后另出版本包，沿用现有事实页。相同版本可重复发布，无需重跑模型。迁移测试脑时先恢复相同的事实包，再用归档图包发布与核验。
