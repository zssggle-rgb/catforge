# 周成交指标与工具引用图

## 本品与价格监控机型的联合发布（G9、G10）

新包先完成下文的取数、逐款清查、店铺决策和上游回放。对照当前实例核实选购图、上游版本、原始周明细摘要与名单。清单 `pool.scope_rule=own_or_in_pool` 按 `public.sku_pool` 中的本品或价格监控成员取并集。同一机型只计一次，保留两个独立标记。两端均须满足范围条件、配置身份匹配且有厂家卖点。重算退出候选的原批准关系暂停引用，上游历史保留。历史清单无 scope_rule 时仅允许价格监控成员。

新批次的 `group=pool` 仅统计机型池表中通过上述检查的成员。项目、品类、名单版本、型号或品牌冲突须复核。同一机型在配置、周表、日价或原榜单独出现，只保留核查证据。作为本品主体看 `own`，作为外部对手须同时满足 `in_pool=true` 和 `own=false`，再按当前已批准的方向查关系。名单内没有关联卖点的机型不进入本批分析。原选购图的反向证据和历史版本保留。

已批准的外牌指向本品的关系只用于被影响本品反查，标记为 `reverse_only`。保留其原始方向和依据，禁止将本品当成对手计算指标或增加竞品数量。

## 从年初累计到指定业务周

先按品类核对源表的实际业务周和两类渠道。跨品类取共同连续截止周，各品类多出的周单列。按今年机型池回看过去的销售会受入池时间和选样影响，结果只说明当前名单的历史表现。没有当时的名单与关系证据时，不能声称该机型在当周已经入池、成为竞品或拥有当前卖点。

```sh
python3 -B -m tools.metric_graph --category "$CODE" sql --year-through "$THROUGH" |
  psql -XqAt -v ON_ERROR_STOP=1 > "$WORK/$CODE.jsonl"
python3 -B -m tools.metric_graph.published --store "$STORE" --category "$CODE" \
  --year-coverage "$WORK/$CODE.jsonl" > "$WORK/$CODE.pairs.json"
```

`--year-coverage` 只读核验当前已批准的本品关系及其补充批次，按同一周、同一渠道两端销量均为正输出共同销售周。两渠道同时出现只计一周，保留分渠道周次。无共同周仅表示不可同期对比，仍保留关系。此回看不改写原图和 MCP。

构图用同一时间范围生成清查、候选回放及回执。连续从第 1 周开始的输入生成 `window=ytd`，满 8 周增加 `recent_4` 与 `prior_4`，满 26 周增加 `recent_13` 与 `prior_13`。其他输入为 `requested`。例如共同截至 26W49，近四周为 W46–49，对照 W42–45，近十三周为 W37–49，对照 W24–36。按渠道比较等长窗口，缺周不前移、不补零。窗口量、额分别校验完整性，均价用总额除以正的总量。缺报时另列实报小计、量额同报周的加权均价及覆盖周数。监控报价不替代成交。

## 沿用基础市场分界

在有同版 `tools.value_battlefields.markets` 的建图环境中，传入当前选购批次的绑定清单及其市场配置。程序用原事实快照、原范围和渠道复核选购运行摘要的分界，冻结标签和来源摘要。分析期每周按机型、渠道的成交均价归档，恰在分界值时进入较高档。累计分布按周归档后再加总销量。未划档的市场按实价比较，缺入口、缺价或缺市场归属分别列明。未传分界输入时不推算价格带。行业报告中的其他样本分界不混入本批。

```sh
python3 -B -m tools.metric_graph.pool "$CODE" --sql | psql -XqAt -v ON_ERROR_STOP=1 > "$WORK/$CODE.materials"
python3 -B -m tools.metric_graph.pool "$CODE" --input "$WORK/$CODE.jsonl" \
  --evidence "$WORK/$CODE.ev" --replay "$WORK/$CODE.replay" --materials "$WORK/$CODE.materials" \
  --market-binding "$BINDING" --market-config "$MARKET_CONFIG" \
  --out "$WORK/$CODE.scoped"
```

