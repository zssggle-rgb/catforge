# 按清单生成单款画像

## 五组独立候选批处理（#151）

入口为 `sku_openclaw.py`。操作人登记部署单，OpenClaw 提交绑定版本和范围的订单，专用 Python 执行器通过 `category_pipeline/start.py --await-sku-order` 调用单款队列。批次结束后，同一会话接收结果摘要并签收。智能体不能在订单里添加型号、指定命令或修改分析结果。这个动作不会创建图实例、写图、替换旧五维文件或启动下游。

部署单为 JSON，字段如下。

| 字段 | 填写规则 |
| --- | --- |
| `action`、`run_id` | `build_sku_profiles` 和批次唯一标识。每次独立验证换新标识 |
| `program_sha256` | 从本次封存代码的 `sku_checkpoint.program_hash()` 读取 |
| `input` | `run` 指向封存事实目录。其余为 `brain`、`source`、`manifest`、`dictionary`、`category`。分别核对目标实例、来源、事实清单、字典文件摘要、品类 |
| `scope` | 非空数组，逐项填 `sku`、`brand`、`model`、`evidence_sha256`。首次生成时单款证据摘要可为 null，复跑封存样本时填写旧证据文件摘要 |
| `catalogue_sha256` | 可填同品类 `claims-terms.json` 的文件摘要，仅用于第二组独立查漏。首建填 null，只使用本款原文 |
| `engine`、`scheduling` | 模型标识和 `scheduler.Schedule` 的并发、单款重试、限流参数 |
| `reuse_from` | 独立试验填 null。增量任务可指定同一部署目录中已结束的批次名，原批次只读 |

在隔离目录中，使用测试环境的 Python，部署单、程序和测试材料分别校验。模型凭据由运行环境提供。输出目录由测试账号独占，其中包括模型原始回执，不导出给客户。

```sh
python -B tools/sku_profiles/sku_openclaw.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$AGENT_WORKSPACE"
python -B tools/sku_profiles/sku_acceptance.py "$PLAN" "$PLAN_SHA256" "$ACKNOWLEDGED_REPORT_SHA256"
```

- 首次任务在部署单同级的 `orders/<run_id>` 和 `candidates/<run_id>` 留下订单、回执和结果。阶段文件记录生成、反查、纠错和复验。各款 `bundle.json` 为候选，`receipt.json` 记录候选与检查步骤摘要。
- 同一任务因进程中断而重启时沿用原部署单和订单。已完成的单款按回执读取，未完成的单款逐步重放，已封存的模型回复会再次经过当前版本校验，缺失的调用才重新执行。批次签收后不再原地重跑。新批次复用时，原件、模型、程序依赖或实际输入变化都会使对应检查点失效。
- `complete` 表示五组完成，`partial` 表示保留部分有据内容且存在待核，`review` 表示阻断本款后续组，`failed` 表示执行故障。遇限流按队列退避，严重服务故障暂停。调度结束、独立复验和业务认可分开记录。
- 验收从签收的报告摘要开始，校验范围和逐款封存件，禁用模型重放，重算原文位置、需求交集、关联与整机视图。业务复核另看主要购买理由是否保留了选择场景和比较依据，哪些方向因证据冲突被隔离。厂家承诺与真实购买行为分开。任何待核项都不能充当新品类结论。

## 封存需求与画像关联的局部回放（#136、#151）

第三组保留两次需求识别和原有独立检查。对引用不同或综合未通过的项目，额外核对同一原文栏、已验产品卖点、产品独立查漏及两份需求中的标准。每份原始回答只在原请求摘要一致时复用。无需模型凭据。

```sh
python -B tools/sku_profiles/replay_evidence.py "$PLAN" "$PLAN_SHA256" \
  "$ACKNOWLEDGED_REPORT_SHA256" "$NEW_COMPARISON_FILE"
```

单款 `demand_view.py` 通过 `--product-review PRODUCT SHA APPROVAL SHA BLIND SHA` 接收同源产品画像、审查决定和产品独立查漏。五组批处理直接传入这三份原件。原调用方未提供完整依据时保留原行为。

