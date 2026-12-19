# CS-03 内容脚本

[问题 #193](https://github.com/zssggle-rgb/catforge/issues/193) · [宣传方案](campaign.md) · [能力登记](../../docs/brand-manager-expert-capabilities.md#cs-03)

读取同款同版 CS-01 的卖点和 CS-02 的目标、核心信息与渠道计划。根据本题选定的客群、场景和渠道，给出开场、产品演示、证据和收尾四段，每段分列可审核文案和制作说明。

## 调用

```json
{
  "name": "get_sku_profile",
  "arguments": {
    "sku": "A",
    "category_code": "REFRIGERATOR",
    "profile_type": "content_script",
    "campaign_brief": {
      "goal": "comparison",
      "channels": [{"channel": "product_page", "availability": "available"}]
    },
    "script_brief": {"channel": "product_page"}
  }
}
```

读取 `structuredContent.content_script`（`ContentScript` 1.0）与中文报告。客群和场景只有一个候选时可直接采用。有多项候选时再传 `script_brief.audience` 和 `script_brief.scene`，使用 `audiences[].code`、`scenes[].code`。回传 `selection` 记录具体选项。两次调用保留同款、`version`、`campaign_brief` 及 `focus_need`。如要为另一选购问题写脚本，按该款 CI-04 `needs[].number` 切换 `focus_need`，重新核对对应的目标和证据。

渠道采用 CS-02 计划中的 `short_video`、`livestream`、`product_page` 或 `store`。短视频给出场景、型号和证据卡的切换指引；直播安排展示资料、复述条件和接收问题；详情页给出首屏与标准对照卡；门店安排展机核对与顾客条件记录。候选渠道的脚本可预览。目标、场景或关键证据未确定时，返回已知选项与待核项，脚本文案留空。制作说明应由品牌经理按同题证据及素材授权逐项审核。

`sections[].references` 可在 `sources` 找到厂家资料条目。`message` 另存直接卖点、准确引文、配置、客群、场景和适用条件。研究程序读取同版 `MessageStrategy`、`CampaignPlan` 后，用 `catforge_gtm.content_script.build_content_script` 得到同一方案。用 `ContentScript.model_validate` 重读已保存的结构化结果。
