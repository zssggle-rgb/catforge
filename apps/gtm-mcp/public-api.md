# GTM 对外 MCP 1.3 第一期

[合同跟踪 #334](https://github.com/zssggle-rgb/catforge/issues/334) · [冰箱品类图接入及跟踪方向 #336](category-expert.md)

同一个 `/mcp/gtm`，沿用 Bearer 身份与 Streamable HTTP。保持原认证和 MCP 协议协商。
初始化、列工具、调用、收流和关闭会话都使用同一个 `CatForge-API-Version` 请求头。未传或传 `1.2` 使用原契约。
显式 `1.3` 使用新契约。修改版本需重新初始化，未知版本或重复版本头返回 HTTP 400。旧 /ai 别名沿用原规则。

两进程分别发布。公网单元设置 `CATFORGE_PUBLIC_API=1.3`，仅发布下列四个只读工具。两个版本共用授权清单和周成交数据。启用品类图包时，1.3 的冰箱专家结果单独绑定图版。旧客户端继续使用原来的 1.2 数据入口。
设为 `1.2` 可以只保留旧契约。原公网单元的 8765 端口未配置时默认只提供 1.2。旧程序回退时忽略该环境变量。
小奥进程使用原入口，不设置该变量。隔离验收端口可显式传 `--public-api 1.3`。不要将专家进程接入公网。

| 工具 | 1.3 输入 | 业务成果 |
| --- | --- | --- |
| query_monitored_products | 空参列品类。指定 category_code 后可用 product、channel、offset、limit、weeks、end_week | 角色与入池、周销量、销额、均价与环比。weeks 为 1 到 52，end_week 为 YYWww。默认简报最新周，直接全文为全部发布周。翻页沿用原筛选和 version，换页重取分析号。 |
| analyze_new_competitor_impact | own 或 competitor 二选一。view 取 auto、choices、rankings、both 或 dynamics。own_skus 仅收窄反查，top_n 默认 10，含并列。dynamics 需要 competitor，可选 channel | CR-05 方向和榜单，CR-07 同渠道末三周连续压力与分母。 |
| analyze_key_product_performance | own、可选 channel，view 取 overview、business_performance 或 diagnosis。总览与诊断允许 sibling | BA-05 分渠道多周期量价，BA-06 优先核查渠道、份额与变化拆解。 |
| compare_products | own 和 competitor、可选 channel，view 取 overview 或 competitive_comparison | CR-06 同题产品回应与同周期成交，区分当期观察和八周固定样本。 |

## 读报告

1. 传 category_code 和授权 SKU。完整型号可传 lookup=model。冰箱支持品牌加容量。多解返回 choose_model，按 field 展示 options，确认后带 version 和双方编码重新发起原问题。不能合并销量或代选第一项。
2. 首次默认为 detail=brief。正文从 content 的 text 读取，页面按 structuredContent 的 summary、report.findings、report.next_checks、gaps、follow_ups 渲染。图表取 data，金额单位元，pct 为百分数。可空指标缺报为 null，实报零保留零。周环比只用相邻完整周，前周零销量不算增幅。
3. 展开时用原工具和参数，追加 detail=full、version、analysis_id。report.sections 可含 table.columns 和 table.rows。evidence_refs 对应 provenance.evidence 的 id。数据版、方法、身份、条件、授权或题组变动导致 stale_analysis 时重取简报。不要拼接新旧结果。
4. 三项分析在有可答内容时附三组问题和答案。直接展示或以原条件和 version 加 `"follow_up":{"analysis_id":"原分析号","key":"Q1"}` 重查 reply。自由提问用 `"ai":true` 和 question 代替 key，复用客户端采样和依据检查，无支持时返回 fallback。displayed_summary 用于避免重复，续问需保持一致。普通简报和全文由程序确定，不依赖 OpenClaw。
5. ok、partial 分别表示可答、部分可答。unavailable 表示范围内未匹配，unsupported_view 表示缺少相应品类能力或授权。其他品类保留原有能力，新增专家视图只开放冰箱。非法参数用 MCP isError。选款、版本过期均不返回分析。调价、迭代和内部计划不在本期范围。

## 调用示例

以下是 tools/call 的 params。以选定的完整型号为准，业务周与数字由所选图版决定。

```json
{
  "name": "compare_products",
  "arguments": {
    "category_code": "REFRIGERATOR",
    "own": "BCD-505Q50CZLBD",
    "competitor": "BCD-502WFP9CZXG1",
    "lookup": "model",
    "view": "competitive_comparison",
    "detail": "brief"
  }
}
```

回归入口为 [test_public_api.py](tests/test_public_api.py)。发布前另需在目标网关确认请求头转发、两种凭据、原客户端长会话及七品类清单。
