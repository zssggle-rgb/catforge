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


## CompetitionData 1.1

`get_market_size` 的 `competition` 视图在切页前冻结完整的 `selection`、`roster`、`available_channels` 与逐渠道 `channel_extremes`。没有同版价格带时仍可按授权市场成员计算，分母不依赖报价。默认最近一周对前一周。可传 `week`、`compare_week` 和 `weeks` 指定一至十三周的等长不重叠窗口。

- `battlefields` 保持目录页顺序。`offset` 是本页起点，`total_battlefields` 是该范围的全部场数。分渠道重取时从第一页开始，固定渠道、范围、版本和周窗。`collect_battlefields` 对账每页目录与全体结果，拒绝漏页、换版、重复与错位。
- 每个渠道的 `rows` 覆盖全部场，主键为市场原名和战场编码。`descending`、`highest`、`lowest`、`narrowest_gap`、`most_rivals`、`excluded`、`conflicts` 和 `focus` 都引用该渠道的 `rows` 下标。只有一场有效时不作集中度横排。单品牌没有冠亚差。无接近对手时 `most_rivals` 为空。未知品牌正额、零额与缺报分别列出。
- `result.matched` 给两期量额完整的同款清单、当期及前期品牌构成、成交证据摘要及样例。`head_changes` 用两期领先及接近品牌集合算进出与保留。换冠军不一定改变集合。差距缩小或头部家数增加表示接近，两者相反为混合。任一侧缺冠亚差则不判方向。
- `sample_leaders_changed`、`sample_order_changed` 和 `sample_hhi_delta` 只对照本期同款与本期全观察。变化比较单独看 `comparable`。先提示混合及同款 HHI 反向，再看名单进出、领先者更替和样本敏感性，同级按差距变化绝对值、编码、市场排序。
- [分题 Skill](../../tools/openclaw/skills/catforge-market-competition/studies/CR-03.md) 限定选择范围。[交付记录](../../docs/expert-qa/delivery/CR-03.md) 区分旧图、合成测试及待复核事项。
