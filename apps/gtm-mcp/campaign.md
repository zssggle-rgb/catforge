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


## 1.1 同题核验与物料分配

在同一工具的宣传方案请求增加 `message_focus`。传空对象表示不限定选购条件，省略该字段仍使用原有 1.0。可同时指定本款 `focus_need`。以下渠道声明为构造示例。

```json
{
  "sku": "BCD-505Q50CZLBD",
  "lookup": "model",
  "profile_type": "campaign_plan",
  "focus_need": "Q1",
  "message_focus": {"topics": ["小厨房"]},
  "campaign_brief": {
    "goal": "qualified_inquiry",
    "channels": [{
      "channel": "store",
      "availability": "available",
      "resources": ["同款展机", "素材许可", "同款安装图"],
      "withdrawn": ["同款展机"]
    }]
  }
}
```

- `delivery.claim` 只来自同版 CS-01 经 `selected_claim` 校验的首位。条件跨题、无原文、缺场景或有直接反证时不沿用旧主张。`message` 保存同题路径和建议句。`delivery.core` 保留厂家引文和限制。
- `availability` 的 `unavailable` 表示明确排除，`delivery.excluded` 记录渠道。未给渠道时才列备选。没有目标时保留 `brief.goal=null` 和选择项。只明确门店时不会另补直播。
- 资源按每个渠道单列，`withdrawn` 优先于 `resources`。只有明确列出“素材许可”才表示有使用权限。商品详情页还需“页面位”。门店用“同款展机”，短视频或直播用“同款样机”，直播另需“直播间”和“主播”。无实物可用“资料核对表”准备资料稿。缺“同款安装图”只留量尺清单。其他自由文字不用于确认素材。上例撤掉展机且没有资料核对表，门店暂停制作。
- `channels[].task` 列责任人、物料要求、缺件、撤回项、演示限制、验收和交接。`option` 为备选，`blocked` 需补证，`prepare` 仅可准备，`trial` 有条件试投。须有主张、目标、声明可用的渠道、配套资源及 `campaign_brief.confirmed` 中的 `review` 产品审核、`budget` 预算、`calendar` 档期、`measurement` 观察窗及基线、停止门槛四项确认，才进入试投顺序。确认项只是业务输入，不代填金额、日期或观察结果。
- 原答重读锁定 `version`、`analysis_id`、完整原参和问题。任务变化须重新读取。复用时按最新授权和声明调用 `review_asset(strategy, brief, channel, expected=原方案.delivery.binding)`。主张、引用、客群、条件或资源改变均拒绝旧交接。旧脚本入口不消费本次许可，脚本集成另验。
- 无观察时仅列公式和停止条件。具备脱敏样本时，程序可调用 `measure_campaign(sample, baseline)` 检查同批去重、分子归属和基线可比性。该离线核算不接收身份信息或销售归因，不读取线上反馈。详见[交付记录](../../docs/expert-qa/delivery/CS-02.md)。
- 样本来源须明确且不同，目标、渠道、客群、观察窗和有效样本定义须完整一致。去除标识首尾空白后去重。两边相同的占位符仍为缺失，匿名成员未知时整组待核。完成名单缺失不能视作零人，明确空名单且分母有效才计零。基线为零可报告百分点变化。
