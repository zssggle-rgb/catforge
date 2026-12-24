# CR-07 竞品动态与影响清单

[问题 #177](https://github.com/zssggle-rgb/catforge/issues/177) · [CR-05 双向关系](competitor-relations.md) · [BA-05 成交与采价](business-performance.md)

调用 `analyze_new_competitor_impact`，传 `{"competitor":"X","view":"dynamics"}`。完整型号传 `lookup:"model"`，可加 `own_skus` 缩小我品范围，或用 `version` 锁定版本。需要图关系与成交证据授权。

- **关联范围**　`relations` 保留 CR-05 两向选购及各自原榜。对当前关系或指定榜单范围命中的我品去重，逐渠道看 `products[].channels`。
- **价格与销量信号**　从 BA-05 读取同版实报周量价，通过 T8 周比较计算价差（竞品减我品）和量差（我品减竞品）。最近三周连续，且两种差连续下降时标为 `watch`。证据不全时为 `unavailable`。有完整证据且未达到条件为 `no_sustained_signal`。
- **份额同步**　两款同属已发布基础市场时可核同周同渠道观察销量份额。三周份额差只看三周内都有销量记录的同一批机型，并单列覆盖。报告给出份额变化是否同向、反向、混合或未知。
- **动作观察**　同链接、同店、同采样时段、同记录权益和库存设定的相邻日到手报价，分别保留两次观察和证据。厂家文案只看同源两期已核标题变化。购买前提、实际活动、配置改动、上新日期和转单需对应证据。
- **复用**　保存 `DynamicsData 1.0` 与同版的关系和证据明细。BA-06 和 CR-02 可引用已观察变化，另对齐具体动作、可比较窗口及竞争范围再判断原因。