以新目录的 input.jsonl、pool.ev 作为 build、verify、release audit 的输入。检查 impact.json、按机型与渠道周的独立 SQL 对账、市场与战场成员、抽样日价和 MCP 回执。回执固定摘要并对应同一份筛选后的输入。按下文指引审核发布，品类 current.json 指向批准事件，候选文件不可变。manufacturer_only 表示已关联原始资料，未经产品语义审定。卖点按最新有效期的标题或描述取证，保留原栏位。待补业务数据只保留 VOC 消费者反馈，语料覆盖是 VOC 的配套证据。周次连续性和量额对账在程序内校验。

[指标目录](indicators.py) 记录计算条件、依赖和结果字段。[计算程序](measures.py) 写入 measures.jsonl。基础周量价详见 reconciliation.jsonl 及 MCP 引用。市场、份额、集中度和排名均以实报样本为限，价格带引用同版基础市场分界。战场按成员集合分别计算，未归属机型不补推。日价仅覆盖采样日，倒挂只作为报价信号。

```sh
python3 -B -m tools.metric_graph.published --store "$STORE" --category "$CODE" \
  --metric sample_units --where group=pool --where week=26W49 --where channel=平台电商
python3 -B -m tools.metric_graph.published --store "$STORE" --category "$CODE" --seal
```

将 --seal 输出置于品类 objects 同级目录。固定摘要后由现有 MCP 发布程序读入，授权与图包取交集。选购版本必须一致。无本品时禁止签发本品服务。图包与 MCP 分别验证回退。发布目录、回执、机型与原材料仅限受控环境。

首批用冰箱验证机型名单、配置身份和周成交。目录位于 [catalog.json](../../configs/metric-graph/catalog.json)。7 套品类配置用于定位来源。只有本次冻结输入中可核实的数据才参与建图，其他来源区分目录登记和待补证据。本包为候选审阅结果，不切换当前业务入口。

## 补充来源与逐类验收

### 按机型查看可用证据

保留名单中的机型和已核实的周成交。使用 `inventory-sql --through 26W49` 生成只读 SQL，用与周数据相同的品类和名单版本执行，并将 JSONL 结果通过 `evidence --inventory` 一并冻结。截止周须等于分析窗口末周。复核后沿 `sku → has_availability → availability` 查看证据，或使用 `trace --start sku:机型码 --sku 机型码`。年内有记录周数、有正销量周数和最后有正销量周仅供覆盖核查。分析窗口内销量、销额和均价各自的可用周见 `metric_weeks`，逐渠道缺报仍查 coverage.json。缺记录与报零分开处理。

产品组已关联时标记 `linked`。有同款厂家卖点、还未关联产品组时标记 `pending_graph`。无原始行、只有空栏、身份冲突和未核验上游图分别标记 `no_source_row`、`empty_claim_fields`、`identity_review` 和 `graph_not_checked`。未附清查文件的历史包仍按原输入回放。原表行只能用于核对，不能直接生成已批准主张。选购、市场成员和厂家卖点各自使用上游图的实际关联，缺失时不补造关系，亦不把缺口解释成产品没有该能力。

竞品日价分类采用冻结的业务名单。使用 `evidence` 时附加 `--checker-policy "$WORK/checker-policy.json"`。业务文件由受控存储提供，格式见 [CheckerPolicy](checker_policy.py)。旧批次未附此文件时维持原有摘要和分类，禁止把新名单反推为旧批准记录。新名单或匹配原则变更需要新版本，并按来源重新验收。

- 先排除 `own=true` 机型和已确认的本品京东店名。名单外、身份不明、品牌归属冲突和非池内记录不参与竞品报价。排除原因和原行证据保留在审计明细中。品牌冲突仅待核，不修改本品标记。
- 京东自营一律归渠道。其他京东店按全名精确匹配 `official_names`，仅去除首尾空白，未做相似度、关键词或品牌推断。命中标记为暂按官方报价，其他已知店铺归渠道，缺失店名或平台保留未知。
- 从 `source:checker` 沿 `classified_by` 读取规则，再沿 `allows_shop` 查所用清单。每条可用报价的 `priced_under` 边记录判定原因，命中名单时另有 `matched_shop` 边。店铺归类不保证价格、库存、权益或实际成交。

按下文先冻结周数据。日价只读 SQL 按指定日期读取两张表，用获准的 MySQL 客户端以 batch、raw、skip-column-names 模式执行，将结果留在受控目录。保留未定类原始命中供排查。按品类筛出证据后构建新目录，旧包仍可按原命令核验。

