---
name: catforge-market-competition
description: Answer CR-03 by comparing battlefield leaders, concentration and like-for-like shifts in authorized channel sales.
---

# 价值战场竞争格局

当用户问一个冰箱战场谁领先、份额是否集中或竞争是否加剧，调用 `get_market_size`，传 `view:"competition"` 以及授权品类。按基础市场和单战场缩小范围。全品类结论先依版本、渠道及 `next_offset` 取齐。

1. 先报渠道和周次，再列销额领先品牌、份额、并列及接近品牌名单。阈值为相对领先份额的 80%。用 HHI 和有效品牌数解释分布，同时给出有效机型覆盖。
2. 用 `comparable` 报两期同一批机型上领先差和接近对手数变化。两项方向不一致或有效数据不足时保留对应状态。解释原因时回查周期、价量和已核实动作。
3. 说明覆盖和未知，保留战场交集与仅基础市场成员。市场研究结果在战场内使用，同款多场和不同观察渠道不直接相加。
