# CR-05 首次建图、更新和复核

产品经理查询的前三由 [peer_program.calculate](../../tools/category_pipeline/peer_program.py) 统一计算。它保留经营对手原始依据，检查购买目的、产品形态、规格、价格和三款组合，应用已确认的裁决，再复核实际展示的名单。排名和反向验证使用确定性程序，直接模型调用为零。

## 哪些情况需要计算

| 触发 | 实际工作 |
| --- | --- |
| 新品类 | [peer_order](../../tools/category_pipeline/peer_order.py) 在跨品牌小样通过、购买目的和跟踪配置齐备后，处理完整品类。首次候选保留 product-inputs.json 和 product-board.json。刷新任务会等正式授权名单和市场资料合并后再计算一次，跳过前面的候选计算。 |
| 日常价控 | [pool_update.daily](../../tools/graph_refresh/pool_update.py) 检查已登记品类中是否缺榜、已发布的正反向关系是否一致、有没有新入池或身份调整。仅日价变动不触发全品类画像分析。 |
| 周成交更新 | [expert_weekly](../../tools/graph_refresh/expert_weekly.py) 比对每个品类的周数据。窗口和事实均未变化时跳过重排。周次增加时重算受影响的品类，历史事实被改写时单独核对。 |
| 新入池或已确认资料变化 | [category_publish](../../tools/graph_refresh/category_publish.py) 只处理涉及的品类。新增、变价、身份调整可能影响过去从未选中这款产品的其他机型，因此会检查该品类完整候选集合。 |
| 人工复核 | 在已配置的刷新环境运行 `python -B -s -m tools.graph_refresh.boards SITE POLICY --category TV`。SITE 和 POLICY 分别为当前实例配置和已批准的周更新配置。可以重复指定品类。省略品类会计算全部已登记品类。默认仅试算。 |

## 新品类接入

1. 固定项目、品类、事实批次、机型身份、参数和购买目的。原始配置从同批次事实读取，卖点没有提到的配置仍可参加比较。
2. [现用品类定义](../../tools/category_pipeline/peer_rules.json)列出用途、形态、重点和通用字段、规格单位及比例。新通用品类可提供经确认的 comparison_rules，包含 project_id、category_code、reference、review_status 和 rules。通用规则使用 fixed 适配器，可用 substitutes 将不同形态归入同一用途。确认规则、来源表和名单后再登记到自动更新。登记时将规则文件路径和摘要绑定到对应品类。
3. 已封存输入可通过 `run-category DEPLOYMENT --request ORDER` 的 build_product_board 任务重算候选。订单与部署摘要、品类、批次绑定。旧 build_category_graph 只有品牌结果时输出 awaiting_purpose_graph，接到同批次完整 product_inputs 后才生成前三候选。候选不会直接改动查询服务。
4. 发布须使用已批准的品类、市场补证和授权范围。人工发布在同一试算入口增加 `--publish`，执行前确认试算差异和审批依据。发布重新计算并核验输入版本、正反向名单和两套查询服务，回读失败时回退。

## 怎样查重复调用

画像复用检查同一 SKU 的身份、原始依据、模型、任务和完整请求。品类分析从上次已核验的小样和全量批次分别读取回复，按模型、任务及完整输入匹配。请求变化、证据变化或模型变化会重新计算相关请求。摘要冲突中止复用。多人共用的品类任务可能因一款变化而需要重新分析整组。

- 资料重建完成后，工厂任务目录中的 `model-usage.json` 按 SKU 和品类阶段列出发起次数、复用次数、已报告 token。先看 `unchanged_issued`，逐款核对资料未变化但实际发起了模型请求的原因。失败重试也计入发起次数。缺少供应商计量的部分不能推断为零。
- OpenClaw 的批次登记和核收另有调用记录，按阶段检查订单和回执。它们的 token 单独核算。
- 手工试算目录的 `summary.json` 记录前三变化。各品类 `verification.json` 的 quality 记录同品牌集中、规格或价格差距、近价候选和反向验证建议。各类提示可重叠，需结合原始证据及已批准裁决判断。少于三款、身份冲突、正反索引不一致均阻止发布。