```sh
umask 077
python3 -B -m tools.metric_graph --category "$CODE" daily-sql --days "$DAY" > "$WORK/prices.sql"
python3 -B -m tools.metric_graph --category "$CODE" evidence --daily "$WORK/prices.jsonl" \
  --domain "$WORK/$CODE.domain.json" --operators "$WORK/operators.jsonl" \
  --voc "$WORK/voc.jsonl" --voc-project "$VOC_PROJECT" > "$WORK/$CODE.ev"
python3 -B -m tools.metric_graph --category "$CODE" build --input "$WORK/$CODE.jsonl" \
  --evidence "$WORK/$CODE.ev" --out "$WORK/$CODE"
python3 -B -m tools.metric_graph.release audit --category "$CODE" --input "$WORK/$CODE.jsonl" \
  --evidence "$WORK/$CODE.ev" --out "$WORK/$CODE" > "$WORK/$CODE.audit"
python3 -B -m tools.metric_graph.matrix "$WORK" > "$WORK/matrix.json"
```

- 原料格式参考 [可复现的小样](test_evidence.py)。没有供数的可选来源省略参数。日价保留时点、原行编号、平台商品与 SKU、优惠摘要、上下架和库存。页面价、监测到手价与成交均价分开。搜索重复只合并完整同键同报价，冲突继续保留但不计入无冲突的价格覆盖数。店铺证明按 [Operator](daily.py) 逐行提供，经营主体为 `hisense` 或 `channel`，须附证明和有效期。京东自营店归渠道。京东旗舰店缺主体证明时官方价留空。
- `domain` 由有权访问原图的采集方提供。先查同实例当前选购图及上游指针，核对发布清单、逐文件摘要与映射，再冻结事实节点、成员边、产品组和已批准有向关系的引用。附该期旧量价用于影响比较。构图本身不访问在线实例，复核时应重新核对入口。跨战场去重调用 `member_union`，分母只覆盖给定集合。旧选购关系未自动获批用于新数据。
- VOC 按项目映射、放行版本、样本、机型、月份、平台、主题和指标逐行提供。保留分子、分母类型、分母、有效文档数与来源引用。此接口仅处理汇总和证据引用，原评仍按来源权限访问。厂家主张与消费者反馈分开。
- `release audit` 重新构图和校验所有文件。传入 `--compare` 加上一轮同品类 audit 文件可查名单、来源与受影响输出。旧定义内容发生变化必须使用新版本号。可选 `CODE.replay` 绑定 `category_code`、选购清单摘要 `manifest`、audit 中的周原料摘要 `weekly` 和分品牌的 `packets`。每项用 `archived`、`baseline`、`corrected` 保存原归档、原输入重跑和更正后重跑的起点到有序候选机型码数组。须用同一个选购程序、审核排除项和范围，独立进程按品类回放。原候选顺序或起点范围不符时停止比较。七个品类同周窗全部完成后执行 matrix。
- 独立图包发布仅面向获批的图包存储。授权人复核缺口并出具 JSON，字段为 `review_status=approved`、`reviewer`、`reference`、`audit_sha256`、`previous`（当前事件摘要，首次为 null）、`action`（publish 或 rollback）。使用相同审计输入将 audit 子命令替换成对应动作，追加 `--store`、`--approval` 和独立核实的 `--approval-sha256`。存储目录须由发布方控制。回滚重新核验上一个包并单独审批。该入口不改变 MCP 或上游图的现行版本。

## 生成和复核

在仓库根目录用 Python 3.11+ 运行。仅使用标准库和现有事实图代码。先设置受控工作目录 `WORK` 和获准的只读 PostgreSQL 服务名 `PGSERVICE`，不把明细、连接信息或 MCP 回执放进 Git。

```sh
umask 077
python3 -B -m tools.metric_graph --category REFRIGERATOR sql --weeks 26W47 26W48 26W49 > "$WORK/read.sql"
psql -XqAt -v ON_ERROR_STOP=1 -f "$WORK/read.sql" > "$WORK/frozen.jsonl"
python3 -B -m tools.metric_graph --category REFRIGERATOR build --input "$WORK/frozen.jsonl" --out "$WORK/review"
python3 -B -m tools.metric_graph --category REFRIGERATOR verify --input "$WORK/frozen.jsonl" --out "$WORK/review"
python3 -B -m tools.metric_graph --category REFRIGERATOR trace --input "$WORK/frozen.jsonl" --out "$WORK/review" --start metric:asp --sku "$SKU"
python3 -B -m tools.metric_graph --category REFRIGERATOR trace --input "$WORK/frozen.jsonl" --out "$WORK/review" --start source:retail --reverse
```

