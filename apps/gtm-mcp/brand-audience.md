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

不新增品牌 MCP 端点。用现有 `query_monitored_products` 按品类和版本核对目录页，再用同版 `get_sku_profile` 传 `{"sku":"A","profile_type":"consumer_demand","category_code":"REFRIGERATOR","version":"<发布版>"}` 回查 `structuredContent.demand.needs`、`originals` 和完整型号。品牌覆盖数与共同项由完整授权名单的批量程序计算；按一两个代表 SKU 回查只能说明该款。跨品类比较需另行对齐分类和数据版本，本次交付及实证限定冰箱。
