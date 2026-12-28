# 七品类定期更新

本作业只在图谱工厂内运行。MCP 继续使用已安装的导出、激活和只读查询程序。服务没有新增建图、批准或管理入口。

启用[专家图正式周更新](WEEKLY_EXPERTS.md)后，周六在量价与资料批次稳定后执行品类对账、增量及全量计算、独立验收、打包、切换与双端读回。配置 materials 后自动对照增量与全量资料图，按需启动单款画像和接入检查。工厂生成与授权调整、品类语义定版分开。

| 北京时间 | 作业 | 处理 |
| --- | --- | --- |
| 每天 01:00 | routine | 一次取两路报价，回看最近七个完整日，停机后从上次截止日补齐。核对名单身份，沿用已批准画像和封存周成交。 |
| 周六同一轮 | routine 内的周处理 | 另查共同完整周、机型池、配置、定位和卖点。合并当轮报价，按品类生成一份候选和资料复核底稿。 |

启用[本品与竞品入池和基础数据检查](POOL_ADMISSION.md)后，同一轮常规更新成功或无变化时，再从已读取的两路报价中核对名单外机型，并按本品品牌范围同步池内角色。名单、量价、画像、整图和两个服务入口共同验收。规格复核结束后输出逐项检查清单。

只安装一个定时器。按实际启动时的北京时间判定星期。手工入口 daily、weekly、profiles、history 保留原有扫描范围，可用于受控排查。历史复核不定时运行。数据库在只读事务内抽取。周量价按完整行去重，按 SKU、业务年周和渠道对照独立 SQL 汇总。普通日不查询源周成交表和厂家资料。对有变化的品类，仍会使用封存输入重编不可变事实图包。提前周缓存不直接发布。连续跨年保留历史周并按业务年度重算累计。

每次 routine 检查生成 `actions.json`，普通日的 `profile_checks=null` 表示本轮没查资料。周六量价生效或确认无变化后，`result.json` 的 `profile_batch` 指向用同次抽取生成的资料复核批次。其 unchanged 只描述资料复核本身。量价状态以父批为准。详见[各类资料应该改哪些图以及下游如何读新版](UPDATE_DESIGN.md)。

## 变更分流

- 范围取机型池本品或监控机型。非本品且在监控池内的机型才可作竞品。无卖点、身份待核、资料歧义分别列明，不能生成竞品边。前三槽保留定位资料，卖点取后十槽。
- 池内补充机型经复核改为本品后，从 supplemental_competitors 移至 supplemental_pool_own，保留原 peer_increment 批次、方向、证据和反查索引。导出时逐款核对池内身份和授权，拒绝本品指向本品。验收时从本品表现入口读取改归本品的机型，从竞品影响入口读取其余竞品。之后再发生身份变化仍需复核。
- 用当前图冻结的规格规则与渠道价格带，按配置核验例外。价格初筛保留同市场、同周、同渠道的有向比较和旧关系。旧版文字命中只供封存摘要核对。卖点、同一槽位和相似价格都不能单独确立共同战场。
- 只允许事先授权的同范围事实更新自动发布。名单、身份或授权标记改变，已批准机型失去资格，旧资料期缺失、重复或无法唯一对应，已发布周组消失或报价不完整时仍拦截。replay 仅在当前样本上重放待补画像的机型，永不发布。
- 有正式检查点时按 SKU、型号、品牌、品类和资料期对照各期厂家资料。只在比对副本中还原旧行号，以原算法复算定位和卖点摘要。source-changes.json 保留原始变化 control、当次指纹和新旧引用 references。行号相同不代表内容相同，位置相同也不能跨期认领证据。
- report.json 的 semantic 为阻断项，pending_profiles 为单独待核项，eligible 表示当前源资料可用数，approved 表示正式范围。仅补标签、更改配置、在原名单内首次补齐资料等会生成 review.json，保持原画像、指纹和关系。未获批机型的量价也不进入正式图。即使事实刷新成功或没有量价变化，也应检查 pending_profiles。管理员按旧关系、原始材料、变化和审核包复核，经既有业务审批流程定版，再绑定对应的 seed 和 checkpoint。不得手改审核状态。
- 日价单独更新两来源的完整分区。周成交从同一次快照取业务周、成交行和独立汇总，名单、配置、厂家引用均取旧批准版。更新后的输入需与源表在批准范围内的变化逐项一致。发布前再次核对资料基线、审核包、名单、配置、画像、竞品关系和已批准的价格带依据。每次量价更新后继续对照原资料基线，避免待核变更被自动吸收。
- 价格来源和店铺规则取自当前受审证据。覆盖门槛 floor 是运行保护参数，对比同来源最近批次的记录数和新周两渠道的机型数，另检查本品监控时段。数据源未提供完整批次信号时，数量检查无法证明绝对完整。