- 同一只读事务按项目、品类和指定 ISO 业务周导出名单、配置、完整周明细及独立 SQL 对账值。先核对目标品类的字段及原生行号模式，跨源连接不在此程序中执行。表名取自品类配置。输入不是全市场分母。
- 机型码只在同项目和品类内关联。保留完整型号后缀，匹配主品牌或有证据的子品牌。平台商品标识不能用作机型码。`own` 和 `in_pool` 互相独立。冲突、未匹配、未知的机型保留在名单中并隔离其周记录。
- 复用 [事实图](../fact_graph/README.md) 对同一批次同一源表的完整行判重，量额计入同一组行。SQL 以全行 DISTINCT 再分组，逐组校验计入行数、销量、销额和销额除以正销量的均价。缺量、缺额、零销量、未报周分别保留。均价不能对渠道均价做算术平均。监控报价不能补周成交。
- 从指标正查定义、依赖、字段、规则和批次，同时列出直接提供该指标的工具引用。指定 `--sku` 可取该机型的周渠道对账记录和证据 ID。逆查显示来源变化可能影响的指标和工具，是否影响具体周次要结合覆盖记录。
- 每次构建要求新目录。复核使用同版配置、原始冻结文件和相同回执重建，逐文件比对后检查端点、作用域和事实键。保管原始文件摘要与版本，回放历史批次时使用其对应提交。

| 文件 | 用途 |
| --- | --- |
| manifest.json | 项目、品类、批次、口径版本、输入及逐文件摘要、计数 |
| roster.jsonl 和 coverage.json | 身份、证据、实际出现的渠道、各机型的缺报周和缺失指标。未观测到的渠道不推断覆盖 |
| weekly.jsonl 和 reconciliation.jsonl | 周节点、原始来源行标识或内容摘要及次数、判重前后量额、控制值摘要 |
| nodes.jsonl 和 edges.jsonl | 带版本和审阅标识的节点、关系。事实明细按证据 ID 回查 |
| tools.json | 获准工具的输入、适用条件、输出路径、核查状态及本次观测证据 |

## MCP 对接与验收

生产构图程序只读取获准材料。未提供工具回执时，三个候选引用一律记作 `not_observed`。从获准渠道取得同一批次的工具清单及结果，通过 `--receipt FILE --receipt-sha256 SHA256` 传给 build、verify 和 trace。摘要必须来自可信交付记录。回执是 JSON 对象，包含下列内容。

- `input_sha256` 为本次冻结文件摘要，`revision` 为 MCP 实现版本，`version` 为快照版本，`source` 为 sample 或 published。
- `scope` 保留工具共同返回的 instance、source_id、project_id、category_code、snapshot、fact_manifest_hash。原榜的额外期间及算法字段保留在原响应中。
- `tools` 为 SDK tools/list 的工具数组，`results` 以工具名为键，值为对应原始 structuredContent，保留数字精度与证据 ID。实际授权始终由上游服务复核。每个工具一次响应，多组请求分别保留回执。
- `declared` 只表示接口声明，`missing_field` 表示缺少所需路径，`sample_checked` 仅代表样例，`capture_checked` 仅限本次对得上的证据。不能据此推断其他周、机型、权限或当前线上状态。无结果时不推算填入。反查工具只登记选购关系和原榜证据。

单测使用 `python3 -B -m unittest discover -s tools/metric_graph -t .`。CI 额外在内存中加载固定版本的 [GTM MCP 报告实现](https://github.com/zssggle-rgb/catforge/tree/816856f975b9f995e1241253a7efc2a0c37a8263/apps/gtm-mcp)，通过 SDK 列出并调用三个既有工具。验收使用合成机型和两周成交。A02、A03、A04 对照销量、销额、成交均价，A05 分别对照增减台数、相邻周证据与按百分数返回的环比增长率。缺少基数或基数为零时保留空值。8A07 核对 A−X 销量差，8C03 核对 X−A 均价差。组合题同时核对双方增减台数和本周成交均价差。结果保存在 CI 的 metric-replay 工件中。题号和测试样例不进入运行图。本测试不验证智能体自主选工具或线上真实数据调用。
