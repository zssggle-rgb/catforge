# BA-05 和 CR-07 的经营简报 1.3

[单品量价与渠道表现 #182](https://github.com/zssggle-rgb/catforge/issues/182) 和 [竞品动作与动态威胁 #177](https://github.com/zssggle-rgb/catforge/issues/177) 共用研究结果和交付校验。适用场景和入口见[专家能力登记表](../brand-manager-expert-capabilities.md)。

## 怎样查询

沿用原 MCP 地址和权限。未指定 `focus` 的原有调用保持原格式。首轮先解机型和授权，多解保留候选。以下示例的型号需换成实例内可见的完整型号。

| 需要回答的问题 | 工具与视图 | focus | 附加范围 |
| --- | --- | --- | --- |
| 谁先查、反弹是否恢复、实际少卖多少、经验能否复用 | analyze_key_product_performance / business_performance | review、recovery、units、revenue、learning | own 为我品，可带 channel。只在用户要求合看时用 other_own 追加至多五款 |
| 各渠道均价高低、链接报价 | 同上 | prices、offers | 指定价格对照款用 reference_model。链接采价不换算成渠道成交 |
| 对手是否抢量、要不要跟价 | analyze_new_competitor_impact / dynamics | impact、prices | competitor 为竞品，own_skus 仅传用户指定的我品。未指定时按关联范围反查。trade_channel 限定成交渠道 |

```json
{"own":"我品完整型号","lookup":"model","compact":true,"view":"business_performance","focus":"recovery"}
```

```json
{"competitor":"对手完整型号","own_skus":["我品完整型号"],"lookup":"model","compact":true,"view":"dynamics","focus":"impact"}
```

常规客户端直接显示 `manager_report`，另列 `next_checks` 和 `follow_ups`。仅使用配套交付程序的智能体传 `plan=true`。取证时沿用原参数并带上 `version` 和 `with_evidence=true`，确认 `analysis_id` 不变后，通过 `sections[].evidence_refs` 在 `evidence_paths` 定位返回体内的 `records` 和 `events`。需要保存研究时连同实例、品类、周版、分析编号和证据一起保存。服务按版计算，不跨版本续答。追问带原参数、版本及 `follow_up` 的 `analysis_id` 与 `question`。

## 经营发现的依据

受控客户端在 `compact=true`、`plan=true`、`lookup=model` 的竞争或指定对手价格问题中，如果把双方传反，仅在所有完整型号同品类、逐款唯一且角色互斥、恰有一个竞品时按授权关系分配角色。保留原型号集合。简称、多解、跨品类、越权不使用该修正。

| 规则 | 来源与可复用结果 | 不能推断的内容 |
| --- | --- | --- |
| S01–04、S05–07 | [单品事实](../../apps/gtm-mcp/src/catforge_gtm/operating_findings.py)读取逐周去重成交。量、额、加权均价各自比较，另列四周轨迹、剔除峰值对应序位后的净变化、十三周方向 | 缺周不补零，基期为零不算增长率，单周回升不代表反转 |
| S08–11 | 复用 BA-06 的固定市场样本。前后四周及末周的量额份额、按原份额折算的差额、恢复状态 | 参照差不等于实际降额、损失或对手增量 |
| S12–14、B07–08 | 分链接和约束条件检查同一时点变价、低价段、缺采、同店去重与跨店中位数 | 渠道映射和权益不可比时保留待核，不宣称当前在售、违规或额外收益 |
| B01–06 | 分渠道保留最大量额、变化及并列，观察绝对规模和份额方向、末周权重、零量与缺报、渠道价差和自身价格位置 | 不合计未经确认可加的渠道。历史极值只限已发布观测 |
| C01–05 | [关系对照](../../apps/gtm-mcp/src/catforge_gtm/operating_study.py)分别读取选购关系、原榜、明确指定的经营对照。区分双方均价各自变化、价差反转、对手量价额和固定样本位置 | 价格低不能证明对手降价，选购关联不证明转单 |
| C06–08 | 对照三周量价差连续信号、同群份额差方向及四周量额份额、末周恢复。缺报单列 | 三周压力和四周实际表现分别判断 |
| C09–10 | 同来源两版标题原文和采价日期区间与成交窗口对照 | 资料变化不能确认执行日或功能变化，不能估算因果贡献 |
| C11–12 | 检查获准的其他关联对手，按竞品及渠道去重，列受查款数、组合数与缺报数 | 同一对手不按关系条数重复累计，限定查询不外推品牌 |

## 排序、表达和复验

- [重要性和表达](../../apps/gtm-mcp/src/catforge_gtm/manager_decision.py)先按问题限定范围。查数看实际变动，恢复看未恢复的同口径差额，机会看超出参照的规模。冲击优先同渠道选购关联与连续信号。缺依据先补证。期限分别标为本轮、下一完整周、例行复盘或待核，不假设公司设定了风险阈值。
- [经营 Skill](../../tools/openclaw/skills/catforge-business-performance/SKILL.md) 与 [竞争 Skill](../../tools/openclaw/skills/catforge-competitor-dynamics/SKILL.md)自主选题、主次和允许的核查建议。程序锁定本轮证据、反例与不可越过的判断。补充、建议、首问由三个序号选取，正式文本不拼入模型自由生成的数字或解释。
- [交付端](../../tools/openclaw/manager-answer/contract.mjs)仅接受当轮可核验结果。有效结果有非法选项可回到同范围默认稿。无结果、混版、型号不符或多个不同结果拒绝交付。普通聊天绕开交付端时没有该保证。卡片、文本、追问共用经核验的段落。
- 回归在获准隔离环境运行 `apps/gtm-mcp` 测试和 `tools/openclaw/{manager-answer,feishu-expert}/*.test.mjs`。业务验收在同版冰箱图包上每问三次新会话，核验实际读取的 Skill、MCP 工具、选项来源、不同问法与独立事实对照，另查跨渠道分化、缺报、反向信号、近似后缀及组合场景。用例不得把默认稿视作自主选择。验收资料不含服务凭据，真实业务明细不随仓库发布。