## 跨品类刷新（#350）

- 用 `market_policy.compile_market` 将受审目录、价带、例外和成交日历编译为 `market_policy`。沿用各市场各自的规格、计量和价格定义。有明确实价例外时不推测界值。核对同品类完整型号和同条登记记录的品牌或子品牌，缺失或冲突的资料待核。
- `market-screen/v2` 的 `activity` 保存变化机型分渠道最近一次有效成交周次、价格和来源。未见有效成交时为空。独立检查按成交汇总重新找出两个方向应保留的价格候选，防止遗漏反向影响或把历史价当成现价。暂缺新版语义时只生成待审材料。旧图迁移预演由已采纳的标准、同一购买问题及原文共同确认，不自动定版。
- 当新版画像、同版价值证据和购买理由归属均已核收，调用品类程序的 `chain_stages.refresh_relations(data, previous)`。传入完整授权范围的单款材料、成交、规则和经核验的归属记录。复用全量的市场、战场、竞品排序和反查程序，重算确定性结果，旧图仅用于比较哪些机型受影响。调用 `chain_check.verify_relations` 复核。新理由缺少归属记录时返回上游审核，禁止用旧初筛补齐。输出仍为候选，未接入自动发布。
- 对新增、撤回或迁移的机型，先在隔离副本重放，再按机型对比市场成员、战场证据、竞品双向关系、主榜和待核清单。按 [多品类清单](../../apps/gtm-mcp/category-expert.md#多品类清单) 分别装载、核对与回退。

## 待核资料的只读影响分析（#342）

在隔离工作目录使用已登记的刷新环境与只读数据库角色。SITE 为刷新配置文件，BATCH 为同一站点下已完成且状态为 unchanged 的 profiles 批次目录。以下命令只向标准输出写报告，文件须留在受控环境。

```sh
umask 077
python -B -s -m tools.graph_refresh.profile_impact "$SITE" "$BATCH" > impact.json
python -B -s -m tools.graph_refresh.profile_impact "$SITE" "$BATCH" --check impact.json
```

程序逐品类核对正式事件、检查点、待核包、原始资料指纹、已批准关系和市场规则。批次没有保留临时源行，按原业务截止周只读回查资料和成交记录是否存在。资料漂移、名单不符或基线变动会中止，不能借新资料还原旧期。周成交信号来自本次回读，按截止周区分正销量记录、仅有观测和未观测。它不代表销售总量，也不补入正式范围。复验须在相同来源状态下进行。

| 建议 | 可复用内容和待查范围 |
| --- | --- |
| reuse | 复用原画像。限同一期、同槽空标签补充，去掉标签变化并还原引用后各期摘要须一致。新数字或找不到相邻文字依据转复核。文字重合只用于排除明显异常，标签不成为新增承诺或证据。 |
| local_evidence | 保留市场，核对变动参数、画像证据及受影响款的双向旧比较。 |
| market_move | 同一套规格规则确认原市场和目标市场，列出两个市场、关联画像、战场及旧、新比较范围。 |
| first_profile | 原名单内首次符合条件，提示后续五组单款工作。无当周正销量记录或无可比邻居时不建议进行当期排序。 |
| review | 原文、定位、范围或其他资料变化无法可靠解释。保持待核，禁止直接复用。 |

只读入口复用原采集口径、候选校验和依赖分流。独立检查按原证据核对建议，不调用建议生成函数。existing_directions 保留旧比较方向，possible_directions 是按方向、渠道、证据列出的待查对象。screen_only 只能提供原文回查线索，不能把关键词命中计入正式战场。field_review 列出缺值或字典口径未明确的字段，其他字段仍须遵守 boundaries。程序不读图、不推断厂家承诺，也不从已登记功能推断具体效果。

报告始终为 pending。此命令没有建图、批准或发布选项，定时刷新不会消费报告。包含真实机型、资料引用和经营信息的报告不得入库。

## 部署与验收

1. 用独立 PostgreSQL 只读角色查询机型池、厂家资料和受控品类的配置、周量价表。MySQL 复用价格读取服务账号及 TLS。主进程需能切换服务用户、写入正式目录并调用已有发布程序。受控文件不可进 Git。
2. 在私有配置中登记 graph、app、plan、primary、state、seed、reader、database、channels、markets、overrides、prices、endpoint、token、floor、reserve_bytes 和 publish。prices 指向原有 user、libs、profile、env。token 只存文件路径。seed 下的 raw 与 input 必须对应当前审核记录，首次启动对前三槽建基线。审批配置 approval 使用 scope=routine_facts，必须有独立来源的 reviewer、reference、review_status。保留私有配置和凭据的原有访问限制。
3. 在源码根运行，PYTHONPATH 包含本次代码、已安装的 MCP 代码和配套 ops 目录，使用服务的 Python 环境。先设置 publish=false，运行 `python -B -s -m tools.graph_refresh history SITE` 和 `python -B -s -m tools.graph_refresh replay SITE`。核对七品类图包和审核报告。通过后才设置正式配置 publish=true。
4. 运行 `python -B -s -m tools.graph_refresh.units SITE PROGRAM OUTPUT`，校验并安装生成的单元。服务执行版与 SOURCE_COMMIT 一起切换。确认已有七品类检查点，启用 catforge-refresh-routine.timer，停用旧 daily、weekly、profiles、history 四个定时器，核对下次执行时间和实际程序版本。检查 systemd 日志、state/journal.jsonl、受限 alerts 目录和 *.failed 标记。只有处理完对应异常才能归档告警。
5. 每次发布前检查上版事件、配置、证书、MCP 版本和已批准关系。切换后经原 MCP 入口核实七品类、分页明细、合计、各分析入口和过期版本拒绝。连续执行相同输入应得到 unchanged。源数据、服务发布和指针更新横跨不同系统，采用固定版本、切换前复查和失败补偿，服务重启可能短暂不可用。

## 已有画像的局部证据候选

只读使用已核对的 `profile-impact/v1`。在单独的私有目录按下列顺序运行，模型步骤还需把仓库的 `tools/sku_profiles` 加入 PYTHONPATH，并使用已有的模型运行环境。每个已挂接的专家图包提供一对清单和已授权摘要。没有绑定图包时，验收只覆盖基础发布层。

```sh
umask 077
python -B -s -m tools.graph_refresh.profile_reuse freeze "$SITE" "$BATCH" impact.json --pack "$MANIFEST" "$SHA" > frozen.json
python -B -s -m tools.graph_refresh.profile_reuse review frozen.json --model "$MODEL" > answers.json
python -B -s -m tools.graph_refresh.profile_reuse build frozen.json --answers answers.json > candidate.json
python -B -s -m tools.graph_refresh.profile_reuse check frozen.json candidate.json --answers answers.json
python -B -s -m tools.graph_refresh.profile_reuse freeze "$SITE" "$BATCH" impact.json --pack "$MANIFEST" "$SHA" > after.json
cmp frozen.json after.json
```

将输入、答复和程序版本单独封存，复验使用可信输入。文件含业务资料，不能上传仓库。可跳过 review 并在后两条命令省略 --answers，缺少判断的配置或比较保留待核。模型只接收变动字段定义、原有厂家卖点和比较短句。相同调用在同批内复用。检索词限同一来源版本及字段定义，并回到双方原句匹配。命中只表示需要检查，未命中也不证明产品缺少能力。品牌之间不共享原文支持票。发现宣传与配置矛盾时按同款同期核对宣传原图，保留出处，不从未宣传推断功能不存在。

重复调用 review 时可加 `--reuse answers.json "$DIGEST"`，摘要取此前封存的候选中 readings 字段（规范 JSON 的 SHA256）。仅复用相同输入、模型、步骤和提示词下的既有答复。超时和输出不完整的调用可单独补做。检索使用推理模式，按步骤设置上限，不做自动循环重试。答复中的 usage 记录原始调用量，重放时不重复计费。

用 `project(base, candidate)` 在内存中读取通过检查的单款候选。原图及专家图包保持只读。新增标签仅在候选来源记录中，旧引用仍指向旧原文。登记事实可在候选中替换原值及定义副本，支持范围限于字段定义。缺值、冲突、直接关系依赖未解决或涉及独立专家包配置变化时保留旧值，单独列出 hold。比较仅生成复核范围，不改写原决定。检查结果 verified 表示候选差异符合约束，所有记录仍为 pending。没有发布或批准入口。

## 按争议字段回查原图

该命令仅生成待核的文字出处。先读通过核验的变更清单。只检查已有画像中局部配置变化与市场迁移两类记录，在指定字典中逐字段比较登记值与本款卖点。只有原文写出互斥值且同一卖点未同时出现当前值时才查图。改行号、补标签、仅改变市场或卖点缺失均不触发。未配置的字段没有核查结论。空调示例见 `image_questions.example.json`，不把示例的字段和词表套给其他品类。

在已授权的私有目录运行。沿用定期更新作业的只读来源。图片查询账号需对厂家资料和图片表有 SELECT 权限。默认沿用已有读取账号，必要时可通过 `--image-reader` 指定已授权的读取账号，命令不授予权限。OCR 步骤才需要单独的识别环境。本次使用 Python 3.12、rapidocr-onnxruntime 1.4.4、onnxruntime 1.20.1、numpy 1.26.4、opencv-python-headless 4.11.0.86 和 Pillow 11.3.0。不要改动线上作业的解释器。

```sh
umask 077
python -B -s -m tools.graph_refresh.profile_image freeze "$SITE" "$BATCH" impact.json "$RULES" > input.json
python -B -s -m tools.graph_refresh.profile_image scan input.json --host "$IMAGE_HOST" > ocr.json
python -B -s -m tools.graph_refresh.profile_image build input.json ocr.json > findings.json
python -B -s -m tools.graph_refresh.profile_image check input.json ocr.json findings.json
```

已知图号时用 `freeze --only-image ID` 限定范围，可重复指定。只有独立对照才额外使用 `--audit CATEGORY SKU FIELD`。核对来源行、同款同期资料和品牌后，优先检索已封存的同批图文。无索引时按表内图片 ID 顺序有限抽查，找到所有问题即停，每款最多取 3 张。图片顺序不代表卖点顺序。单张 OCR 读取整张可见文字，动图只取预览帧。表格数字要求能定位同一行的表头。输出只列命中原文、区域、来源和问题，不生成能力或新旧值裁定。

输入、OCR 和结果文件保存在授权目录，不入库。另存验收回执，下一次 `scan --reuse INPUT OCR DIGEST` 使用原输入、识别文件及回执的 ocr 摘要。同批同一附件和引擎版本可以直接查缓存。跨批要重新取图，内容与识别版本未变时复用文字。要核对同一地址是否换图，应省略缓存。图片通过显式指定的 HTTPS 域名读取，不跟随跳转。输入文件和识别文件是独立复验的受信来源，复验前按原批次重读核对并保留摘要。

`found` 仅表示出现了指定文字，须结合原句判断否定、选配和适用型号。`not_seen` 仅限所查页可读部分，`unavailable` 表示无法充分读取。两者都不能推断产品缺少功能。检查结果仅校验文字命中、来源与范围，不涉及入图或发布。

## 规格纠正后的市场迁移预演

在隔离目录中使用同一批次的 `profile_impact` 结果、当前品类竞品政策和字段核查规则。只读取已有资料。若有同批原图核查，传入已封存的三个文件，不再识图。没有图证时仍保留文字冲突。程序不会批准规格、调用模型或发布图谱。

```sh
python -B -s -m tools.graph_refresh.market_move freeze SITE BATCH IMPACT POLICY IMAGE_RULES --images INPUT OCR REPORT > base.json
python -B -s -m tools.graph_refresh.market_move build base.json > move.json
python -B -s -m tools.graph_refresh.market_move check base.json move.json
```

- `freeze` 复核资料变化清单、实例、周次和来源摘要，只纳入政策所属品类的 `market_move`。规格与宣传冲突、卖点同时变更、分界缺失须先复核。保留可信的输入摘要和检查回执。离线复验绑定这份输入，不能代替核对线上当前版本。
- `replacements` 只替换迁移型号。按同一条原文关联任务、关注点和卖点，沿用目标市场的购买问题。原有购买问题只复用仍可定位的引文，补录画像用同槽位资料。仅 `supported` 计入定性覆盖，`conditional`、`review`、`unknown` 分别保留条件、线索和缺证。冲突字段、选配和原始工况不得用于断言标配、性能高低或市场角色。
- `before` 与 `after` 固定同周、同渠道、同一套已发布的分界。市场名单包含缺成交记录的产品，`observed` 为有记录的子集，缺记录不补零。战场可重叠，不能相加算市场总量。
- `withdraw` 仅列原来同市场、迁移后失去前提的同市场或同预算关系。`recheck` 保留其他待核关系，未涉及的关系沿用基线。按每个受影响的方向和渠道重算备选顺序，先看共同问题数，再看价差与稳定编号。仅有价格的条目标为 `price_only`。用 `shared` 中的引证编号回到两侧的路径、原文及适用条件。`current_quotes` 单列双方现用资料中仍有逐字片段的共同问题，不要求跨期槽位相同。排序用于复核，不自动认定主要竞品。
- 对手没有正式战场时，`profile_checks` 仅在受影响的比较名单内用同一套规则读取已有画像。可复核的共同问题写入 `profile_review` 的 `leads`，不计入战场覆盖、正式共同问题数或排序。
- 两份私有 JSON 配套使用，移除预演结果即可退回原视图。检查成功仍为待审，禁止把输出直接写入正式入口。

## 故障恢复

发现 transaction.json 时下一次刷新会停止。确认没有其他发布，使用同一程序和正式配置执行 `python -B -s -m tools.graph_refresh recover SITE`，核对计划、事件、授权和服务。人工退回最近一次成功发布使用 rollback。若现有入口已被其他版本接管，先核对新旧版本，禁止覆盖后续发布。受控版本和服务包需纳入现有空间管理，保留回退目标，低于磁盘预留量时停止刷新。
