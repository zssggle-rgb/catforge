# T7 / T8 共用产品比较

[#81](https://github.com/zssggle-rgb/catforge/issues/81) 以 [T2 产品知识](product-knowledge.md) 为输入。用同一版本的一对产品和一组明确条件，回答两款谈了什么、在什么位置展示、哪些能通过初筛。当前入口是 Python 进程内函数，T4 的 MCP 工具清单和输出保持原样。

## Python 内部调用

以下情景筛选仅供内部函数使用。线上 MCP 的双品工具已移除预算和安装筛选，调用参数见[接口说明](README.md)。

以下为合成数据，假设服务已通过 `load_release` 核验并持有 `snapshot`。

```python
from catforge_gtm.catalog import Selector
from catforge_gtm.comparison import compare_products
from catforge_gtm.conditions import Budget, Dimension, Drawer, Scenario

own = Selector(value="A", role="own")
other = Selector(value="X", role="competitor")
limits = (
    Dimension(metric="body_width", maximum="65", unit="cm"),
    Budget(metric="offer_price", maximum="3200", unit="CNY",
           day="2026-01-02", platform="shop", left_listing="A-1", right_listing="X-1"),
)
result = compare_products(snapshot, own, other, version=snapshot.version, scenarios=(
    Scenario(name="宽度和预算", conditions=limits),
    Scenario(name="再要求取屉", conditions=(*limits, Drawer(metric="drawer_removal_90"))),
))
```

T7 将第二个选择器换为本组合内另一款，角色为 `own`。T8 的第二款可以直接指定，无需竞品榜。服务复用 T2 的范围、身份、完整型号、版本及可见性检查。需证据权限，拒绝同款自比。结果保留读版本、事实批次、图入口与摘要、两侧身份、栏目、证据及缺口。调用方按左右顺序读取，不能跨版本拼接。

## 如何解释结果

| 问题 | 程序输出及依据 | 仍需核对 |
| --- | --- | --- |
| 8X02 两款分别回答哪些购买问题 | `rows` 通过本版通用关注点求交。每个题号只在本款内有效。双向仅一个候选时并列为 `shared_axis`。歧义时各自保留，`candidates` 列出对侧题号。没有归类、未见对应题、对侧无题分别为 `unmapped`、`no_counterpart`、`coverage_unknown` | 两侧 `questions` 保留原题、任务、角色、每条选择标准、条件、战场及直接引文。智能体核对比较对象、目标和边界，区分同题与部分重叠。无对应题不能推出功能缺失 |
| 8X03 同一个问题放在哪里讲 | 按经 T2 校验的直接回应和提炼关系回到 `columns`。商详仅认 `display_rank`。按本款角色分别计算问题总数、前三、前五和证据不全数。两边各有证据在同一关注点排进前 N，才进入 `both_top3` 或 `both_top5` | 核心定位、差异化定位、其他栏目和未直接回应的栏目均保留。`unlinked_columns` 只说明这条证据链未命中。参数只对照已确认定义的记录值，其他保留原值及字典边界。展示位无法证明消费者注意力或偏好 |
| 8X05 多个硬条件同时满足吗 | 每一情景逐款保留 `checks` 的条件、原值、单位、依据、超出量和原因。宽度、深度以 mm 或 cm 比较。金额用十进制元。最大值含等号，超出量为正表示超过限值。任一不通过就排除该款，否则有缺证或矛盾就保留未知 | `both / left_only / right_only / neither / unknown` 仅表示在指定条件下的初筛。单款未知时保留两侧各自判断，不能断言只有另一款可选 |

## 数据边界

- 不要求新增建图。一次加载时在已验摘要的事实图中读取获授权的 `competitor_prices`。核对原表、行、节点、SKU 边、完整型号和匹配状态。只接受采样日与记录日期一致、金额为正的到手价。按同一天、同一平台、各自指定的商品链接取值，保留店铺和时间。缺测不跨日补价，同一链接多价冲突返回未知。监测报价不代表个人成交。
- 尺寸和取屉只识别有直接回应及厂家引文支持的明确表达。首版覆盖以数字和单位起始的标称机身宽度、机身深度或厚度，以及明确说明开门 90 度可否完整取出抽屉的原句。未识别的写法返回未知。柜口尺寸、板厚、占地和托盘尺寸不能代入机身条件。宽度上限由调用方预先扣除安装余量。不能据此保证安装。
- 只比较产品证据。购买理由、用后体验和明确取舍进入 [T6 用户原声设计](t6-voc.md)。本模块不评分、不替代 T6，也不推断产品经理的动机。

## 验证

在仓库 CI 的 `gtm-mcp` 作业运行合成测试。覆盖两种角色、版本改变、权限、题号错位、多个候选、重复路径、无对应题、直接引文与展示列、跨题误配、价格归属、单位换算、临界值、缺测及冲突。现场数据只在受控环境以相同函数回放，公开仓库不存图包和现场输出。