- `evidence_review` 区分共同引文、逐次引用、同栏原件和额外片段。完整商详只供核查。原来已通过的方向保留原文及比较口径。
- `narrowed` 保存原驳回决定和局部可用的证据路径。只在两份标准均被核定、来源可唯一定位到同一消费者问题与产品利益、没有待裁决的场景条件时复用独立查漏问题。原被驳回的总结仍隔离。没有明确原因的 HOLD、争议标准、多个可能归属继续待核。
- 第四组对这类问题按原文建立关联，标记 `origin=原文回查`，不借用原模型的提名。仅用于说明做法的单次片段记入 `context_only`，不进入直接比较依据。新增问题计入部分可用状态。
- 回放核对原签收报告、逐款原件和回执，若原已通过的方向、关联、别名或争议项变化则停止。输出另存为候选对照文件，包含前后视图及原文，仅限内部验收。没有重新评定第五组、品类价值或消费者真实偏好。

## 原五维分析入口

空调配置锁定 `skills/catforge-sku-profile/SKILL.md` 的 SHA-256。沿用首轮的整款通读、五维拆解与证据规则，同一次模型分析提炼客户需求、本款价值主张和候选价值驱动因素。`profile_views: true` 将它们与五维条目保存在同一份 `五维分析.json` 中。每项候选因素引用本款承诺、具体购买需求及其目标、适用客群与场景、选择标准和产品回应，保留比较指标、假设、证据范围。程序核对编号、维度和关系，沿证据回查厂家材料及本款参数。格式校验失败的重试另计。已审阅样例只供运行完成后独立对照。

## 单款购买理由和候选价值驱动因素

### 整机入口（第五组，#138、#151）

使用 `run_reasons.py whole`，沿用下方的封存清单、单款范围、第四组关联原件及各自 SHA。附加 `--engine`、`--output`、`--request`、`--view` 和 `--view-sha`。OpenClaw 任务单动作是 `generate_whole_reasons`，绑定同一份程序、单款输入摘要和视图摘要 `view`。使用新目录，禁止覆盖封存件。检查退出状态、任务单和回执，模型调用记录在标准输出的 JSON 回执中。只产出待审候选。

普通视图为 `{"omit":[],"shuffle_seed":null}`。变体实验只传撤掉的原始栏目或参数编号，以及可空的整数乱序种子。乱序会同时在模型可见文本中隐去品牌、型号及 SKU，审计身份不变。撤证时去除整款摘要、依赖该来源的卖点和比较项。另须从实际输入核实同一事实是否散见于别的栏目，是否仍被间接透露。测试计划和独立专家期望不能输入模型。

1. 原文盲查和整款初稿各自提炼购买目的，先不接触选择标准。按目的归纳并逐项复验，保留初稿、盲查和复验决定。模型相同，调用分开。
2. `reasons` 保存已核利益明细。比较方向只取已核的直接回应，并要求原文栏目有交集。缺少标准时仍可保留理由，未采用的方向、无效关联及待核项分别记录。栏目交集不能证明因果，也不能替代语义验收。
3. 按整机用途归纳并再次查原文。`whole` 中每条 H 回指一组 W 明细和可选的 R 比较项，原始理由和标准保持多对多。整机层仅可收窄关联。检查 `pending`、`summary_pending` 和 `passed`，不要根据进程退出码判断业务质量。
4. 执行 `whole_view.py --input <整机文件> --receipt <执行回执> --receipt-sha <回执摘要> --output <新文件>`。汇总端校验原件，按已复验明细保留核心用途。摘要与明细主次不同时输出 `disagreements`，未被摘要覆盖的核心明细单列 `uncovered_core`。主次为归纳线索。即便 `complete` 为真，也需独立检查重点偏移、越界、漏项与过度合并。没有引入 VOC、价格推断、写图或发布。

### 旧版逐项比较入口（保留复核历史结果）

`run_reasons.py` 沿用下文 `run_links.py` 的封存输入与清单。增加 `--links`、`--link-reference`、`--link-verdict` 及各自的 `-sha` 参数，分别为第四组通过复核的关联、反查结果和验收决定。每步用新 `--output`。入口重新核验关联，保留原方向编号。每条购买理由回指整款定位、选择标准与直接回应。细分卖点和原引文通过同一编号查第四组，再查第二组与原始事实。

