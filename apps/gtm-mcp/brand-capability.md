# PR-02 品牌产品能力对比表

[问题 #154](https://github.com/zssggle-rgb/catforge/issues/154) · [能力登记](../../docs/brand-manager-expert-capabilities.md#pr-02) · [品牌画像 PR-01](brand-product-value.md) · [单款对照 PR-06](product-benchmark.md)

先取一个品类内的授权主品牌范围及已确认系列。对所有授权机型使用同一渠道和安装条件，逐款沿用 PR-06 的同基础市场、同渠道、同市场业务周和已发布价带。参考组按授权机型计数，排除当前被比较款，保留自己的价带及分母。

以下命令的品牌名和安装阈值均为示意。省略 `--conditions` 时沿用 PR-06 默认的 90° 抽屉条件。去掉 `--report` 返回完整结构。

```sh
PYTHONPATH=.:src python -B -m catforge_gtm.brand_capability --release 受权快照.json \
  --brand 主品牌登记全称 --channel 专业电商 \
  --conditions '[{"metric":"body_width","maximum":600,"unit":"mm"}]' --report
```

| 项目 | 业务口径 |
| --- | --- |
| 领先、相当、落后 | 沿用各款同档比照的已知多数条件。统计单位为授权 SKU，质量和证据都可回到本款阈值、参考机型与原文。 |
| 有明确使用限制 | 本款原文明示不满足当前条件，即使同档样本不足也单列。相对落后仍需有同组可判断证据。 |
| 系列层 | 至少两个已确认系列各有领先样例，才能报告「跨系列有领先样例」；保留每个系列的已评、领先、落后及证据不足名单。系列只引用 PR-01 确认的登记。 |
| 旗舰层 | 当前没有明确旗舰名单，保留待核。价带仅用于同档比较。 |
| 证据不足及不可比较 | 缺档、装配原文缺失或冲突、同条件参考不足保留，并披露品牌分母。一次授权冰箱快照无法支持跨品类或长期优势。 |

程序 `read_brand_capability` 生成 BrandCapability 1.0。内部 `project_brand_capability` 可重用同版 PR-01 及覆盖相同授权成员、渠道、业务周和条件的 PR-06 成果。由调用方按授权范围、品类、品牌、版本与条件保存。

MCP 使用 `get_product_value_map` 的 `view=capabilities`，传 `category_code`、`brand`、`channel` 和可选 `conditions`，可直接得到品牌能力汇总与机型证据页。传 `metric` 切换当前查看的安装条件，带 `version` 和 `next_offset` 核对完整机型范围。需要回查核心价值和单款证据时，分别读同版品牌画像与 `get_sku_profile` 的 `product_benchmark`。

## 小奥分题扩展 1.1

同一 MCP 工具传以下示意参数。品牌必须是授权主品牌的登记全称，分界来自同版渠道发布期，不能指定替代周或自行划档。未打开 `capability_insights` 的调用保留上述 1.0 口径。

```json
{
  "category_code":"REFRIGERATOR", "view":"capabilities", "capability_insights":true,
  "brand":"甲牌", "compare_brand":"乙牌", "channel":"专业电商",
  "conditions":[{"metric":"body_width","maximum":"600","unit":"mm"}],
  "configuration":"refrigeration", "limit":5
}
```

- `conditions` 可分别给机身宽、深上限及单位和 90° 取整只抽屉，指标不重复，缺省只核抽屉。`metric` 必须属于这些条件。配置可选嵌入类型、制冷方式、温控方式、制冰配置、带单位的冷藏容量。能效与耗电缺同标准不比。
- [read_comparison](src/catforge_gtm/brand_capability_comparison.py) 只保留所问品牌。每款从 `comparison.roster` 查 T2 原文、核验结果、系列登记和 PR-06 全体同档其他款的通过、失败、未知和等级。未传 `compare_brand` 时只用这组参照。整版缺表时 `basis=no_band_table`，参考组、等级和归档分区为空值，保留授权成员和本款检查。
- 指定双方时，`sides` 分开列共同档成员、单边档成员和未归档成员。`ranges` 按条件、基础市场和共同档列两侧 N、K、通过 P、失败 F、未知 U。双方各需 K=P+F ≥ max(3,⌈N/2⌉)。以 [P/N,(P+U)/N] 计算双方覆盖差界，触零不判优。全知且两界均为零才报相同。分母为零不出比例。
- 各款单独移除，`sensitive` 记录会改判的成员及移除后的两侧门槛和差界。至少两个共同档全部同向且每次移除仍成立才报这些共同档普遍覆盖更广。确认系列的领先样例用全体参照等级。配置按同值分布另列，不推断试验表现。
- [CapabilityReviewReport](src/catforge_gtm/capability_comparison_report.py) 返回全量分析及 `members` 机型页。用 `next_offset` 作为下页 `offset`，带回原 `version`，每页 1–15 款。可用 `collect_comparison_pages` 验连续性。原答须同 `analysis_id`、同一请求，换品牌、条件、配置、渠道或页后重新查询。
