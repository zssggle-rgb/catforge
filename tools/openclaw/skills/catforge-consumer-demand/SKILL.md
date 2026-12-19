---
name: catforge-consumer-demand
description: 用 CatForge MCP 解读单款产品的消费者需求、场景、选购条件、比较因素及可核验的购买理由。适用于我品及竞品。
---

# 消费者需求画像

## 品牌服务人群

1. 用户问品牌服务了谁时，确认授权品类和登记品牌，调用 `get_brand_profile` 传 `category_code`、`brand`，读取 `structuredContent.brand_audience`。需要明细时用同版 `next_offset` 翻页，追问沿用原条件和 analysis_id。
2. 先说明该品牌的机型分母和资料覆盖，再说明有同题关系的人群、共同任务、共同关注点和仅在个别人群关联中观察到的差异。用目录角色辨别本品及竞品，人数与购买者画像需要独立数据。
3. 回查具体证据时，用同一版 `get_sku_profile` 的 `consumer_demand`。无法取得完整批量结果时，只说明已回查机型及其资料范围。保留未归类的人群与未覆盖的机型。

## 单款消费者需求画像

1. 确认已授权的 get_sku_profile 支持 profile_type=consumer_demand。使用明确的 SKU 编码或完整型号。简称命中多款时先用可用机型目录确认，仍有歧义再请用户选择。
2. 调用 get_sku_profile，传 sku、profile_type=consumer_demand。完整型号加 lookup=model，已知品类时传 category_code。追问沿用版本和本画像的 analysis_id。工具不可用或权限不足时说明可查范围。
3. 从 structuredContent.demand 先读厂家目标人群与核心选购问题。按需要展开场景、用户任务、关注点、选择标准、本款的直接回应和条件。引用同题关系。多个标签可以来自一条客群，同一标准可有多条回应。
4. 给品牌经理用自然语言说明。保留资料限制，缺少场景或任务时不要补写。产品设定的目标人群不能代表实际买家。没有消费者自述或反馈时不推定购买原因、偏好强度或满意度。
5. 仅在需要补充产品定义时，用同款、同品类、同版本再取 product_definition。核对产品节点和直接关系，不能把整个产品组里的卖点都当作需求回应。有推荐追问时沿用工具给出的问答。

## 单款消费者购买决策

用户问何以入选、比较什么或为什么下单时，使用相同的机型定位方式调用 `get_sku_profile`，传 `profile_type=purchase_decision`。

1. 从 `structuredContent.purchase_decision` 取入选条件、比较因素及对应的核对项。以假设表达，并交代本款资料中的条件与核对缺口。比较取舍须有同条件的对照机型。
2. 另读 `direct.reasons` 的已核购买理由样本及 `direct.choices` 的具名记录。引用原句、选择方向、时间与证据编号。保留观点分歧，不把个别记录外推为真实买家构成。
3. 如缺消费者自述或选择记录，明确说明当前资料覆盖。要验证支付意愿，收集同一次选择涉及的可比报价及消费者对价差的表达。