1. 执行 `blind`，先按厂家原文核查定位，再独立摘出同时表达限制和收益的证据。反查不读取第五组候选。
2. 执行 `generate`，用 `--request` 接收与 `run_reasons.run` 定义完全一致的 OpenClaw 单款订单。程序按同一比较方向归纳定性利益。实际选购、愿付价格和品类角色均未知。第一人称仅表示假设。
3. 执行 `review`，传 `--candidate`、`--reference` 和各自的 `-sha`。仅当主张与反查相符，或顾客侧限制与原文中的投入、收益两端相符时保留提名。没有独立依据的利益仍可保留。缺少直接回应标为缺证。主次有分歧保留待核，文本本身不能判明时阻止自动修订。
4. 仅对有明确决定且无阻塞项的原件执行 `repair`，增加 `--decision` 与 `--decision-sha`。复验会核对修改范围、逐项验证引用并重新判断生成文本。退回已通过的上游原题时按同版本逐字核对。复验失败保留决定，禁止采纳。各份结果按方向、支持范围和候选资格比较，允许同义表达，不累计同源卖点数。
5. `reason_view.py` 沿用输入与反查参数，去掉 `--engine`，每次运行追加一组 `--pair 候选文件 文件摘要 复验文件 复验摘要`。复核同版决定，输出共同候选、各次措辞及分歧。因素名称沿用已核对的关注点，优先按原方向关联，保留具体比较指标。独立运行身份另查 OpenClaw 任务单和执行器回执，不能用文件数代替。

此步骤只产出独立候选与决定，不改批量入口和生效图。即使没有任何提名也应保留有依据的独特利益。

## 单款产品定义与消费者需求的关联

`run_links.py` 复用下文的单款 `input` 和同一证据快照。每步用新的 `--output`，另传 `--bundle` 和 `--bundle-sha`。清单中每个文件写成同目录的 `[文件名, SHA256]`。`product` 和 `approval` 是产品候选与验收决定，`view` 和 `reference` 是共同需求方向与第三组独立查漏结果，`pairs` 按原顺序列出各次的 `[需求候选文件对, 复验决定文件对]`。只处理已复核的共同方向，原始标准编号随各次记录保存。

1. `blind` 先从每项厂家原文反查它能回答的标准，封存输出。此步不读正向结果。
2. `generate` 收到与 `run_links.run` 中订单完全一致的 OpenClaw `--request` 后，从购买问题和选择标准查本款顾客利益。比较的环境限制保留在条件或标准中。产品组仅供定位。直接回应仅支持所列顾客利益，补充依据和比较前提均不证明已满足整项标准。
3. `review` 传入 `--candidate`、`--candidate-sha`、`--reference`、`--reference-sha`，后两项指第一步的反查结果。核对同一原文位置、支持范围、角色、逐次标准及双向索引。共同方向之外的补充标准另列。无回应保留未知，整款均无直接回应或存在歧义时待核。非零退出需查看决定文件。
4. 仅有明确修订且无待核时，用 `repair` 加 `--decision`、`--decision-sha`。程序重算决定，只改列明的关系及派生索引，独立复验并核验变更范围。不得将候选当作 VOC、实际表现、价格支撑或购买原因。本入口不发布、不写图。

## 单款消费者需求画像

沿用下文的单款 `input` 参数和封存事实。购买问题及其标准都属需求假设。厂家目标人群的原话可作为适用线索，任务和场景允许为空。本入口未引入真实 VOC，不能声称已获得用户验证。

