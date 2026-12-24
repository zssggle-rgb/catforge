# MR-04 市场容量、结构与份额

[问题 #162](https://github.com/zssggle-rgb/catforge/issues/162) · [市场地图](market-map.md) · [冰箱验收](../../docs/expert-qa/MR-04.md)

先用 MR-03 取得基础市场与战场编码。查看 `tools/list` 中的 `get_market_size`。需要授权市场地图及正式周表。

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","week":"26W50","compare_week":"26W49","dimension":"brand"}}
```

也可执行 `python ops/client.py --category REFRIGERATOR --market-size '{"dimension":"brand"}' --report`。

| 需求 | 工具参数 |
| --- | --- |
| 品类概览 | 传品类代码。默认用周表最新一周，按基础市场展示构成 |
| 指定窗口 | `week` 和 `compare_week` 为本期及对比期末周，`weeks` 为每期周数（1–13）。默认对比紧邻本期的等长完整窗口 |
| 细分市场或战场 | `market` 传目录全名，可加一个战场编码到 `fields`。传两个编码可按 `operation` 取交集、并集或两侧差集 |
| 定位资料缺口 | `coverage` 可选 `base_only`、`unassigned`、`conflict`。仅基础市场可同时指定市场 |
| 构成及翻页 | `dimension` 可选 `market`、`brand`、`sku`、`price_band`。明细按观察销额排序，`limit` 默认 5。翻页固定渠道、原版本及筛选条件，取该渠道的 `next_offset` |

`structuredContent` 保留项目、品类、事实快照、图谱版本、周表版本、窗口、成员范围和各观察渠道的指标。每个渠道均可回查 `current`、`previous`、`growth`、`components`。Text 和结构化回执共用同一计算。追问沿用本页参数、版本和 `analysis_id`。

- 量额分别按已知值求和，分别列出已知记录数和预期的机型 × 周数。空白维持未知，源表给出的零保留。观察量额是池内可见量额。
- 份额以所选范围、当期、同渠道内相同指标的观察合计为分母。销额缺失不会影响可用销量的求和。无可用分母或分母为零，份额留空。渠道分别展示，跨渠道合计和渠道份额需要额外确认范围可加。
- 增长取两期同渠道每周都有销量和销额的相同机型，并报告样本数及两期分子分母。前期为零时增速留空。成员按当前冻结地图回看，对比期归属当时是否相同仍待核。
- 每个战场按该场成员计实际成交。交叉对照取交集或并集，并集内每个机型、周、渠道仅计一次。补充机型计入基础市场，缺市场归属或冲突在品类分母内单列。没有分配估算。
- 价带使用指标图公布的固定分界和对应渠道。每个机型、周、渠道按未四舍五入的成交均价分档，缺依据的交易归入未分档。多周中同款可能跨档。价带款数适用于单档覆盖，其合计可能重复。

## 显式两期比较

“最近四周冰箱平台电商的规模和份额怎样变了？”使用以下请求。旧请求不传 `period_comparison` 时仍返回原来的当期构成、原报告及追问编号。

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","view":"size","period_comparison":true,"channel":"平台电商","weeks":4,"dimension":"market","comparison_metric":"revenue"}}
```

只在 `view=size` 且不传单一 `brand` 时开启。按各品牌看构成用 `dimension=brand`。问销量时用 `comparison_metric=units`，默认按销额筛选份额变化，量额均列出。每个渠道的 `comparison` 1.0 含以下内容。

| 路径 | 口径 |
| --- | --- |
| `units`、`revenue` | 按该指标将成员分为同款、仅本期、仅上期、双期可见但量额不齐、均未见五组。各组列出两期已知量或额、款数、有效格数及周键证据摘要。两期均有观察才分解观察差。无同款时同款差未知，空集合仅在对账加总时贡献零。 |
| `rows` | 对齐两期分组，以 `key` 和 `label` 区分缺失原因。观察与同款份额分别使用该渠道该期的观察总数和固定同款总数，变化按本期减对比期，单位为百分点。缺组不补零。分界所属周或渠道无依据时 `price_basis_available=false`，保留未分档交易。 |
| `leaders` | 从全部有可比份额的已归类组分别选最大升幅、最大降幅。按绝对百分点、当期同款指标降序，再按组键升序。无可证变化时为空。 |
| `members_sha256`、`evidence_sha256` | 分别核对所选 SKU 名单和全体分组的周证据。逐页带回相同渠道、版本、维度、窗口和范围。按 `next_offset` 取齐，核对摘要、`component_count` 和组键唯一性。后页可能只有上期分组，不能用当期 `components` 长度代替页长。 |

指定战场及其交并差后，分母为选定集合。计算它在品类中的份额需要另取同版品类分母。跨渠道占比、历史归属迁移、真实上新或退市均不据此推断。见[本轮开发与复核记录](../../docs/expert-qa/delivery/MR-04.md)。

## 程序复用

```python
from catforge_gtm.market_size import (
    MarketSlice, SizingFilter, channel_sizes, compare_components, composition,
    market_members, read_market_study, split_observation_change,
)

study = read_market_study(snapshot, SizingFilter(week="26W50"), version=snapshot.version)
members = market_members(study, MarketSlice(market=market_name, fields=(field_code,)))
for channel in channel_sizes(study, members):
    brands = composition(study, members, channel, "brand")
    both_periods = compare_components(study, members, channel, "brand")
    by_metric = {m: split_observation_change(study, members, channel, m) for m in ("units", "revenue")}
```

研究程序可保存 `MarketStudy` 1.0，其中完整授权 `market_map` 和窗口内去重的 `observations` 可按机型、周、渠道重读，保留证据 ID、来源行或内容摘要。渠道结果的证据摘要按同一列表顺序复核。复用前核对版本、方法、授权、比较窗口和选择条件。

## MR-01 品牌市场地位

在同一工具增加 `brand`，传授权产品事实中的主品牌原名。可选 `market` 和 `channel`。同名系列或子品牌需要原事实中的主品牌关系，不能用店名或本品标记替代品牌。

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","brand":"主品牌原名","week":"26W50","limit":10}}
```

结构化回执 `question_id=MR-01`。字段 `rows` 逐行给出品类、细分市场、战场和价带在每个观察渠道的分母，品牌量额、份额、名次、参与排名的已知品牌数、观察覆盖和周证据摘要。翻页保持原版和选择条件。按销量及销额分别排位，并列使用相同名次，后续位次跳过并列占用位置。缺品牌名称的成交保留在分母，缺量额的品牌不参加该指标排名。

`revenue_share_gap_pp` 是该行观察销额份额减该品牌同渠道、同周的品类观察销额份额，单位为百分点。正值为相对优势线索，负值为相对薄弱线索。按排名、量额和覆盖复核。缺该品牌成交或品类分母时保留未知。价带内的成交随周和渠道变化，不能推断缺价机型属于哪档。

`read_brand_position(study, brand_name)` 可读取全部行，保存并用 `BrandPosition.model_validate_json` 重读。调用方负责按项目、品类、品牌、时间窗口、数据和方法版本保存。下游 MR-02 和 BA-01 可对照整行门槛、分母及证据，业务情景阈值需单独指定。

### 品牌地位全图与跨页证据

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","brand":"主品牌原名","view":"size","brand_landscape":true,"channel":"专业电商","weeks":4,"brand_comparison":true,"limit":5}}
```

- 显式传 `brand_landscape=true`。仅限 `view=size` 与单一主品牌。可指定一个 `market` 和一个 `channel`。省略时间时采用最新完整一周。省略新选项继续保留旧版分页与原问答。
- 可用 `brand_field` 点名一个直接战场的编码或全名，用 `market` 和 `brand_band` 点名一个已发布价带。也可传 `brand_breakdown=field` 或 `price_band` 展开所选市场范围内相应位置，默认 `market` 查看基础市场。品牌地位的展示重点不改变全市场分母。缺同版分界期或渠道依据时记录缺口，不代入其他版本。
- `landscape.lines` 保存判断所用全部位置和同渠道品类基线。每行保留原 BrandRow、主品牌量额实报周格、未知品牌桶、主品牌及全组证据摘要。仅互斥基础市场和归属缺口核内部销额贡献。各渠道 `channels` 用零起始行号定位主要生意、相对强弱、点名范围、相反方向的市场及对应基线。
- `rows` 仍按原口径分页。指定市场时本页排除品类行，基线可从 `landscape` 取。翻页保留品牌、渠道、版本、周窗、范围和显示选项。依次读到 `next_offset=null`，拼接后核对 `row_count`、每行的渠道、市场、战场和价带，以及 `landscape.rows_sha256`。分页不会改变首答所引用的全量位置。追问须沿用对应页原分析编号。
- 仅显式传 `brand_comparison=true` 比较两期。按 MR-04 同渠道两期每周量额齐全的机型重建品牌组、份额和排名。指定 `compare_week` 时应同时开启比较。价带比较要求两期每周同档。缺前期或同组可比品牌、分母为零时不下升降结论。市场相对品类的同期百分点差与前后期份额差分别保留。

## MR-02 品牌增长空间

同一工具传 `view=opportunity`、`brand` 和品类，可选基础市场与渠道。返回 `question_id=MR-02` 的筛选行、门槛和交叠去重后的候选范围。机会基于本期和对比期的观察，渠道准入、供应及可达性仍需核实。

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","view":"opportunity","brand":"主品牌原名","week":"26W50","compare_week":"26W49","rules":{"min_matched_pct":80}}}
```

- 增长候选同时满足规模基准、较快可比销额增速和品牌销额份额低于同渠道品类基线。规模基准默认是该渠道已知基础市场销额的中位数，可用 `min_market_revenue` 指定。高增长默认严格大于 0%，可用 `fast_growth_pct` 调整。
- 相对优势低增长指品牌份额高于同渠道品类基线且市场销额增速不高于 `slow_growth_pct`，默认 0%。要验证持续趋缓需增加时间窗口。
- 默认至少 80% 授权成员两期每周都有量额，可用 `min_matched_pct` 指定。份额、规模或增长证据不足时保留缺口。不可知的品牌份额不填零。完整识别的候选可按渠道取成员并集，返回的容量是历史观察值。

`read_brand_opportunity(study, brand_name, rules)` 返回可保存的 `BrandOpportunity` 1.0，关联 MR-01 品类基线与每行市场证据。工具分页沿用原筛选条件和版本。


### 同款销额分解与筛选对照

显式开启 `opportunity_review=true`，在原 `OpportunityPage` 增加 `review`（OpportunityReview 1.0）。未开启时保留原格式与分析编号算法。以下为改动一个覆盖门槛的示例，品牌须为该品类的授权主品牌。

```json
{"name":"get_market_size","arguments":{"category_code":"REFRIGERATOR","view":"opportunity","opportunity_review":true,"brand":"主品牌原名","channel":"专业电商","weeks":4,"rules":{"min_matched_pct":"60"}}}
```

- 按最后一个已发布业务周向前取等长、互不重叠的两窗。可指定 `week` 和 `compare_week`。只看一个 `market` 仍按同渠道全部基础市场求规模门槛、按同渠道全品类求额份额基线。同比、指定店铺或价带筛选不能用本视图代答。
- `review.entries` 是完整筛选行及其成员摘要、原 80% 覆盖下的状态、低基数提示与同款分解。`rows` 是这张表中 `entry.row` 的连续页，逐页固定版本和条件，以 `next_offset` 前进，重建后核 `row_count` 和 `review.rows_sha256`。
- `review.channels` 按渠道列出中位数依据和优先核查顺序。`candidates`、`strong_slow`、`losing_share`、`incomplete` 和 `selected` 引用全表从零开始的序号。只有覆盖门槛改变，其他条件固定时，用 `added` 和 `removed` 查看本次相对于 80% 的候选进出。`footprint` 指向同渠道的 `footprints`，无候选时为空。
- `bridge` 的两期同款市场销额取自 `row.position.market_growth`。市场增量乘前期同款品牌份额得到 `market_effect`，本期市场额乘同款品牌份额变化得到 `share_effect`。两项合计等于同款品牌销额差。缺完整品牌分子或市场分母非正时不分解。所有金额为元，份额与增速为百分数，份额差为百分点。
- 目前无独立准入、在售或供货证据，`access` 仅为 `unverified`。不得以成交替代可达性证明。原分析追问使用同一查询、`version`、`analysis_id` 和返回的原问题。改条件需重新分析。
