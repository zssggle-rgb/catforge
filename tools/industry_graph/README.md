# 行业品类知识图谱

以市场研究包解释品牌术语、跨品牌的可比功能、参数和市场分组。型号、品牌、本款卖点和参数值引用指定批次的 SKU 事实图。业务含义保存在 CatForge 节点及关系证据中，发布器沿用团队脑现有的原生页和关联接口。

## 配置和输入

品类沿用 `configs/category-research/<品类>.json` 的 `scope` 和 `fact_config`，增加 `"industry_graph": "industry-graph.json"` 即可使用公共配置。图名、图编码支持品类变量。运行环境用私有 JSON 文件覆盖所需选项，通过 `--bindings` 传入。相对路径以该文件所在目录为准，公共配置也支持环境变量。

| 配置项 | 用途 |
| --- | --- |
| `research` | 同版 `市场研究.json`，包括来源、结论、行业与样本口径、覆盖和缺口。Markdown 是同版阅读稿。 |
| `sku_index`、`facts` | 逐款原文索引 JSONL 和已发布事实图包目录。程序逐款核对全部原文与事实批次。 |
| `interpretation` | 当前研究包的释义文件。由调研执行器按下节产出，约定适用于各品类。 |
| `packages` | CatForge 保存不可变版本包的目录。包含节点、关系、事实引用证明、来源摘要、待核清单和清单文件。 |
| `target` | 已登记的团队脑部署配置文件，包含预期脑 ID。默认沿用事实图配置指定的目标环境变量。 |
| `expected_target_name`、`source_id` | 默认继承事实图的目标脑名和数据源。迁移时可在部署绑定中显式指定。 |

在获准的脑部署环境从仓库根目录运行。下面的 `CF_CATEGORY`、`CF_BINDINGS` 分别是所选品类和部署绑定文件路径。

```sh
python3 tools/industry_graph/industry.py review-template --config "$CF_CATEGORY" --bindings "$CF_BINDINGS" > review-draft.json
python3 tools/industry_graph/industry.py build --config "$CF_CATEGORY" --bindings "$CF_BINDINGS"
python3 tools/industry_graph/industry.py publish --config "$CF_CATEGORY" --bindings "$CF_BINDINGS"
python3 tools/industry_graph/industry.py verify --config "$CF_CATEGORY" --bindings "$CF_BINDINGS"
```

## 释义文件怎样生成

`review-template` 只读研究 JSON，返回本版研究摘要和逐条待解释的编号。调研执行器通读整款卖点和对应外部资料，填写模板，保存为 `interpretation` 指向的文件。SKU 清单、品牌字典、参数值与资料目录在原包各维护一份。正式发布前所有 `pending` 都需处理。

- `records.<研究编号>.statements[]` 每项有稳定的 `key`、`origin` 和 `sources`。使用原研究的 `result`，也可用 `field` 引用指定字段，或用 `text` 拆出独立结论。`external` 指外部资料，`fact` 指本批事实，`catforge` 指本批分析或计算。每项来源都须能在该条研究中找到具体位置。通过 `fields` 引用期间、样本、分母等原字段。
- 术语用 `concepts` 标记所解释的功能或指标。已有双型号功能对照时，`technologies` 依原研究两端顺序给出各自的技术名，`axis` 可指定共同功能。发布程序核对两个 SKU、原表行、栏目、原句片段及各自的配置值。
- 公开型号对照用 `external_statement` 指定公开比较的结论，比较者和购买问题取自原研究。价格分布按原研究提供的分组、金额和分母核算。单纯核对覆盖量的记录填 `skip` 并说明原因，进入版本审阅清单。
- `mentions[]` 保存已理解的原文片段，每条列 `term`、`sku`、`row_id`、`slot` 和 `excerpt`。上下文有不同含义的同名词分别处理。关系可以从原句查词义，也可以从词义查到原句。

## 属性字段业务注释

**使用顺序为品类市场调研 → 属性字段业务注释 → 逐款 SKU 卖点分析。** 这一步回答“属性表这个字段记录了什么、可以用它支持哪类判断”。同一品类的所有型号共用一份字段字典。程序定义与空调验收见 [Issue #44](https://github.com/zssggle-rgb/catforge/issues/44)。

| 环节 | 输入、操作和交付 |
| --- | --- |
| 编写释义 | 取已交付的 `市场研究.json` 中的 `field_review`、关联的 `knowledge` 和事实配置的 `sku_attributes.parameter_fields`。按源字段代码维护业务名、含义、解释边界和确认状态，保留来源及缺值口径。单位、零值含义或厂家术语的适用范围缺依据时，写明待核部分。 |
| 配置与核对 | 品类研究配置用 `field_dictionary` 指向字典，用 `fact_config` 指向事实配置。[共用读取程序](../category_research/field_dictionary.py)核对品类、项目、源表、字段全集和行业知识引用。验收时逐字段对照研究记录，确认每个已登记的字段都有释义，或写明已知范围和待核原因。 |
| 供卖点分析使用 | 品类画像配置通过 `category_research_config` 引用上述研究配置。[SKU 批处理](../sku_profiles/README.md)读取核对后的字典，仅将本款实际参数及相应释义送入分析，运行清单记录字典版本和 SHA-256。具体卖点与参数的关系由逐款分析结合厂家原文判断。 |
| 供图谱查询 | 行业图工作单用 `field_dictionary_version` 锁定该版字典。按上文命令构建、发布并回读“品类 → 字段定义”和“SKU 参数值 → 字段定义”。字段缺值时仍可查定义，图中仅连接已有的型号取值。 |

换品类时沿用这套程序，配置该品类的研究包、事实配置与字段字典。数据更新时，沿用含义仍相同的释义，复核新增、改义及研究依据变化的字段。字典内容修订后更新字典版本，行业图另出版本包，后续画像使用新批次目录。历史释义工作单和归档包可按原口径回放。

## 发布、更新和迁移

首次发布前，目标脑须已有相同事实页，程序会逐个比对内容摘要。随后写入新知识、回读校验全部节点和关系，并从团队客户端双向查一条实际关系。校验通过才切换稳定入口，回执返回 `current_entry`、实际脑 ID、读回数及新增数。使用入口里的 `entry` 读取当前版本。图包沿用研究包的审阅状态。

同一版本重复运行会补齐中断部分。修改研究、事实或释义后另设 `edition`，在释义文件的 `previous` 填当前版本的 `batch`。可用 `changes --package 新包 --previous-package 旧包` 检查新增、撤下、修改的节点、涉及的研究记录和证据直接定位的 SKU。各命令共用相同的品类和部署配置。

GBrain 搬迁时，先在新脑按依赖顺序恢复同一事实图包，再向新目标用 `publish --package 版本包目录` 和 `verify --package 版本包目录` 回放并读回。在空目标可选定起始版本恢复。已有当前版本的目标按前序批次切换。回放行业包需要品类配置和目标配置，原始数据库与研究文件可离线。
