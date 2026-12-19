# CI-01 品牌服务人群画像

[单题 Issue #165](https://github.com/zssggle-rgb/catforge/issues/165) · [隔离回放](../../docs/expert-qa/CI-01.md)

在冻结且获准的发布包上，使用程序 `read_brand_audience(snapshot, brand, version=...)` 或命令生成画像。品牌使用授权目录的登记名称，范围固定到一个品类。用目录原角色区分本品和竞品。品牌待核的机型单列，别名与子品牌需要另外核证。

```sh
python -m catforge_gtm.brand_audience --release "$RELEASE" --category REFRIGERATOR --brand "$BRAND" --version "$VERSION"
```

缺省输出结构化 JSON，添加 `--report` 得到品牌经理简报。结果随授权保存，可用 `BrandAudience.model_validate_json` 重读。资料更新后按新版本执行。

| 字段 | 用途 |
| --- | --- |
| `scope`、`version`、`source_methods`、`editions` | 记录项目、品类、发布版、CI-04 方法和图谱期次 |
| `members` | 此品牌在授权品类中全部匹配的机型，含目录角色、完整型号、原始厂家人群资料和证据编号 |
| `audiences` | 通用人群、去重的机型名单、同题任务与符合该人群的选择标准。按 `cases` 回查机型、选购问题及直接引用 |
| `shared_tasks`、`shared_concerns` | 两个或以上客群各有可核验关联的通用任务或关注点。多个标签可来自同一本款客群，多组机型可重叠 |
| `no_question_skus`、`no_common_audience_skus`、`local_audiences` | 缺少选购问题、缺少通用分类关系、仅列在本款选择标准上的未映射人群 |
| `buyer_profile_status` | 实际买家构成需另有直接证据，此报告仅统计产品所指向的人群和任务 |

## MCP 调用

用 `get_brand_profile` 传 `{"brand":"登记品牌","category_code":"REFRIGERATOR"}`。默认读取 `consumer_audience`。工具返回中文摘要、追问及 `structuredContent.brand_audience`。型号目录和单款证据可分别用 `query_monitored_products` 与同版 `get_sku_profile` 的 `consumer_demand` 回查。

工具每页返回全品牌的汇总与缺口。逐款的 `members`、`audiences[].cases`、`local_audiences` 随页输出。用返回的 `version` 和 `brand_audience.next_offset` 翻页，保持品牌和品类不变；`next_offset=null` 时结束。按顺序合并这三类明细即可重读完整 BrandAudience 1.0。全局计数、覆盖名单、共同任务与共同关注点每页保留同一份。

```sh
python ops/client.py --category REFRIGERATOR --brand-profile '{"brand":"登记品牌"}' --report
```

品牌覆盖数与共同项由完整授权名单计算，单款回查只说明该款。跨品类比较需另行对齐分类和数据版本，本次交付及实证限定冰箱。