1. 独立运行 `run_demand.py blind`，只凭原始厂家资料逐栏提出查漏问题。空栏和没有独立比较结果的栏目不强制造题。保留原文件摘要，验收提示不能传给生成模型。
2. `run_demand.py generate` 使用第一组证据以及已通过第二组复验的产品候选和决定，分别指定 `--product`、`--product-sha`、`--approval`、`--approval-sha`。OpenClaw 用 `--request` 指向的单次任务单触发，须精确符合 `run_demand.run` 中的 order。模型只收到顾客利益和厂家人群，程序按来源还原原文索引。此处只做需求假设，不生成产品回应关系。
3. `run_demand.py review` 使用下文的候选和独立依据 `pair` 参数。原文查漏、去除技术依赖和逐题核对各自独立。结论分为通过、定向修订、待核。检查不通过时返回非零并保留决定文件。无待核且有明确修订才用 `repair` 加 `--decision` 和 `--decision-sha`，仅原问题及对应引文可改。复验还有明确问题时至多追加一轮，保护其他问题。失败时只保存复验决定，不输出修订候选。不同轮次使用新输出路径。
4. `demand_view.py` 输入同一份 `input`、`--blind`、`--blind-sha` 和至少两组 `--pair 候选文件 文件摘要 复验文件 复验摘要`。每条共同方向回查各次的标准和共同原文，保留使用约束。未对齐项另列，不将重复提及作为偏好强度。输出仅用于单款复核。所有命令使用独立的 `--output`。

## 单款产品定义画像的候选与验收

`run_product.py` 用下节通过核验的单款原文和参数生成独立候选。它复用现有画像的定位、分组、卖点和关系名称，独立保存更细的引文索引。候选未接入批量入口，不能直接替换含消费者需求、关联和购买理由的五维文件。

- 首读正文，分辨同标题下的不同顾客结果，再结合定位、标题和配套说明归纳。卖点包括顾客利益和定位引文。技术、功能、性能分别保留原文索引，允许为空或重叠。数值、单位和条件回查对应原文。主推需要卖点提炼和定位核对两次都找到对应定位原文。
- 只将含义已确认且有记录的属性与本款商详单独对照。仅唯一归属形成边。同属性只说明两处在描述同一属性，类型只说明配置方式。各自保留原值，不证明数值相等、标准口径一致或实际效果。明确矛盾须隔离。未连边的字段保留在原证据中，缺证不能推断缺少该能力。宣传中的作用和效果均属厂家表达。
- 先独立封存验收依据，再启动生成。审核时从原文到利益检查遗漏，再从卖点和配置回查引用、范围与冲突。独立检查与生成可使用同一模型，指定的证据和判例需由验收方另行核对。不能将产物、判例或预期数量预置进生成提示。

复用下节的 Bash 数组 `scope`。所有摘要用对应文件的 SHA-256。目录文件含 `project_id`、`category_code` 和 `categories`，每个类别提供 `name` 和 `boundary` 用于提示查漏。模型配置由执行环境提供。

```bash
entry=tools/sku_profiles/run_product.py
input=("${scope[@]}" --evidence "$EVIDENCE" --evidence-sha "$EVIDENCE_SHA" --engine "$ENGINE")
python3 -B "$entry" blind "${input[@]}" --catalogue "$CATALOGUE" --catalogue-sha "$CATALOGUE_SHA" \
  --output "$OUT/blind.json"
python3 -B "$entry" generate "${input[@]}" --request "$ORDER" --output "$OUT/$RUN_ID.json"
pair=(--blind "$OUT/blind.json" --blind-sha "$BLIND_SHA" --candidate "$OUT/$RUN_ID.json" --candidate-sha "$CANDIDATE_SHA")
python3 -B "$entry" review "${input[@]}" "${pair[@]}" --output "$OUT/$RUN_ID-review.json"
```

生成任务单必须逐字段匹配 `run_product.run` 的 `order`，程序摘要由 `run_product.program_hash()` 计算。OpenClaw 只能发起约定的单款生成。执行方回读任务单、程序和候选的摘要。每次使用新文件名。审核程序对未通过的业务决定返回非零，决定保存在独立文件中。

只在 `changes` 明确且无 `pending` 时，可用同一组输入调用 `repair`，另外传入 `--decision`、`--decision-sha` 和新 `--output`。修订仅限指定项，独立复验结果写到同名 `.recheck`。复验不通过或损伤受保护项时不输出修订版。冲突提示见 `watch`，不自动裁决。用 `product_review.compare_runs(src, blind, [(候选, 决定), ...])` 核对同一份验收依据下的利益角色、参数出处和额外卖点，额外卖点需单独回读。多次稳定不能证明跨品类泛化。

