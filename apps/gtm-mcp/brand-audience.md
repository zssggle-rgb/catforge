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

### 品牌未能确认

只按当前授权品类的完整登记名匹配，不按后缀或别名扩大取数。非空品牌在该范围内未匹配时，工具返回 `isError` 和固定提示“所选品类的授权目录中没有该品牌，请核对品牌登记名称”，无画像数据。客户端应请用户核对品牌全名和品类。版本不符、授权或图包异常不使用这条提示。已匹配品牌但没有可归类的客群时，仍按原合同返回覆盖情况和待补资料。

## 品牌经理回答

`get_brand_profile` 的 `brand_audience` 仍可逐页还原 BrandAudience 1.0。新增 `coverage_comparison`（CoverageComparison 1.1），按本次授权全量计算。可选 `audience_names` 传一至两个确切客群名称或编码，保持目录分母不变。名称有歧义、同一组重复指定或没有对应记录时停止，不能自行换成另一组。翻页和追问均保留该参数。

| 字段 | 复核方法 |
| --- | --- |
| `roster`、`classified`、`unclassified`、`missing_models` | 客群 SKU 并集与缺归类名单互斥、并满授权目录。缺选购问题是缺归类的子集。未映射的本款人群按关系条数另记。 |
| `groups` | 按组内去重款数降序，并列同级。比较已归类和全部授权两个分母。去掉任一支持款后仍至少有两款且严格过半才是产品布局的主打候选，保留删后分子、分母。其他多款只说可覆盖，单款只举例。 |
| `groups[].example` | 按 `group_index` 找原客群，再按 SKU、选购问题节点和本款人群编码找同题记录。优先本款人群有厂家原文的例子，再按通用任务的支持款数、同题资料和稳定键选取。随例保留同题对象、任务节点和对应原文的证据编号，允许代表款位于其他页。无可用原文时明示缺口。 |
| `focus`、`pair` | 默认对照首组和覆盖排序中首个通用任务集合不同的组，若没有差异则用次组。点名优先。用两组编码集合分别取任务、关注点的交差集。共享项先比较两侧较小的支持数，再比较合计，单侧项看本侧支持数，同分依编码。按对应组的 `tasks`、`concerns` 查回去重名单。 |
| `tag_buckets`、`overlap_with_leader`、`exclusive_skus` | 分别记录机型标签数分布、与首组的交集和仅本组记录的机型。选中两组的交集及同款同题共标另见 `pair`。重复标签不增加覆盖人数。 |
| `challenger_ceiling`、`lead_at_risk` | 把所有未归类款计入次组，若可能追平或超过首组，仅陈述已知款的排序。仅有一组时另一组从零算起。没有可归类款时不作检验。 |
| `presentation_digest` | 规则版的正文、原始问答、引文、摘要、缺口、分析编号、比较表和分页表头的校验值。用于跨语言发现替换，授权以受信 MCP 原始回执为准。 |

## 同品牌的联合查询

在原画像参数上显式传 `joint=true`，可选 `weeks`（默认 1，最多 13）、`week`、`compare_week`、`channel`、`market` 和 `compare_brand`。限定的是成交范围。客群与价值按全品牌，故不与 `audience_names` 同传。未开启时沿用原画像回执和编号算法。

```json
{"category_code":"REFRIGERATOR","brand":"容声","profile_type":"consumer_audience","joint":true,"channel":"专业电商","weeks":4}
```

[BrandJoint 1.0](src/catforge_gtm/brand_joint.py) 的 `sources` 保留本版分项查询、路径和分析编号。`leaders` 记录全品牌覆盖首位和并列。每个渠道可查 `scope` 首查市场，只有未限定市场时才给 `category` 全品牌成交，`values[].related` 是相关款，`same_question` 是其中有同题依据的机型，`union` 是去重集合，`trials` 保留逐一试删结果。品牌内结构 `structure_pct` 与市场份额 `entry.row.position.brand.revenue_share_pct` 分开。先比对范围和原件，再按原联合分析编号追问。详见[联合交付](../../docs/expert-qa/delivery/wave-4.md)。

同版详情用 `get_sku_profile` 的 `consumer_demand` 回查。跨品类比较、真实买家占比和品牌策略须另行取证。见[分题验证](../../docs/expert-qa/delivery/CI-01.md)。
