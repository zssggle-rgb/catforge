# MR-03 品类市场地图

[问题 #161](https://github.com/zssggle-rgb/catforge/issues/161) · [能力登记](../../docs/brand-manager-expert-capabilities.md#mr-03) · [智能体调用指引](../../tools/openclaw/skills/catforge-market-map/SKILL.md)

面向品牌经理回答三个问题。这个品类按什么规格分市场？每个市场的机型围绕什么选购问题竞争？指定的单款或两组机型分别参与哪些战场？

## 调用

从统一入口 `/mcp/gtm` 的 `tools/list` 确认开放 `get_market_map`。可用 `query_monitored_products` 确认品类。无产品证据权限、仅监控或未绑定战场图的品类不能查。以下为 `tools/call` 的 params。

```json
{"name":"get_market_map","arguments":{"category_code":"REFRIGERATOR"}}
```

已配置令牌的服务机也能执行 `python ops/client.py --category REFRIGERATOR --market-map '{}' --report`。去掉 `--report` 保存结构化回执。其他参数放在 `--market-map` 的 JSON 对象中。

| 需求 | 在 category_code 之外传什么 |
| --- | --- |
| 查询完整入场分布和同款例证 | `{"include_membership_summary":true}`。仅适用非单款的 map，翻页和追问保持此选项。默认关闭，原查询的结构和分析编号保持不变 |
| 看市场内战场和选购问题 | `{"market":"多门冰箱"}`。名称取自目录的 markets[].name |
| 看机型清单 | `{"market":"多门冰箱","fields":["M4-01"]}`。战场编码取自同一市场的 fields[].code |
| 对照两个战场 | `{"market":"多门冰箱","fields":["M4-01","M4-04"],"operation":"intersection"}`。交集为默认值，另有 union、left_only 和 right_only |
| 看某渠道、某价格带 | `{"market":"多门冰箱","channel":"专业电商","band":"3200至低于5000"}`。按目录里的原标签查询。可同时筛选战场 |
| 核对资料缺口 | `{"coverage":"base_only"}` 可加 market。查未归属传 unassigned，查归属冲突传 conflict |
| 单款回查 | `{"sku":"机型编码"}` 或 `{"sku":"完整型号","lookup":"model"}`。可附 channel，返回该款全部直接战场。多款同名时需传编码 |
| 查看下一页 | 保留条件，带回原 version 和 offset，取值为 market_map.next_offset。limit 默认 5，最多 30。next_offset 为空即结束 |

上表的名称、编码、渠道和分界仅用于示意。每个品类应从本次查询取得可选值。市场图或授权切换后重新查询。追问沿用本页参数、version 及 `follow_up: {analysis_id, question}`，三组推荐及答案在 `follow_ups` 中。

## 读结果

`content` 返回中文报告。`structuredContent.market_map` 是带版本的 MarketPage，记录项目、实例、品类、事实快照、图清单、方法版本和规范化选择条件。报告发现沿 evidence_refs 回查 provenance.evidence 的 field_path。

| 字段 | 口径 |
| --- | --- |
| authorized、unassigned、conflicts | 品类授权机型总数、未归属、冲突。后两项单列，均未分配给任何基础市场 |
| markets[] | 授权目录。每个基础市场给出 spec_fields 及逐行配对的 specs 规格组合。count 含补充归属 supplement，with_fields 按有直接战场关系的机型去重。仅基础市场数为 count 减 with_fields |
| markets[].fields[] | 同市场各战场的编码、名称、图节点、去重机型数和一个有直接关系的选购问题示例。example_sku 指向该示例所属机型 |
| price_period、channels、band_basis、weekly_version | 价格分界的业务期、渠道、指标图依据与周表版本。各市场 cuts_cny 按元计，恰在分界上归入较高一档。分界为空或缺失时不分档 |
| markets[].priced | 指定渠道时有对应周有效均价的机型数。仅按已去重周成交量额算均价，销量与销额都必须为正，先归档再显示两位小数。窗口不覆盖该期时拒绝价格筛选 |
| matches、overlap、members[] | 本次筛选的同范围机型数、两战场交并差集数量和本页机型。价格与战场筛选不改变上方目录计数。差集只比较选定两场，机型仍可能进入其他战场 |
| members[].fields[].questions[] | 直接支持入场的选购问题、角色、关注因素与节点。同题多条依据只算一次。一题可分别支持多个战场。详情可按同版同款同节点连接 CI-04 |
| participation | 开启后按 matches 的完整名单计算。distribution 为每款的不同战场数及对应款数，max_fields 和 tied 是最高值及达到它的款数。没有已证入场时分别为 null 和 0。overlapping_pairs 按基础市场分别统计有共同成员的战场对数 |
| participation.example | 达到最高值的机型按 SKU 排序取首款。field_codes 保留所有直接战场。proofs 最多给出两场同款入场的关系端点、原问题编号、问题文本与角色。该行随本页提供，示例机型可以不在本页 members 中 |

## 程序复用

```python
from catforge_gtm.market import MarketFilter, MarketMap, read_market_map

result = read_market_map(snapshot, MarketFilter(market=market_name), version=snapshot.version)
saved = result.model_dump_json()
same = MarketMap.model_validate_json(saved)
```

程序一次返回该选择条件的全部成员，MCP 对成员分页。保存时按项目、来源、实例、品类、版本、方法、选择条件及授权范围区分。复用前重新检查当前授权和版本。MR-04 取去重成员集合后再对照同范围成交，PR-06 可取同档样本。机型数量不能直接说明市场容量、用户偏好或竞争强弱。

只有分页回执时，在同一授权下用 [collect_market_members](src/catforge_gtm/market_report.py) 从第 0 页开始串行读取。传入的 `fetch(request)` 以 `request.model_dump(mode="json", exclude_defaults=True)` 调用原工具，解析并返回 `MarketPage`。旧版请求因此不带新增参数。发生漏页、重复成员、版本或筛选漂移即停止。返回的 MarketMap 可按上例保存。对旧版完整名单可用 [summarize_memberships](src/catforge_gtm/market_memberships.py) 重算分布。未传同版授权快照时不补造原关系，也不生成代表款的证据。旧版单页不提供全体最大值。

## 发布

导出时读取已验证指标图的 band_basis，核对批次、项目、品类、事实摘要、战场清单及业务期。分界单存为不可变的 `market-bands.json` 并绑定摘要，保留原周表字节和已有选购审批。缺分界时仍可查市场和战场，错版或篡改时拒绝装载。重建服务发布包才会带入新字段，不触发上游图谱重算。

## MR-05 单款市场位置

同一工具传 `view=position`、品类和单款编码，或同时传 `lookup=model` 使用完整型号。依赖正式周成交。可指定 `channel`、末周 `week`、窗口长度 `weeks` 及对比期末周 `compare_week`。

```json
{"name":"get_market_map","arguments":{"category_code":"REFRIGERATOR","sku":"完整型号","lookup":"model","view":"position","week":"26W50","weeks":4}}
```

`question_id=MR-05`，`product` 保留基础市场、入场依据及直接关联战场，`retail` 为各渠道本款期间成交。每个 `places` 同时包含观察容量、完整量额样本的两期同成员增速、本款两种份额和名次。份额分母是同一行内的当期观察容量。各指标排名仅使用选定窗口每周均可见该指标的机型。并列共享位次，后续位次跳过被占用的名次。仅补充资料的机型可查看基础市场。归属未知时保留可见成交，市场位置留空。战场占比随各自分母变化。

`read_product_position(snapshot, sku, SizingFilter(weeks=4))` 返回可保存和重读的 `ProductPosition` 1.0。调用方按项目、品类、版本、机型、渠道及业务周保存。对应 BA-05 近四周可直接核对本款量额。MR-06、BA-06 和 PS-01 可复用同范围分母、名次和证据。

### 比较两期位置

在 `view=position` 下显式传 `position_comparison=true`。型号只在明确授权品类内查找。冰箱品牌加容量匹配多款时，`status=choose_model` 返回授权候选，按用户选择的完整型号与原版、原渠道、原周窗重查。没有可确认的唯一款或无法列出完整候选时需补充型号。普通位置请求继续使用精确匹配。工具原生单期窗口默认 1 周，分题入口默认传 4 周。可指定 1 到 13 周、末周和不重叠的对比末周。无对照窗时不判升降。

```json
{"name":"get_market_map","arguments":{"category_code":"REFRIGERATOR","sku":"完整型号","lookup":"model","view":"position","channel":"专业电商","weeks":4,"position_comparison":true,"position_metric":"revenue"}}
```

- `position_metric` 默认 `revenue`，也可选 `units`。`position_field` 可指定本款直接战场编码。两者影响主次，保留基础市场和全部直接战场。不传渠道时各渠道独立成行。
- `retail[i].channel` 与 `places[j].size.channel` 对齐。`retail[i].retail` 是本期 BA-05 Period，`retail[i].previous` 是前期或空。两者含起止周、应报周数、量额各自实报周数、量额、成交均价和证据键。不得只凭相同周数拼接不同渠道、窗口或周表。
- `places[j].field=null` 代表基础市场。`size.current/previous` 是可观察分母，含部分周。`comparison.units/revenue.current/previous` 各保留观察份额、报齐该指标的排名与样本数、同款份额和名次，以及可排名单、同款名单、周成交证据摘要。`entered/exited` 为前后可排名单的集合差数。分母为零时份额未知。
- `comparison` 1.0 复用 MR-04 两期每周量额报齐组，固定分母读 `size.growth`。`observed_pp`、`fixed_pp` 是本期减前期的百分点差。`rank_gain` 为同款前期名次减本期名次。按未舍入量额严格大于本款的款数加一排名。同款组只有本款、本款缺周或缺对照时无相对进退，分母为零时该指标不判升降。`conflicts` 记录成交、名次或观察份额与固定份额反向，`opposite_metrics` 记录量额方向相反。
- 程序调用 `read_product_position(..., position_comparison=True)`，已持有同版完整 `MarketStudy` 时可直接用 `position_from_study`。旧请求不序列化新增比较块，原分析编号与追问仍按原参数复读。基础市场比较不要求绑定价带，不代表同档情景。

## MR-06 单款可争取空间

传 `view=space`、品类及单款标识。默认使用本款基础市场，可用 `reference_fields` 选一到两个已直接关联的战场，两场取成员并集。可指定期末周、周数和观察渠道。示例中的目标是可修改的假设。

```json
{"name":"get_market_map","arguments":{"category_code":"REFRIGERATOR","sku":"完整型号","lookup":"model","view":"space","week":"26W50","target_share_pct":15}}
```

- 同一观察渠道内，本款和参考机型须有期内逐周的有效量额，且每周落入同一已发布价带。至少两款有效参考机型。若无目标份额，使用参考机型在可比范围内的销量份额中位数。选了目标也要核对参考机型条件。缺有效基准时保留本款市场位置、已观察容量和缺口。
- `observed_market_units` 是选择范围的观察销量，`comparable_units` 为匹配机型及本款的观察销量合计。新增销量取「目标销量份额 × 可比销量合计 − 本款销量」和零的较大值。新增销额用本款本期观察成交均价估计。数量及价格假设均随成果保存。
- `ProductSpace` 1.0 中，`position` 是本次 MR-05 市场位置，`scenarios` 带可比机型、证据、当前与参考份额、量额和缺口。程序调用 `read_product_space`，保存后用 `ProductSpace.model_validate_json` 重读。假设保持容量和价格固定。渠道条件、竞品反应和业务可达性需后续验证。


### 核对同档目标与差距

```json
{"name":"get_market_map","arguments":{"category_code":"REFRIGERATOR","sku":"完整型号","lookup":"model","view":"space","space_assessment":true,"space_metric":"units","channel":"专业电商","weeks":2,"target_share_pct":"15"}}
```

显式传 `space_assessment=true`。单问默认最新完整一周。明确同问市场位置时，两项使用相同窗口，未指定周数时按 MR-05 默认近四周。只在指定品类内选款，冰箱简称多解时返回 `choose_model`。按选中完整型号、原版本和条件重试。改口径须重新查询。旧请求不增加评估块，旧追问仍按原条件复读。

- `selection.target_share_pct` 是绝对销量份额百分数，0 和 100 都有效。未指定才取参考款的销量中位数作为目标销量。分母为含本款的同档总量，不能使用筛档前的观察量。两场时先取直接关联成员并集，每款只计一次。
- `scenarios[].assessment` 为 SpaceAssessment 1.0。记录状态、目标等效台数、目标减当前的百分点差、未通过筛选的数量和原因、成员及证据摘要。可比款保留每周证据编号。缺量额、零量额、缺周、跨档及不同档按每款首个不合格原因计数。本款不能定位时不再给参考款定档。
- `status=gap` 表示达到目标还需的等效销量及按原均价折算的销额。已达 `reached` 的新增量额为零。基准不足 `unavailable` 时目标台数、份额差及增量均留空。即使用户给出目标，仍需同版有效分档及至少两款有效参考。未归属或没有授权渠道时无情景，只保留可核实的本款资料。
- `space_metric` 仅控制多渠道的差距排序，默认 `revenue` 按新增销额，`units` 按新增销量。先列基准不足，再列差距，最后列已达。各渠道不相加，任何排序都不改变销量份额口径。
