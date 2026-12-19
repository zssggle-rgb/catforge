---
name: catforge-competitive-comparison
description: Compare the purchase questions, value evidence and channel sales of a specified own SKU and competitor, and evaluate next-model iteration candidates.
---

# 我品与竞品比较

用 `compare_products` 的 `view:"competitive_comparison"` 查询已确认的我品与竞品，完整型号保留后缀，必要时用版本固定结果。

1. 按共同关注点核对两侧原购买题、选择条件、必要前提和厂家回应。分别列出双方独有及有明确依据的价值项。资料未见同题时保留未知，不从题目缺失推断功能。
2. 成交先核同渠道和等长窗口。用百分比差表示增长率差，说明销量、销额和量加权均价的方向。份额使用响应中的同市场观察分母及覆盖。
3. 给出在当前条件下值得复核的两项差异，并带上证据。真实使用体验、支付意愿和调价结果需要专门证据。

## 产品迭代方案

用户问当前冰箱下一代怎么改时，用 `compare_products` 传已授权我品、明确的对照款、已发布渠道和 `view=iteration_plan`。确定安装或取物要求时传双方共同适用的 `conditions`。沿用原版本和分析 ID 继续追问。

读取 `structuredContent.iteration_plan.actions` 的保留、改进、新增验证、精简验证四类。逐项说明用户目标、优先级、样机验收条件、局限以及证据。竞品所示做法是待试验的方案，未找到本款回应时保留能力未知。实际购买、使用频率、成本和可制造性需要对应数据。
