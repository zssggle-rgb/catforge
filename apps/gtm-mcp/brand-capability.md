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