## 单款原始事实与证据核验

单款入口复用画像的 `analysis.facts`，只提取指定型号的厂家原文与本款参数。按已核定的实例、事实清单和字典摘要读取封存批次，逐行核实来源及事实图的节点和边。共用的 `inventory.json` 按 SKU 取一条。只写新文件，不调用模型、不写图、不启动全量画像。参数的原值和字段含义分开核对，字段释义待核时不能据其推定单位。引文位置是对应标题或说明内的 Unicode 字符区间，左闭右开。重复出现的同一短语仍可逐处定位。

生成和复核分别运行。以下 Bash 示例中批次、身份及摘要由调用方从已核记录提供，输出目录须独立且可写。

```bash
program=tools/sku_profiles/sku_evidence.py
scope=("$RUN" --sku "$SKU" --model "$MODEL" --category "$CATEGORY" --brand "$BRAND"
       --brain "$BRAIN" --source "$SOURCE" --manifest "$MANIFEST_SHA" --dictionary "$DICTIONARY_SHA")
python3 -B "$program" generate "${scope[@]}" --output "$OUT/candidate.json"
# 复核方使用生成回执中的 SHA256
python3 -B "$program" verify "${scope[@]}" --input "$OUT/candidate.json" \
  --expected-sha256 "$CANDIDATE_SHA" --output "$OUT/check.json"
```

`verified` 仅表示本款来源对账通过。另读 `unknown` 和 `definition_pending` 了解缺失及语义边界。`needs_repair` 返回非零并逐字段列出差异。仅在原始行和事实图一致时，才可将上面的 `verify` 换成 `repair` 并指定新文件。该操作从原件重算修改决定，隔离多余信息、补回唯一值，保留原候选与差异报告。复验失败不输出修订版。再用新文件及其回执单独执行 `verify`。原始行冲突、节点错款或摘要变化须先核实来源。单款验证通过也不自动切换批次。

OpenClaw 发起单款任务时，运行方给上述 `generate` 增加 `--request "$ORDER"`，为每次任务指定新的输出名和任务单路径。程序最多等待 85 秒。OpenClaw 在自身工作区写入 JSON 任务单。字段与 `sku_evidence._await_order` 中的 `expected` 一致，运行编号为输出文件主名，程序摘要按该函数中的四个文件顺序拼接取 SHA256。运行方固定范围与输入，任务单只能触发匹配的生成，不能传入命令、输出路径、修订或发布操作。核对生成回执中的任务单和候选文件摘要，再交由独立程序验收。

## 全量运行与续跑

