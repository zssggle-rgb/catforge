---
name: catforge-competitive-comparison
description: Compare the purchase questions, value evidence and channel sales of a specified own SKU and competitor, and evaluate next-model iteration candidates.
---

# 我品与竞品比较

## 单款与竞品问答

先讲两三个改变选择的条件，然后比较同渠道同周期的量价。不要按价格高低推断订单转移。

优先调用 `compare_products`，参数为 `{"own":"我品品牌及型号","competitor":"竞品品牌及型号","view":"competitive_comparison","lookup":"model","compact":true}`。将示意文字换成原问题的产品名，保留完整后缀。不要预先猜编码、补品类或从目录枚举。

简报模式读取 `manager_report` 即可回答，后文的明细步骤只在用户要追溯证据时使用。逐项核对品牌、型号、渠道、前后期和数字方向。看到 `choose_model` 保持多款独立，不能猜选或求和。收到简报就作答，缺少周记录时说明缺口并停止，不能循环查其他工具。调用错误只在确认参数修正后重试一次，不把调用失败当作资料缺失。

用 `compare_products` 的 `view:"competitive_comparison"` 查询已确认的我品与竞品，完整型号保留后缀，必要时用版本固定结果。

1. 按共同关注点核对两侧原购买题、选择条件、必要前提和厂家回应。分别列出双方独有及有明确依据的价值项。资料未见同题时保留未知，不从题目缺失推断功能。
2. 成交先核同渠道和等长窗口。用百分比差表示增长率差，说明销量、销额和量加权均价的方向。份额使用响应中的同市场观察分母及覆盖。
3. 给出在当前条件下值得复核的两项差异，并带上证据。真实使用体验、支付意愿和调价结果需要专门证据。

## 产品迭代方案

用户问当前冰箱下一代怎么改时，用 `compare_products` 传已授权我品、明确的对照款、已发布渠道和 `view=iteration_plan`。确定安装或取物要求时传双方共同适用的 `conditions`。沿用原版本和分析 ID 继续追问。

读取 `structuredContent.iteration_plan.actions` 的保留、改进、新增验证、精简验证四类。逐项说明用户目标、优先级、样机验收条件、局限以及证据。竞品所示做法是待试验的方案，未找到本款回应时保留能力未知。实际购买、使用频率、成本和可制造性需要对应数据。
