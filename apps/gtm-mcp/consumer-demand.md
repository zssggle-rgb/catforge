# CI-04 单款消费者需求画像

[专家能力登记表](../../docs/brand-manager-expert-capabilities.md#ci-04) · [问题 #168](https://github.com/zssggle-rgb/catforge/issues/168) · [OpenClaw 调用指引](../../tools/openclaw/skills/catforge-consumer-demand/SKILL.md)

品牌经理能看到厂家面向的人群、画像里的核心和其他选购问题，以及每题的使用情境、任务、选择标准、本款提供的方案和条件。人群指向产品设定的目标对象。判断真实下单动因查 CI-05，评价和满意度待 CI-06 接入 VOC。

## 调用

通过已授权的 `/mcp/gtm` 连接执行 `tools/list`。核对 `get_sku_profile` 的 `profile_type` 枚举中包含 `consumer_demand`。以下是传给 `tools/call` 的示例参数。样例机型仅示意调用方式，实际内容取决于当前机型的授权资料。

```json
{
  "name": "get_sku_profile",
  "arguments": {
    "category_code": "REFRIGERATOR",
    "lookup": "model",
    "sku": "样例-冰箱-A",
    "profile_type": "consumer_demand"
  }
}
```

按编码可传 `{"sku":"A","profile_type":"consumer_demand"}`。不传类型时保持 [PR-05 产品定义](product-definition.md) 默认行为。多款同名需用准确编码消歧。仅监控品类或无产品证据权限不能取画像。已配置凭据的服务器本机客户端可用 `python ops/client.py --profile A --lookup sku --profile-type consumer_demand --report`。

- 工作台展示 `content` 中文报告，或读取 `structuredContent.demand` 及 `report.findings` 排版。前者保留可追溯数据，后者用于展示业务文字。完整报告不截断第七题及以后的内容。
- 有可读内容时，`follow_ups` 给出三个问题及答案。继续问时沿用原参数、类型和 `version`，加 `follow_up` 对象，内含原 `analysis_id` 和 `question`。两种画像的标识不通用。版本变化后重新读取。
- `status` 表示资料覆盖。完整时为 `ok`，关系不齐时保留有依据的部分并返回 `partial` 与 `gaps`。仅有目标人群原文时只展示该原文。两项都缺时为 `unavailable`，不推荐追问。结构冲突或越权时拒绝返回。

## 复用

内部程序以 `catforge_gtm.demand.read_consumer_demands(snapshot, selectors, version=version)` 读取授权范围内同版的 1 至 500 款，返回以 SKU 编码为键的 `ConsumerDemand`。单条结果与 MCP 的 `structuredContent.demand` 一致。可使用 `model_dump_json()` 和 `ConsumerDemand.model_validate_json()` 保存和恢复。保存时按项目、实例、来源、品类、SKU、问题、数据版本和方法版本区分，复用前复核当前授权和版本。

| 路径 | 研究用途 |
| --- | --- |
| `originals` | 厂家目标人群的原始栏目及出处。 |
| `needs[]` | 单个选购问题、原有角色、关注因素及缺少的关联。不能把一个问题的场景借给另一个问题。 |
| `needs[].audiences[]` | 同题本款客群及其通用标签。多个标签可能对应同一条本款客群，按本款 local 和来源归并，不能按标签数推算人数。 |
| `scenes[]`、`tasks[]` | 同题关联场景、任务、含义、来源性质、原文及通用标签。没有场景时保留空数组。 |
| `criteria[]` | 按本题序号、关注点编号保存选择标准与关联产品分组。`local_audiences` 保留该标准明列的本款客群。未关联通用标签时仅在原标准下展示，不扩展到整款或其他标准。 |
| `criteria[].responses[]` | 每条选择路径的直接卖点、厂家原文、通用关注点、比较前提和支持范围。point 为空时不从产品分组推算。多个路径可以共享一个标准。 |

与 PR-05 对照时先核对 scope、version 和 product.sku，再以 `point.node` 连接 `definition.points`，以 `groups[].node` 连接本款产品分组。不同款之间不能根据局部卖点编号连接。标准下两项直接回应仍属一个需求。仅在同组出现的其他卖点不会自动获得该需求的直接关系。
