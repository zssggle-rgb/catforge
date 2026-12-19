# CR-06 我品与竞品比较

[问题 #176](https://github.com/zssggle-rgb/catforge/issues/176) · [能力登记](../../docs/brand-manager-expert-capabilities.md#cr-06)

调用 `compare_products`，传 `{"own":"A","competitor":"X","view":"competitive_comparison"}`。完整型号使用 `lookup:"model"`。可指定成交渠道 `channel` 或用 `version` 锁定同版追问。已知双方型号时无需先查推荐榜。

- **选购题与价值**　`comparison.rows` 保留双方原题号与相同通用关注点。双向唯一比较配对采用 `shared_axis`，按两款 `demand.needs` 核对原题、条件、标准和厂家回应。独有题、未映射、对侧无覆盖和歧义各自列示。产品价值分组和配置分别读两款 `definition`。
- **成交与增长**　`channels` 按渠道独立观察。近四周和近十三周各取等长前期作比较。两款的量额、加权成交均价与增速分别保留，所有差均为我品减竞品。缺报、零分母或无成交价时，相应比较留空。
- **份额**　近四周 `recent_shares` 使用 MR-04 同基础市场、同渠道、同周窗的已观察量额。分子须两款逐周有效，报告附分母覆盖。两个不同基础市场的机型可对照同渠道实报表现，份额留空。份额只适用于该观察范围。
- **复用**　按 SKU、品类、上下游版本及渠道窗口保存 `CompetitiveComparison 1.0`。PI-02 可取条件、回应与证据，PS-01 可取同窗口价格、成交与份额。用户使用体验、偏好和实际取舍需 VOC 或具名行为证据。
