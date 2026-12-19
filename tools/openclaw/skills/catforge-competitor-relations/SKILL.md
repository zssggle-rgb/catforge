---
name: catforge-competitor-relations
description: Answer CR-05 by looking up a product's directed competitors or reverse-checking which own SKUs list a competitor.
---

# 双向竞品关系

当用户问「这款我品主要跟谁竞争」「竞品 X 进了哪些我品的竞品榜」时，确认品类、角色及完整型号。用 MCP `analyze_new_competitor_impact` 从 `own` 或 `competitor` 选一个起点。查榜时用 `view:"rankings"`，同时关心购买任务和原榜时用 `view:"both"`。完整型号传 `lookup:"model"`，保留后缀。

1. 我品出发时优先列有 `own_to_competitor` 关系的直接对手，说明选购任务和必要条件。把仅由竞品出发的关系单独说明。由竞品反查原榜时，读取方向为 `own_to_competitor` 且状态为 `matched` 的我品，再报各自的原名次和并列。
2. 在每个发现后保留型号、方向、期间、版本以及选购边或榜单证据。保留原榜截断、无榜、未命中和授权范围。并列款保留同名次。
3. 说明本版覆盖及报价期。若要判断竞争变化，取同渠道同周成交、活动及厂家资料时序，并另核顾客取舍。缺乏这些资料时只说明已经确认的静态关系。
