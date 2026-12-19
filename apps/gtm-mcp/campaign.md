# CS-02 单款宣传方案

[问题 #192](https://github.com/zssggle-rgb/catforge/issues/192) · [卖点调整](message-strategy.md) · [能力登记](../../docs/brand-manager-expert-capabilities.md#cs-02)

围绕已确定的冰箱机型和传播目标，列出目标客群、使用场景、核心信息、渠道职责、物料与投放顺序。客群、场景、产品依据与使用条件来自同版 CS-01。实际渠道、资源、预算、日期和效果基线由品牌经理核实。

## 调用

```json
{
  "name": "get_sku_profile",
  "arguments": {
    "sku": "A",
    "category_code": "REFRIGERATOR",
    "profile_type": "campaign_plan",
    "campaign_brief": {
      "goal": "comparison",
      "channels": [{"channel": "product_page", "availability": "available", "resources": ["已有详情页"]}]
    }
  }
}
```

只传 `sku` 和 `profile_type=campaign_plan` 也可生成待定方案。按完整型号加 `lookup=model`。可用本款 `needs[].number` 作为 `focus_need` 定位同题关注点。继续同题时锁定 `version`、`campaign_brief` 和筛选参数。

目标可选 `recall`（记住卖点）、`comparison`（能比较适用条件）或 `qualified_inquiry`（产生合格咨询）。渠道可选 `short_video`、`livestream`、`product_page`、`store`。`availability` 记调用方声明的 `available`、`planned` 或 `unknown`，`resources` 保存声明的资源名。没传渠道时按已选目标列候选。缺首位卖点时保留补证项和渠道输入，核心信息及排期留空。

结果读取 `structuredContent.campaign`（`CampaignPlan` 1.0）及中文报告。`.state` 表示有条件的草案、部分资料或不可用。`.message` 保留 CS-01 选中的直接卖点、客群场景、选择标准、前提、依据及置信度。`.channels` 区分来自客户简报的渠道与待选渠道，`.pace` 是相对阶段，`.measurement` 指定观察指标口径。可用 `CampaignPlan.model_validate` 重读，或用 `catforge_gtm.campaign.build_campaign(strategy, brief)` 复用同一计算。CS-03 可读取选中的渠道、物料和核心信息组织脚本。
