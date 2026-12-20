# CS-03 内容脚本

[问题 #193](https://github.com/zssggle-rgb/catforge/issues/193) · [宣传方案](campaign.md) · [能力登记](../../docs/brand-manager-expert-capabilities.md#cs-03)

读取同款同版 CS-01 的卖点和 CS-02 的目标、核心信息与渠道计划。根据本题选定的客群、场景和渠道，给出开场、产品演示、证据和收尾四段，每段分列可审核文案和制作说明。

## 调用

示例只给机型、场景和短视频任务。用授权编码替换 A。若用品牌加容量，先按原问题选择完整型号。

```json
{
  "name": "get_sku_profile",
  "arguments": {
    "sku": "A",
    "category_code": "REFRIGERATOR",
    "profile_type": "content_script",
    "message_focus": {"topics": ["小厨房"], "terms": ["小厨房"]},
    "script_brief": {"channel": "short_video"}
  }
}
```

有明确的目标和素材时，另传本次业务条件。例如已确认引导顾客比较，短视频渠道可用，有素材许可和核对表，后来样机被撤走。

```json
{
  "campaign_brief": {
    "goal": "comparison",
    "channels": [{
      "channel": "short_video",
      "availability": "available",
      "resources": ["同款样机", "素材许可", "资料核对表"],
      "withdrawn": ["同款样机"]
    }]
  }
}
```

- `script_brief.channel` 可选短视频 `short_video`、直播 `livestream`、商品详情页 `product_page` 或门店 `store`。既有计划未列出的渠道不能强行选择。只给稿型时可用性未知，不补许可、目标或预算。被排除的渠道无稿。
- 按原问传 `message_focus` 和可选的 `focus_need`。有撤回、排除或投放确认时必须明确传卖点条件。只有同题客群和场景均唯一才自动选用。需另选时，带本款问题编号 `focus_need` 及返回的 `audiences[].code`、`scenes[].code`，分别填入 `script_brief.audience` 和 `script_brief.scene`。不得跨款、跨问题或跨版本沿用编号。
- `review.campaign_brief` 保存原始声明，`channels[].resources` 只保留未撤回的资源。上例若其余资料与许可有效，仅按资料核对，无核对表则只看预览。直播另核直播间、主播，详情页另核页面位。样机只用于核对铭牌和步骤，实际安装效果仍待核。
- 从文字预览转为制作稿前，逐项核对可用与撤回清单。支持同款样机、同款展机、素材许可、资料核对表、同款安装图、直播间、主播、页面位及咨询入口。不能把用途限制、拍摄要求或无法识别的撤回说明当成普通资源。有“仅供本店使用”等限制时，先核实本次许可范围。
- 客群、场景、渠道及可用原文齐备而目标未定时，`state=partial`，`sections` 为空，`preview_sections` 有前三段，`closing_options` 分列记忆、比较、咨询。确认一个目标后，四段写入 `sections`，具备制作条件时状态为 `draft`，资源待核时仍为 `partial`。发布始终需业务复核。
- 逐段分读 `wording` 和 `editorial`。产品句只引用同款首位原文，`review.claims` 保存段号、句子序号、来源字段、场景、限定词和前提。按 `evidence_id` 回查 `sources`，对照 `review.lead` 的问题、标准、卖点节点和限制。可核句数与 `review.fact_count` 均为一时才有产品稿，两者均为零表示缺证，不能称为全覆盖。
- `structuredContent.content_script` 新请求按 1.1 输出。可在授权环境以同版 `MessageStrategy`、`CampaignPlan` 和 `ScriptBrief` 调用 `build_content_script` 复算。1.0 历史 JSON 可由 `ContentScript.model_validate` 重读，仅供回放。追问保留本次全部条件、版本、分析编号及原问题。换稿型、证据、场景或资源后重新查询。