启动新品类或新版卖点分析前，先完成市场调研和[属性字段业务注释](../industry_graph/README.md#属性字段业务注释)。空调配置通过 `category_research_config` 读取行业图共用的字段字典。程序只向模型传本款已有参数的业务注释，原值仍单独传递。新增字典使用独立批次目录，清单记录字典版本和摘要。回读原 453 款可用 `--audit-only --output outputs/sku-profiles/AC-sku-profile-v1.0.0`。

从仓库根目录运行。将 `DATA_ROOT` 设置为实际保存本批输入和工作成果的目录。首次运行、故障恢复和复用已有批次使用同一条命令。

```sh
python3 tools/sku_profiles/batch.py --config configs/sku-profile/air-conditioner.json --data-root "$DATA_ROOT"
```

并行参数放在品类配置的 `scheduling` 对象中。空调的设置如下。

| 配置项 | 空调取值 | 作用 |
| --- | ---: | --- |
| `initial_workers` | 4 | 启动时同时处理的 SKU 上限。完成 4 款后升至最大并行数。 |
| `max_workers` | 8 | 同时处理的 SKU 上限。两项并行数都设为 1 即可串行。省略整个调度配置时默认串行。 |
| `sku_retries` | 2 | 一款用尽原有 `attempts` 次模型调用后，最多回到队尾重试两轮。 |
| `rate_limit_retries` | 6 | 单款收到服务限流后可重新排队的次数。额度用尽或身份验证失败时，保留进度并退出。 |
| `rate_limit_wait_seconds` | 60 | 限流后停止派发新款的最低等待秒数。服务给出更长等待时间时采用其要求；恢复后降低并行上限。 |

每个 SKU 独立读取本款材料和规则，单独保存结果与执行记录，调度器统一写进度。调度事件写到 `调度记录.jsonl`。同一批次目录一次只允许一个运行或核验进程。调度参数可以在续跑前修改。程序校验运行清单、结果摘要及身份信息后复用已完成项。空调配置固定本批实际使用的 `service_tier: ultrafast`。

## 单款试跑

```sh
python3 tools/sku_profiles/batch.py --config configs/sku-profile/air-conditioner.json --data-root "$DATA_ROOT" --sku AC00032358 --output outputs/sku-profile-trials/hisense
```

配置中的 inventory、research 和 output 相对于数据目录，skill 相对于仓库。输入需要同一事实快照的产品清单和市场研究 JSON。用 `--limit 1` 可检查名单首款。需要 Python 3.10+、支持文件锁的系统和已经登录的 Codex CLI。

单款试验只处理所选 SKU。模型输出中的片段编号回填为精确原文，程序保留原表行、参数和栏目。执行记录保存每次调用的实耗秒数以及输入和回复字节数。相同目录会复用已有产物，重新计时应指定新的目录。可通过 `--service-tier` 显式选择获准的模型服务档位。对照时按业务含义核对各维条目和关联，复跑结果属于待审候选。

文件夹顶层的 `运行清单.json` 固定范围、输入、skill、程序及模型，`逐款覆盖表.csv` 和 `运行汇总.json` 记录进度。更换批次、模型或规则时使用新的输出目录。早前批次中的 `卖点拆解.json` 和 `选购画像.json` 属于后续实验版本的产物。

## 全批回读核验

整批通过后，程序自动从磁盘回读每款结果，核对厂家原文、参数、角色依据、关系和完整名单，并写出三份报告。单独复核既有批次可执行以下命令，全程无需模型。

```sh
python3 tools/sku_profiles/batch.py --config configs/sku-profile/air-conditioner.json --data-root "$DATA_ROOT" --audit-only
```

- `逐款核验.csv` 记录各款的条目、关系与候选因素数、累计调用次数、耗时和结果摘要。
- `业务复核清单.csv` 标明主推组或购买因素需要业务复核的型号与原因。
- `全量核验汇总.json` 保存覆盖、耗时、规则版本、事实快照和复核明细。结果保留候选状态。

程序支持回读和续跑 v1.0.0 的原始运行清单。只接受已核对的旧程序摘要与新执行引擎摘要的对应关系，快照、输入、模型档位、规则和分析格式仍须匹配。其他品类使用各自的配置、输入和输出目录，核验范围取自该批次的实际名单。

## 版本维护

正式规则维护在 `skills/catforge-sku-profile/`。Codex 通过 `.agents/skills/catforge-sku-profile` 的相对链接读取同一目录。批处理从品类配置读取 skill 路径、`skill_version` 和 `skill_sha256`，启动时核对目录里的 `VERSION` 和 `SKILL.md`。运行清单、每款分析和执行记录都保存版本号与规则摘要。此前实验方案可通过 Git 历史和既有产物查阅。

v1.0.0 一次分析同一款产品的材料。购买决策因素保存在 `购买决策因素画像.购买问题`，每项含因素名称、本款角色、顾客的购买问题及维度关联。核心选购、重点比较、辅助考虑三种角色按本款证据判定。

后续修改在同一目录维护。兼容修正递增补丁号，兼容新增递增次版本，改变既有业务含义或破坏输出兼容性递增主版本。在同一提交中更新规则、相关程序、测试、`VERSION` 和品类配置的版本及摘要；用 `shasum -a 256 skills/catforge-sku-profile/SKILL.md` 计算摘要。核对代表 SKU 后，给该提交打上独立标签 `catforge-sku-profile/vX.Y.Z`。每个标签固定当次规则、配置和程序，发布后的标签保留原指向。

复核旧结果时，从执行记录取版本，在独立工作目录检出对应标签，使用运行清单记录的输入与模型，另设输出目录。模型再次生成时，业务对照以原批次留存的结果为准。
