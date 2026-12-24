# PR-06 单款能力与同档基准对照

[问题 #158](https://github.com/zssggle-rgb/catforge/issues/158) · [能力登记](../../docs/brand-manager-expert-capabilities.md#pr-06) · [智能体调用指引](../../tools/openclaw/skills/catforge-product-definition/SKILL.md#单款同档能力对照)

报告先给出同档范围和本款相关选购问题，再逐项列出安装条件、登记配置、证据覆盖及需补证之处。当前方法只接收冰箱。比较范围沿用 MR-03 的基础市场、指定渠道、业务周和已发布价格带。组内一款一票，含授权我品和竞品，排除目标款。同市场无档机型单列。直接战场关系帮助定位选购问题，参考组以基础市场和价格带为准。

## 调用

使用统一 MCP 入口 `/mcp/gtm`，通过 `tools/list` 确认 `get_sku_profile`。先用 [MR-03](market-map.md) 核对渠道和可用价格带。调用示例中型号和宽度条件均为示意。

```json
{"name":"get_sku_profile","arguments":{"sku":"示例-完整型号","lookup":"model","category_code":"REFRIGERATOR","profile_type":"product_benchmark","channel":"专业电商","conditions":[{"metric":"body_width","maximum":600,"unit":"mm"},{"metric":"drawer_removal_90"}]}}
```

`conditions` 还可指定 `body_depth`，宽、深可用 `mm` 或 `cm`。省略条件时核对开门 90° 能否完整取出抽屉。安装柜位以用户给定条件为准。追问沿用原输入、返回的 `version`、`analysis_id` 和推荐问题。品类、授权型号或版本不符会拒绝请求。本款只有补充资料或缺少分档时，保留可核对的登记资料和缺项。

具备已有连接的服务机可调用 `python ops/client.py --profile 示例-完整型号 --profile-type product_benchmark --category REFRIGERATOR --channel 专业电商 --report`。去掉 `--report` 返回完整回执。

## 读取与复用

小奥 [PR-06 分题交付](../../docs/expert-qa/delivery/PR-06.md) 在原报告外层增加 `reference_scope`、`coverage`、`number_literals`。前两者供复核同市场完整分档与逐项票数，最后一项保留登记数值的原序列化形式以便跨语言核对分析编号。已有价带但目标未归档时，原 `same_market_without_band` 在基础市场明确时包含目标。

若本版整张价带表未绑定，单款接口的 `benchmark` 改用独立缺口结果 `NoBandTable`，识别键为 `reason=no_band_table`。渠道只表示本次请求。无同档成员、周版或票数。未传具体条件只交代缺口，传了条件才按同版 PR-05 身份与 T2 原文另核 `checks`。已有表但渠道不支持、周窗错位、版本变化或授权不符仍拒绝。下游批量方法维持原有分档前提。

| 内容 | 方法 |
| --- | --- |
| 本款选购问题与价值证据 | `market.fields` 使用 MR-03 直接战场关系。按 PR-05 的 `definition` 读本款定位、卖点、配置与原文证据 |
| 同档参考组 | `market`、`peers`、`same_market_without_band` 记录型号、归属、成交价依据与缺档数。分档固定为 `channel` 和 `price_period`，结合 `band_basis` 和 `weekly_version` 回查 |
| 登记配置 | `configurations` 保存本款原值、来源、字典、同档分类次数和未知计数。嵌入方式、制冷方式、温控、制冰用于描述选项。能效标准或数值单位待核时标不可比。空值、横线及冲突项保留待核 |
| 安装条件 | `capabilities` 按 T8 同一型号原文规则检查各款，保留通过、超限、明示不满足、缺失和冲突。报告包含阈值和适用物件。标称机身尺寸只核对机身尺寸，柜位预留、门轴、散热、维修和实际取物需安装图或同条件测试 |
| 相对判断 | 至少三款且达到参考组半数有同条件可判断证据才取已知多数。符合与多数同结果记相当，满足而多数不满足记领先，反向记落后。无档或无多数记不可比，本款证据不明或参考件不足记证据不足。领先仅对所列条件成立 |

对外返回 `structuredContent.benchmark`。Python 使用 `catforge_gtm.benchmark.read_product_benchmarks(snapshot, selectors, channel=channel, version=version, conditions=criteria)`，同一批次可复用完整参考组读取。支持 `ProductBenchmark.model_validate_json()` 重读。由调用方按权限保存，键包含项目、实例、来源、品类、SKU、数据版本、方法版本、渠道及条件。PR-02 跨款比较时固定比较条件并保留参考组，PI-02 可回查具体条件、原文及待验证项。使用体验、消费者购买动机和经营收益需要另外取得证据。
