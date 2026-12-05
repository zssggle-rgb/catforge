# 品类事实图的配置与实数审阅

空调和冰箱各有一份 `configs/fact-graph/` 下的入口配置，分别指定品类、属性字段、数据表、卖点表的品类条件和图名。`common.json` 集中保存共用的数据映射与期次，`sku-fact-model.json` 定义节点的身份及关系的方向和生成条件。项目内同一品牌编码生成同一品牌 ID；子品牌按登记品牌和子品牌编码联合识别。属性表缺少品牌编码时，SKU 保留来源登记的品牌文字，留待核对映射。

卖点表为 `public.model_point_comparison`。每行记录一个型号在该资料期的厂家表达，按原槽位展开成为可核查的 SKU 卖点表。表内保留核心定位、差异化定位、厂家目标人群和各卖点栏目的原文及顺序。图中这些栏目各有类型。历史卖点来源单独配置，可见的旧记录保留自身日期。

本次审阅以指定月份卖点表中出现的型号为范围。三个已验证的源是卖点表、本款属性表和指定周的零售表。以下命令在三张表同库的只读快照上运行。从空调切换冰箱只修改 `cfg`。正式全源范围另见品类配置和清单中的 `omitted_inputs`。

```sh
cfg=configs/fact-graph/refrigerator.json
set -o pipefail
python3 tools/fact_graph/review.py sql --config "$cfg" |
  psql -XqAt -v ON_ERROR_STOP=1 > source.jsonl
python3 tools/fact_graph/review.py build --config "$cfg" --input source.jsonl --out review
```

使用已授权的只读连接，在私有目录保存 `source.jsonl` 和输出。审阅包包含节点、关系、SKU 卖点表（JSONL 及中文 CSV）和记录覆盖范围与摘要的清单。程序只生成文件，入脑验收在配置和结果确认后进行。
