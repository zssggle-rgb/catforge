# 第一层 · 产品表现与动作

#63 中 T7 的 44 题和 T8 的 45 题都属于第一层。这里覆盖 T7 九题和 T8 八题。第二层经营评价、第三层原因分析、第四层行动与验证分别设计和验收。

沿用现有调用参数、同一个地址和授权。可直接阅读文本简报。程序使用 `structuredContent.layer1`，先读 `questions[题号]`。每题含 `status`、`result_refs`、`evidence_refs`、`gaps`。状态依次为有结果 `answered`、只覆盖部分范围 `partial` 和无足够依据 `unavailable`。与报告顶层状态分开。结果指针从 structuredContent 根开始，证据编号在 `provenance.evidence` 内解析。各题缺口、资料期和原文须随结论保留。版本变化后重新获取 analysis_id。

| 单品 | 双品 | layer1 下的读取位置 | 口径 |
| --- | --- | --- | --- |
| A01 | 8A01 | products.own、products.other、products.overlap | audiences 为厂家人群原话。concepts 和 links 记录场景、任务、客群、卖点和原始关系。单边有据不能推出另一款没有 |
| A11 | 8A04 | products 对应款的 topics、columns | 沿 paths.sources.column 匹配 columns.evidence_id。matches 记录可确定的标题或正文命中。定位及其他栏目有证据但无商详序号时保留 outside_ranked_copy |
| — | 8X03 | products.axes | 按唯一共同轴取两侧路径上的角色、主张和位置。configuration 的键可查顶层 comparison.parameters 的原值与定义。相同字段值不代表整体配置或技术效果相同 |
| A06 | — | trend.points、units、prices | 上升、下降、持平分开。区间周数表示连续发生变化的次数。缺失和无可比成交价格打断对应区间 |
| M01 | 8M03 | sample.reported | 分渠道列出当周授权实报总量、实报款数和获准款数。own、other 分列量与份额 |
| M02 | 8M03 | sample.comparable | 分渠道取相邻两周授权且有销量的相同成员，列前后单期实报数、共同分母及双方变化。同向、反向、样本持平、本款持平、均持平分列 |
| C01 | 8C01 | own、other 的 distribution 与 largest，双品另读 pair | 销量占比、并列首位、占比变化、渠道增减及净贡献分开。净贡献为各渠道增量除以合计增量，会出现负数。单渠道不算集中度 |
| X02、X03、X04 | 8A09 | board.peers[].channels 或 pair | 单品沿用原榜前十含并列，限授权方向。双品直接比较选定两款。weeks 保留排除原因。leaders 的 tied、overtook 和 resumed 分开，缺报后重启 |
| — | 8A10 | pair 各渠道和 aggregate | 最新两相邻周独立核对量和额。A 减 X。net_change 等于 own_change 减 other_change，absolute_gap_change 比较差距绝对值 |
| — | 8C04 | own.split、other.split 和 price_gap | 成交价差取 X 减 A。先逐款算上周渠道权重乘各渠道价格变化之和，再算本期各渠道价格乘权重变化之和。price_gap 分量分别用 X 减 A |

C02、C03 的渠道增量和均价分解可从单品 own.distribution、own.split 直接读取，独立于三个推荐问题的排序。周销量用台，金额用元，成交均价用元每台。Decimal 序列化为十进制字符串。以 pct 结尾的值按百分数给出，pp 表示百分点。分解项先用未舍入量额计算，最终按分显示。rounding_residual 是展示尾差。单渠道、缺量额或零量时不强制拆分。

以下是使用 Python MCP 客户端结果读取单题的示例。只有在结果指针存在时才取值。

```python
data = result.structuredContent
layer = data.get("layer1") or {}
item = layer.get("questions", {}).get("M02")
if item:
    print(item["status"], item["gaps"])
    for row in layer["sample"]["comparable"]:
        print(row["channel"], row["weeks"], row["members"], row["own"])
```

主报告及三道推荐追问有可复算的默认内容。客户端可选择证据组织摘要，不能把不同时间的资料合成一次改版，不能由均价变化反推官方调价，或将销量变化归因于对手。真实数据验收仅在授权环境内进行。
