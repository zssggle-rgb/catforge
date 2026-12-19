# CR-03 价值战场竞争格局

[问题 #173](https://github.com/zssggle-rgb/catforge/issues/173) · [MR-04 分母](market-size.md) · [专家能力登记](../../docs/brand-manager-expert-capabilities.md#cr-03)

已绑定同批市场成员与正式周成交时，调用 `get_market_size`，传 `{"category_code":"REFRIGERATOR","view":"competition"}`。加 `market` 查一个基础市场，或同时传 `fields:["战场编码"]` 查单个战场。保留原 `version`、`channel`、周窗口与筛选字段，沿 `next_offset` 翻页。内部按 `read_market_study`、`battlefield_competition` 重用完整结果。

| 业务问题 | 核对字段 |
| --- | --- |
| 哪些品牌领先？ | `battlefields[].channels[].brands` 是本场同渠道观察量额、两类份额和成员覆盖。 `current.leading_brands` 保留销额份额相同的所有并列领先品牌 |
| 市场份额集中到什么程度？ | `current.hhi` 为各品牌销额百分比的平方和，有效品牌数为 10,000 除以该值。集中度越高，有效品牌数越低。这个数字包括领先品牌 |
| 有几个接近的对手？ | `current.close_rivals` 列出销额份额达到领先份额 80% 且低于领先份额的品牌。并列领先品牌另列 |
| 竞争有变化吗？ | `comparable` 用同渠道两期每周均有量额的同一组机型，给出销额 HHI 变化和头部份额差、接近品牌数变化。两项指向不一致标为 `mixed`，不完整标为 `unavailable` |
| 哪些机型没有入场或重复入场？ | `coverage` 的仅基础市场、未知、冲突和多场成员；`intersections` 保留所选机型内的战场交集。`member_skus` 可回查同一场成员 |

按渠道查看一张业务表，同款在一个战场内只计一次。同款进入多场时可在各场出现，不能相加作为总体成交。缺额保留未知，未知品牌出现正销额时暂停排行和集中度判断。品牌领先及集中度是授权范围内的观察，前后变化采用固定战场成员及两期可比机型。竞争变化原因需结合可核动作或新增证据。
