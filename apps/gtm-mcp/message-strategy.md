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

### 按目标场景调整卖点

在同一工具中加 `message_focus` 得到 `MessageStrategy` 1.1，原调用不带这一项仍返回 1.0。选定授权型号后，以下参数按小厨房场景筛选。

```json
{"sku":"BCD-505Q50CZLBD","lookup":"model","profile_type":"message_strategy","message_focus":{"topics":["小厨房"]}}
```

`message_focus={}` 在本款全部选购问题中排序。`topics` 可按工具输入定义选至多五项，`terms` 可同序保留命中原词，`audience` 是本款客群名称中的字面片段。`focus_need` 可叠加，传入后不回退到其他问题。所有条件须在同一条直接回应中成立。小厨房同时核对使用情境和尺寸、占地等选择标准，囤货同时核对储存条件。多人群画像不能替代具体选择标准。若仅有跨问题的关联，保留原卖点并降为补充，首位留空。追问需沿用原筛选。保存和重读时同时保存这些条件。

`report.findings` 给出原说法、建议改稿、依据及限制。首位与辅助的改稿只适用于资料齐全的同题场景，缺资料时先列需核对的内容。`provenance.evidence[].field_path` 对应具体消息或未解析原文。按 `point.quotes[].evidence_id` 在 `strategy.sources` 找回原文所在栏目。详见[本轮分题回放](../../docs/expert-qa/delivery/CS-01.md)。

**原调用及后续传播输入。** 不传 `message_focus` 的 1.0 保持原有结构和资料待核时的排序，传 `focus_need` 也一样。“效果待核”“未确认”“证据不足”仍是尚未验证。传入 `message_focus={}` 即选择 1.1 核对方式，这类未验证的路径暂不产生新改稿和下游主张。两个版本均先排除“不能分区存放”等明确相反的产品回应。因明确反证而失效的旧建议、追问编号和传播素材需重读复核，不能静默更换首位后继续使用。

1.1 的 `selection` 有三个状态。`choose` 表示有多个问题符合指定条件，须确认本款编号再查。`missing` 表示尚无足够证据。仅 `selected` 有审核首句。每项 `reviews[i]` 与 `messages[i]` 配对，记录机型节点、问题节点、标准节点、卖点节点、客群编号、场景节点、原文索引、改稿和限制。

安装和防串味场景须区分设计依据和效果实测。同题回应列有明确使用前提，且卖点描述和厂家引文均支持相关设计时，安装条件或温度波动实测尚待核对，可建议量柜位、查隔离方式。审核稿及 `reviews[].limits` 同时标明条件和未验证的效果。缺产品依据、单位待核或有相反事实仍不交接。同一标准下另有独立的占地面积引文可作补充。

签发及重读使用与 MCP 一致的 `ProductScope` 六个字段。内部分析范围额外的 `period` 与 `algorithm` 不随该视图返回。不要补造这两项或忽略其他字段来重用之前失配的摘要，须重新取得同版报告。

后续程序用授权原查询同版重读，核对原 `analysis_id` 后调用 `selected_claim(strategy, expected=此前选中项的binding)`。它核对路径、原文、目标和建议。摘要只供比对，不能证明数据来源或替代授权读取。缺证时不继承旧主张，匹配失败时禁止重用依赖该主张的口播、字幕及画面。后续题的实际物料撤回还需各自接入并验收。不可把 `message_focus` 直接发给旧版宣传或脚本视图。

### 证据和排序

| 结构化字段 | 用法 |
| --- | --- |
| `messages[].action` | `lead` 首位候选，`support` 辅助，`deemphasize` 弱化，`hold` 暂缓。`order` 是方案中的建议顺序。 |
| `messages[].routes` | 按本款直接卖点节点连接同题选择标准、客群、场景与任务。`routes[0]` 供草稿采用，其他路径供复核备选。标准指定客群时仅用该标准列明的人群。 |
| `proposed_angle`、`point`、`sources` | 建议讲的利益或关注点、原卖点及厂商出处。登记配置仅核对具体属性。细则、限定和待核项与对应记录一同引用。 |
| `confidence`、`gaps`、`unmapped_originals` | 同题语境齐全且有直接配置的建议为 `conditional`，依据较弱为 `limited`，需要先核证为 `pending`。未解析的原文按索引保留，供人工判断。 |

程序先暂缓依据需核对的条目，再按同题客群、场景、可对照利益是否齐全，选购问题原角色、产品分组和配置证据排序。同等依据沿用产品定义顺序。完整语境缺失时仍可审阅辅助信息，首位候选留空。排序依赖上游设定和证据，受众偏好及传播效果需另行验证。

CS-02 以同版 `MessageStrategy` 组织渠道信息与物料。CS-03 用选定条目的 `routes`、原文和条件支持内容脚本。两题均须核对品牌经理实际选择、计划渠道和可用素材。
