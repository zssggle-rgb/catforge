# CI-05 单款消费者购买决策分析

[问题 #169](https://github.com/zssggle-rgb/catforge/issues/169) · [验证记录](../../docs/expert-qa/CI-05.md) · [OpenClaw 调用指引](../../tools/openclaw/skills/catforge-consumer-demand/SKILL.md)

使用 `get_sku_profile` 并传 `{"sku":"A","profile_type":"purchase_decision"}`，用完整型号时另传 `lookup=model`。可传 `category_code` 消歧。追问沿用版本和分析 ID。客户端可用 `python ops/client.py --profile A --lookup sku --profile-type purchase_decision --report`。产品定义和消费者需求两种已有画像继续沿用原参数。

先读核心和重点比较因素。选购问题里的标准与直接回应可用于拟定入选条件和同条件比较。缺失回应、标称效果和配置口径差异都保留。验证最终取舍时，查消费者原话、参与比较的完整型号以及当次选择。最后选择另一款、缺少选择理由、可比报价缺失都是独立的状态。

| 结构化字段 | 含义 |
| --- | --- |
| `purchase_decision` | PurchaseDecision 1.0。含 SKU、项目、品类、快照、上游图谱期次以及 CI-04、PR-05 的方法版本 |
| `factors[].stage` | `shortlist` 对应图谱核心选购因素，`compare` 对应重点比较因素，其他角色保留在 `other`。阶段属于待验证假设，同阶段不按影响力排序 |
| `factors[].need`、`points` | CI-04 的同题标准、同题回应、适用条件和缺口。按本款节点挂接 PR-05 已核原文与登记配置。引用材料保留证据编号及可用的源行信息 |
| `direct.reasons` | 授权快照的已核购买理由原评、样本窗口及按事件去重的主题计数。反例、混合和待核保留。体验类或未经核实的原话不计入明确购买理由 |
| `direct.choices` | 有明确方向、可回查原句的双型号选择记录，金额字段沿用原记录。单条取舍、报价差和消费者支付意愿各自需要证据 |
| `direct.participants` | 按 SKU 编码核对同一快照授权的主品牌、完整型号、节点与角色。选择方向相对被查询机型解释，该款也可以是竞品 |
| `direct.directions` | 记录已核选择方向，但有一侧品牌缺登记时只保留事件日期、证据号、事件键和是否选择本款。不返回该条记录原话与未核实的型号 |
| `gaps`、`status` | 当前缺项和可回答程度。无选购问题且无直接证据时返回 `unavailable` |

每个购买理由按同一主题、同款、事件去重。原评先取不同事件的正反例，再按日期及证据号选句。一个事件同时有支持和反例时计作一次混合。各主题可以重叠。选择记录与原评分别查 `selection_window`、`review_window`。证据不足不能推算理由占比、支付意愿或订单转移。

主请求只收一款。限定对照品牌时，在已授权选择记录中核对对手，不能把另一个品牌的原话移过来。比较两款的实际配置或适配性需另读 CR-06。本题不按渠道、周窗、预算或安装尺寸过滤。
