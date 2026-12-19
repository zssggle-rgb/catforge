# CS-01 单款卖点调整方案

[问题 #191](https://github.com/zssggle-rgb/catforge/issues/191) · [能力登记](../../docs/brand-manager-expert-capabilities.md#cs-01)

品牌经理在确定目标机型和选购关注点后，可以比较首位候选、辅助信息及需要弱化或暂缓的卖点。原卖点来自快照的厂家原文和解析结果。若手头有当期物料，审核时再逐项对照在投内容及历史版本。

## 运行和复用

在授权的 `/mcp/gtm` 连接调用 `get_sku_profile`，获取 `structuredContent.strategy`（`MessageStrategy` 1.0）和 `content` 中文审核稿。

```json
{"name":"get_sku_profile","arguments":{"sku":"A","category_code":"REFRIGERATOR","profile_type":"message_strategy"}}
```

按完整型号查询时增加 `lookup=model`。传本款 CI-04 的 `needs[].number` 作为可选 `focus_need` 可限定一个选购问题。继续同题时带上返回的 `version`，并在 `follow_up` 传返回的 `analysis_id` 和问题。服务端按当前授权范围读取同版 [PR-05](product-definition.md) 和 [CI-04](consumer-demand.md)，核对同款节点后生成方案。换版后先重新查询。已配置凭据的服务端 SDK 客户端也可用 `python ops/client.py --profile A --lookup sku --profile-type message_strategy --report`。

研究程序可用 `MessageStrategy.model_validate` 重读 `structuredContent.strategy`，或以读取的同款 `ProductDefinition` 和 `ConsumerDemand` 调用 `catforge_gtm.message_strategy.build_message_strategy` 得到相同结果。用 `MessageStrategy.model_dump_json()` 保存结构化计划，用 `render_message_strategy(plan)` 输出中文审核稿。按范围、数据版、机型、关注问题和方法版本保存。

| 结构化字段 | 用法 |
| --- | --- |
| `messages[].action` | `lead` 首位候选，`support` 辅助，`deemphasize` 弱化，`hold` 暂缓。`order` 是方案中的建议顺序。 |
| `messages[].routes` | 按本款直接卖点节点连接同题选择标准、客群、场景与任务。`routes[0]` 供草稿采用，其他路径供复核备选。标准指定客群时仅用该标准列明的人群。 |
| `proposed_angle`、`point`、`sources` | 建议讲的利益或关注点、原卖点及厂商出处。登记配置仅核对具体属性。细则、限定和待核项与对应记录一同引用。 |
| `confidence`、`gaps`、`unmapped_originals` | 同题语境齐全且有直接配置的建议为 `conditional`，依据较弱为 `limited`，需要先核证为 `pending`。未解析的原文按索引保留，供人工判断。 |

程序先暂缓依据需核对的条目，再按同题客群、场景、可对照利益是否齐全，选购问题原角色、产品分组和配置证据排序。同等依据沿用产品定义顺序。完整语境缺失时仍可审阅辅助信息，首位候选留空。排序依赖上游设定和证据，受众偏好及传播效果需另行验证。

CS-02 以同版 `MessageStrategy` 组织渠道信息与物料。CS-03 用选定条目的 `routes`、原文和条件支持内容脚本。两题均须核对品牌经理实际选择、计划渠道和可用素材。
