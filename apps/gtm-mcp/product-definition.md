# 单款产品定义画像

[PR-05 #157](https://github.com/zssggle-rgb/catforge/issues/157) 回答本款提供什么、靠什么实现、资料支持到哪里。读取图谱已有的价值主张，不额外生成用户需求、购买动因、竞争优势或新品方案。图谱换版后重新读取。无需模型即可取得完整的本次结果。

## 工具调用

同一工具也支持 [CI-04 单款消费者需求画像](consumer-demand.md) 和 [PR-06 冰箱单款同档能力对照](product-benchmark.md)。省略 `profile_type` 时仍返回产品定义。不同画像可按同版、同款、同节点对照。

在已经配置好的客户端连接 `/mcp/gtm`，通过 `tools/list` 确认有 `get_sku_profile`。以下为 `tools/call` 的参数示例，型号为示意值。

```json
{
  "name": "get_sku_profile",
  "arguments": {
    "sku": "样例-冰箱-A",
    "lookup": "model",
    "profile_type": "product_definition",
    "category_code": "REFRIGERATOR"
  }
}
```

只传 `sku` 时按编码查。按完整型号查须保留后缀。品类可省略，同名多款需按品类和 SKU 编码消歧。只开放有产品证据权限的分析品类。仅监控品类、授权外、跨品类、版本失效、无效类型均不返回画像。

使用已有凭据的服务器本机 SDK 客户端可执行 `python ops/client.py --profile A --lookup sku --report`，去掉 `--report` 可保存包含 `structuredContent` 的完整回执。继续问同题时沿用原请求及返回的 `version`，传入 `follow_up` 中的 `analysis_id` 和 `question`。三个推荐问题自带答案。可选客户端采样沿用服务原有规则。

## 如何复用同一份结果

- 工作台可以使用 `content` 中的中文报告，或者按 `structuredContent.definition` 生成页面。内部证据编号无需展示给品牌经理。
- Python 研究程序可在同一获授权快照中执行 `read_product_definitions(snapshot, selectors, version=version)`，函数在 `catforge_gtm.definition` 下。传入 T2 的 `Selector` 列表，每批至多 500 项。返回以 SKU 为键的 `ProductDefinition`，与 MCP 的 `definition` 相同。用 `model_dump_json()` 保存，`ProductDefinition.model_validate_json()` 恢复。保存时遵循数据授权，以项目、实例、来源、品类、机型、数据版本和方法版本标识记录。历史回执不替代当前权限和版本检查。
- 下游按 `groups[].point_codes` 读取 `points[code]`。同一卖点可支撑多项利益，不能累计为多个独立卖点。跨款编号互不通用。引文的 `evidence_id` 在 `positioning` 和 `originals` 中查找。配置保留原值、字段含义、单位、口径和来源，未知值不得转换为否定。
- `ok` 表示当前资料可以组织成完整分组，无程序识别出的缺口。`partial` 保留可用内容并列出 `gaps`。`unavailable` 表示没有可展示的产品材料。图谱角色、节点归属与直接关系不一致时停止返回，避免拼接错误证据。

## 产品与证据口径

`positioning` 保存厂家的定位原文。摘要按现有核心组归纳，不冒充建图原件中的整款定位。保留原角色与顺序，配套组里明确写明背书、销冠或官方合作伙伴的条目单列展示。未分组的卖点保留在 `ungrouped`。缺少主张分组时保留厂家原文，不按卖点顺序指定主次。

技术、功能及标称性能沿用卖点的 `name`、`statement` 和 `quotes`。原图未分字段时不做二次臆分。仅取直接关联的配置。每条卖点的 `evidence_scope` 标识资料范围。

| 取值 | 解读 |
| --- | --- |
| `manufacturer_only` | 仅取得厂家资料，没有直接关联的配置 |
| `linked_parameters` | 有相关登记项，最多核对该项属性，不能代替实测 |
| `check_parameters` | 至少一项需要核对，详见 `specifications[].caution` |

程序提示字典待核、配置缺值、部分颜色名称差异、功能登记为无而卖点提及相关能力的情况。这些是核对提示，不能据此判错。该规则不覆盖所有矛盾。顾客评价和实际选择由其他研究另行验证。
