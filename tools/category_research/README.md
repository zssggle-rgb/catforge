# 品类市场研究调度

在仓库根目录运行，使用 Python 标准库。调度程序直接读取 skill 的编号提纲。执行器每次收到一道题、研究口径、批次 ID 和已用来源编号。它可以用 Codex 读原文和解释本款卖点，也可以用接入搜索和模型的其他工作程序。来源、结果、缺口逐题写入回执。业务研究由执行器完成。

```sh
cfg=configs/category-research/air-conditioner.json
python3 tools/category_research/inventory.py "$FACT_RELEASE" "$cfg" > "$WORK/inventory.json"
runner=tools/category_research/research.py
python3 "$runner" --state "$WORK/state.json" init --config "$cfg" --manifest "$FACT_RELEASE/manifest.json" --inventory "$WORK/inventory.json"
python3 "$runner" --state "$WORK/state.json" next
python3 "$runner" --state "$WORK/state.json" record "$WORK/reply.json"
python3 "$runner" --state "$WORK/state.json" run --worker ./my-research-worker "$WORK/inventory.json"
python3 "$runner" --state "$WORK/state.json" report "$WORK/报告"
```

`$FACT_RELEASE` 为按品类发布的事实包目录，`$WORK` 为本次研究的私有工作目录，先创建它。按题回填时使用 next/record；自动调度时 run 依次将任务 JSON 写到执行器标准输入，读取标准输出中的一条 JSON 回执，错误或超时后可从失败题继续。每次执行器退出即检查回执。资料正文及业务运行产物保存在获准的数据目录。更换品类时修改配置中的范围、代码和分组字段，载入该品类的事实包。每题的回执应包含以下内容。

| 对象 | 字段 |
| --- | --- |
| 回执 | 与任务一致的 run_id、number，status、summary、sources、findings、gaps |
| 来源 | id、title、publisher、location、period、accessed、method；引用相同来源时沿用原编号和定义 |
| 结果 | id、section、title、result、use、kind、confidence、review_status、evidence_refs；按业务补充指标值、单位、期间、分母、型号等结构化字段 |
| 引用 | source_id、locator，如原报告表号或原表行和卖点栏目 |
| 型号对 | compared_by、purchase_question、models，每端保存 brand、model、match_status；本批已匹配时带 sku。核对品牌或子品牌和完整型号，统一 Unicode 兼容写法与字母大小写；出现多个匹配时须核查。代际、标点和后缀保留。 |

结果分区及调研方法见 [研究包约定](../../skills/catforge-category-research/references/research-output.md)。覆盖状态包括已覆盖、部分覆盖、查过但缺证据、不适用，后三者填写具体缺口或理由。新建进度中尚未查的题目会通过 next 继续派发，全部有回执才会发布研究包、报告及覆盖表。相同回执可重放，冲突回执会报错。研究期、快照或提纲更新时，应创建新的工作目录和版本号，保留旧回执供复查。

研究包交付后，把 `市场研究.json` 中的 `field_review` 和被引用的 `knowledge` 交给[属性字段业务注释](../industry_graph/README.md#属性字段业务注释)步骤。完成字段核对后再启动逐款卖点分析。

参数分布保留原值和缺失，周量价按期按渠道汇总，均价按销量加权，分位数以每个 SKU／渠道的周均价按台数展开计算。缺数量或金额、非正销量或负销额行另计。采价与成交统计分别保留。

使用 `research_protocol: 2` 时，`fact_config` 读取同品类事实图的配置字段清单；`inventory.price_bands` 按行业资料的形态、匹数和价带边界计算本批销额分布。行业报告、名单对照和纯数据核对分别留档。

有原词的知识条目提供 `aliases`、叫法性质 `term_scope`、选品判断 `comparison`。品牌项目再提供 `benchmark`，含通用功能 `axis`、比较依据 `basis` 及不同品牌两端 `samples`。每端保存本款 SKU、型号、品牌、原表行与栏、整句、摘自原句的配置或参数 `feature_specs` 和能回查的属性表值 `attributes`。缺可比对象时用 `gap` 说明缺哪项。功能对照与整机竞品独立。程序同时交付术语简表、跨品牌功能对照、源表核对和逐款原文索引。

补到新证据时，更新配置中的版本号，在新的工作路径执行 init 并加上 `--previous 旧进度.json --refresh 10 --reason "补入拆机实测"`。程序验证相同快照、统计范围、型号索引和提纲，继承其余逐题回执并保存来源版本。本期范围或事实快照更新时，按新版输入重新派发全套提纲。
