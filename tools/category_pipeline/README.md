# CatForge 品类图谱分段执行

## 周成交增量与全量对照（#145、#350）

见[隔离重放说明](weekly-replay.md)。先核对在用清单、授权、资料底稿与刷新结果，再以同一组封存画像对照单周追加和全期聚合。产物仅供验收。

## 仅有成交记录的机型

同批冻结的登记表可按原行输出至指标目录的 `attributes.jsonl`，按 `model_code`、完整型号、
登记品牌或同款子品牌与成交名单核对。将相对路径及文件摘要列入同版已核验指标清单的 `files`。
市场读取器仅为缺画像机型提取已声明的分档字段。缺证、同码异款或重复行冲突时保留未知。
缺厂家原文的机型可以计入市场量额，不能据此生成购买理由、战场成员或语义竞品边。
已有画像的机型继续使用对应事实版本。例外规则需要核对占位符时，只读该款已封存的原始缺失记录。

## 品类统一候选版本与整图检查（#143，第一、二步）

在隔离目录中运行，复用已签收的第八组全量材料。任何时候都不从各目录里搜索最新文件。每个批次使用单独的目录。

```sh
python3 -B tools/category_pipeline/snapshot_order.py "$DIR/plan.json" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

- 计划指定 `action=verify_category_snapshot`、唯一 `run_id`、代码 `commit`、`snapshot_order.program_hash()` 对应的 `program_sha256`、`skus` 和 `accepted={path,sha256}`。后者指向新兴价值全量独立验收单。保留上游计划、封存内容及 OpenClaw 登记和核收文件。运行需要原工作区可读。
- 小样先选跨品牌的部分产品。只缩小检查对象，保留完整市场分母、对手和反向关系。独立核验后签收 `manifest`、`sha256`、`decision=pass`、`reviewer` 和 `checks`，分别确认 `lineage`、`coverage`、`directions`、`drilldown`、`counterexamples`、`replay`。全量计划须增加 `pilot={path,sha256}` 指向此单。程序核对同版同源、重验小样并逐项比较。
- 在独立进程里调用 `snapshot_order.readback(Path, sha256, workspace)` 读取 `snapshots/<run_id>/manifest.json`。按内容摘要复核来源和跨图关系。旧链只取价值与市场，后续战场、主竞品、比较依据与角色使用已登记的新阶段。缺文件、来源变化或越界时拒绝读回。只读索引依赖原封存文件，内含工厂路径，不可作为对外图包。
- `edition` 标识共同业务来源，`manifest` 的摘要标识这次执行。查看 `coverage` 时区分成交名单、语义范围和待核项。`products` 按 SKU 列出原有状态、限制、市场、战场、竞品进出方向及理由证据。主榜只比较核心理由，其他理由可由因素代码回到同版 `driver_basis.card` 或 `compare_driver`。观察候选取独立复核后的决定。没有关联的理由保留原文引用。日价和 VOC 未绑定时保持空值，不沿用周成交日期。

2026-12-21 奥维 A 隔离验证 `f37d9bb0`，版本 `e81168637622`。8 款小样独立单 `05b966d0a176`，361 款全量独立单 `a1119c6f63cc`。同版小样与全量一致，逆序重建一致，16 个异常输入均被拒绝。OpenClaw 每批登记和核收各一次，新增建图推理为零。结果限已封存冰箱候选，变化识别、生产增量、正式包与专家接口仍需分开验收。

## 新兴价值候选与持续追踪（#229，PR-03、MR-04、BA-03）

```sh
python3 -B tools/category_pipeline/role_emerging_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

计划使用 `action=observe_value_supply`，唯一 `run_id`，程序 `commit`、`role_emerging_order.program_hash()` 对应的 `program_sha256`，以及观察对象 `skus`。`basis.path` 和 `basis.sha256` 指向已验收的全量比较依据独立单。复验来源、回执、周成交、型号和图范围。小样只生成观察对象所在规格组，保留同规格完整分母。全量另以 `pilot.path` 和 `pilot.sha256` 绑定同版小样独立单，逐组比对小样。OpenClaw 登记和核收，执行器不调用分析模型。

- `policy.week_field` 取本品类配置的登记周字段，`windows` 为多个相邻窗口的周数，`unverified` 为待核登记周的周一 ISO 日期列表。登记冲突、早于登记已有成交、缺周或观察期不足时保留未知。按登记周分早晚两批，以首见成交复核。配置、仅卖点、活跃战场及标准路径可提供背景，只有主推、核心理由的因素和单品标准参与候选初筛。
- 从 `emerging/<run_id>/manifest.json` 按摘要读取图。`role_emerging.inspect_candidate(graph, basis, group_key, key)` 的 `decision` 为独立复核后的结果。`observation.status` 仅为初筛。可读早期配套机型的厂家定位及证据，不能推断厂家当时也用这份文案。分别检查最大贡献品牌、单款错分、首次成交和关联机型的销量占比。缺少持续量份额增长仅提示，不能由销量证明购买动机。
- `role_emerging.market_view(group, band, *keys)` 对照不同窗口中本款价格带的进入、迁移和退出。多个键取交集。统计按有效画像去重，价格带用各窗口成交均价确定。`source.market_only` 是只有成交口径的型号，未混入语义分母。`group.surges` 仅列机型和品牌同时增加的战场标准路径，排除价位迁移前不得解读为新品增长。
- 后续可由 `previous.path` 和 `previous.sha256` 指向同版已验收的上期全量独立单。保留原图，按摘要回溯。相同材料不能增加跨期次数，语义或口径不兼容时暂停。只有独立资料、后续观察期、可核新机进入、跨品牌且数量和占比连续两次扩大才记为供给扩散。资料变化、未证实进入和退出另列。消费者选择变化仍须另外查证。

2026-12-21 奥维 A 隔离核验 `fcd3c498`。小样 `em229-hfp-p2` 26 个观察对象、216 份同规格画像，独立单 `702bb327b1d4`。全量 `em229-hfp-f2` 361 款、13 个规格组，清单 `a1d3cd66c55a`、图 `1e895c261dd6`、独立单 `72d4ea635d66`。初筛 76 条，复核保留 26 条、降为观察 50 条。不同层次可能描述相同利益，不按记录数推算新价值种数。小样与全量一致，逆序一致，同源重放未升级。当前只有一份产品语义快照，独立跨期扩散只用合成样本验证。未发布。

## 共同选择标准补查（#360，CR-06）

在隔离目录用已封存的完整快照补查首位方向。没有正式发布或切换动作。显式传模型名将调用项目的模型服务。原文、模型缓存、复核结果和图只留在内部。离线复验加 `--replay`，缺少对应请求或答复摘要不一致即停止。

```sh
python3 -B tools/category_pipeline/choice_recompute.py --source "$SNAPSHOT" "$SHA" --model "$MODEL" --out "$NEW_DIR"
python3 -B tools/category_pipeline/choice_recompute.py --source "$SNAPSHOT" "$SHA" --model "$MODEL" --replay "$NEW_DIR" --out "$NEW_REPLAY"
```

每个品类生成独立子目录。核对 `receipt.json` 的来源、方法、模型用量及 `files` 中的图和复核摘要。先按原始单款证据重建路径，再核对完整旧图与新增项以外内容逐项相同。调用 `driver_basis.compare_pair` 读取 `choices`。同方向同标准且两侧证据相同的多个战场共享一次判断。`topics` 只表示发现路径，不参加竞争计数。

两侧的 `left`、`right` 仍各自归属原产品。D 表示直接比较候选，P 限共同部分，S 目标不同，U 待核。只有 D 和 P 可出现 `common`，其中 `refs` 为核查材料，`quote` 仅高亮各自原词。单侧描述不可归到另一侧。没有高亮时看原文。所有记录只作复核线索，不改原层级、主次、竞品顺序及市场角色。复核状态或实际效果未知时不得宣称对方不具备。

如需在同版比较依据计划中复用已审阅的补查结果，可提供 `choice_receipt.path` 和 `choice_receipt.sha256`。小样和全量使用同一张收据。比较依据调度器核对历史输入、品类和方法摘要，独立重建引文与裁决，不发起模型请求。没有收据时沿用原计划。

## 单款价值驱动因素的比较依据（#229，PR-03、PR-06、CR-06）

```sh
python3 -B tools/category_pipeline/driver_basis_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

在隔离目录准备 `action=index_driver_basis`、唯一 `run_id`、`commit`、`driver_basis_order.program_hash()` 对应的 `program_sha256` 和 `skus`。计划的 `plan`、`plan_sha256`、`manifest_sha256` 和 `review_sha256` 对应已验收的全量差异化批次。按同一来源追溯战场归属图、原料清单和五组单品结果。先指定跨品牌小样，仅额外读取其主榜对手的画像。全量通过 `pilot.path` 和 `pilot.sha256` 绑定小样独立验收单，复验小样全部画像与比较记录。OpenClaw 登记与核收，执行器整理材料，不调用分析模型。

读取 `basis/<run_id>/manifest.json`，按其中的 `files.graph` 校验 `graph.json`。在工厂内部使用 `driver_basis` 的四个入口。

- `card(graph, sku, code)` 从本款的选择标准追溯购买问题、场景、产品回应、技术功能性能、参数、原句和完整出处。按因素稀疏存储，目录中本款没有关联的项返回 `unknown`。仅卖点提及的 `lead_only` 保留同一句指向的其他因素和原卖点，不补造标准。战场参数只作背景。未归类标准、理由和待核关系在 `profiles[sku]` 保留。
- `compare_driver(graph, sku, peer, code)` 各自查询同一因素。两侧代码不同但共享利益时，额外列出原句线索，保留各自的原始归属。主榜关系的 `union` 含任一方有材料的因素，`right_only_topics` 提示对手主推而本款没有有效关联的战场。
- `compare_pair(graph, sku, peer)` 先读主榜方向摘要。按本品购买理由定位双方引文、线索和相关配置登记。另列仅一侧有主推材料的战场，即使反向未入榜也能读到对方购买理由。多项标准按组保留。标称值同时保留单位和条件待核状态。摘要中的 `recheck_only` 仅在当前无正文时回看过往有效对照的原始条件。
- `compare_reason(graph, sku, peer, reason)` 按理由展开。旧 `material.tier` 记录来源路径，当前读取层级看 `reading.basis`。对方的 `right.evidence`、`right.leads` 和 `right.review_only` 分别用于查阅正文、寻找查证方向、复核旧引文。卖点、配置和战场线索均不自动成为双方证据。撤回和待核旧引文不得通过旧对照重新进入摘要。原段落只提供对象与条件。不同方法、承诺与标称值均不能单独证明实测效果、独有或溢价。

2026-12-21 奥维 A 隔离候选 `b588fc64` 使用同一封存上游 `df229-f3`。修订后小样 `read229-cmi-p2` 独立单 `c5b9c08633d0`，覆盖 60 款本品、含竞品 192 份画像、282 个方向。通过后全量 `read229-cmi-f1` 清单 `4580fe5aa07d`、图 `2cd2d6760e0d`、独立单 `90dd44db77f9`。小样与全量逐项一致，逆序重建一致。361 款、1,422 个方向、4,557 项中，3,219 项可查对方正文、809 项仅线索、529 项未知。按旧版实际读取的对方引文重算，原来缺引文的 1,143 项有 698 项增加线索，445 项仍未知。另有 195 项旧有引文降为线索或未知。依据分层未增加分析模型调用，OpenClaw 仍负责登记与核收。仅验收比较依据，未切换正式图或专家入口。

2026-12-21 奥维 A 隔离候选以 `0c0b6d2f` 读取 `df229-f3`。小样 `drv229-6qx-p1` 独立单 `b9a7f1c4a440`。全量 `drv229-6qx-f1` 清单 `bdc012910ab0`、图 `56ec5d33f225`、独立单 `992d8ba188c4`。361 款共 3,959 组标准依据，5,531 组仅有卖点。4,557 项主榜理由中 3,055 项有双侧旧引文或同战场比较材料，另有 281 项仅从双方单品标准找回候选。验收范围限来源、分层与查阅能力，尚未验证智能体经营回答、跨品类表现或正式发布。

## 具体主竞品的差异化价值候选（#229，PR-03 与 MR-04）

```sh
python3 -B tools/category_pipeline/role_diff_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

计划包含 `action=compare_value_differences`、唯一 `run_id`、源码 `commit` 和 `role_diff_order.program_hash()` 对应的 `program_sha256`。用 `plan`、`plan_sha256`、`manifest_sha256` 和 `review_sha256` 锁定已独立核收的全量基础及核心候选及其同目录 `independent.json`。执行器追溯竞争事实、主榜和原始引用，校验 OpenClaw 登记与核收。按 `skus` 指定跨品牌小样，覆盖全部上游机型时自动进入全量模式。

- `batches` 控制首轮最多抽取几批，小样最多三批。每批按机型轮转，至多 84 对。复核按最多 120 对分批。两阶段和失败重试共用 `max_calls`，小样与其后全量合计上限 20。开发试跑另按全部任务回执统计。可选 `prior` 以请求摘要索引封存答复的 `path`、`sha256`，复用需模型、任务、完整输入和答复摘要吻合。纯缓存重放把 `max_calls` 设为零。复核弃判或预算不足时保留可追溯事实。用调用回执检查实际覆盖范围。
- 结果在 `differences/<run_id>/`。独立验收单包含 `decision=pass`、`reviewer`、`manifest`、`sha256` 及 `checks` 中的 `scope`、`opponents`、`evidence`、`rates`、`counterexamples`、`replay`。全量另传 `pilot={path, sha256}`。检查同版、同源、独立验收、主榜顺序与四周范围，复用小样复核，逐项核对小样产物。全量的 `proposals.json` 只含新增提取，`reviews.json` 合并小样和本次提名。查全流程需连同小样回执和调用缓存。
- `products[sku].fields` 列出本款或主要对手主推的战场。`emphasis` 是本款主推而同段主竞品未主推的对照，`co_lead` 列出同段主推的对手，需结合本款 `level` 判读。重排留存、同品牌同段及未关联分列。空榜不补位，不能推断无竞品。`peers[sku].registration` 只比较同一相关字段的有效登记，排除分组字段、冲突与未知。未见宣传不能否定能力。
- 每条核心理由独立保留 `evidence_pair`，范围仅限上游保留或收窄的利益。`context_leads` 是同组旁证，`shared_standard` 仅说明有共同标准。提取和独立复核均通过，且对手原句已获同一理由的上游复验时，才保留 `route_candidate`。其余提名的 `review.status=unconfirmed` 不参加做法判定。`reported_rate` 仅限单位、时间窗及邻近量名可匹配的标称值，试验条件未核实。结果不用于宣称独有、实测领先、购买动机或溢价。新兴价值另行研究。

2026-12-20 奥维 A 隔离候选使用 `d5c33ea4` 和 `cb229-f1`。小样 `df229-p7` 独立验收单 `c541a4385e49`，全量 `df229-f3` 清单 `9a0bc473b8bf`、图 `0cf4b78abb65`、独立单 `a8bf2b73171a`。两次均复用已封存模型答复，核收范围为供给侧比较证据与待核线索。自动识别仍有遗漏，未跨品类验证、未发布。

## 基础价值与核心价值候选（#229，PR-03 与 MR-04）

```sh
python3 -B tools/category_pipeline/role_core_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

计划使用 `action=market_core_base`、唯一 `run_id`、源码 `commit`、`role_core_order.program_hash()` 对应的 `program_sha256`、已独立核收的全量竞争事实计划 `plan`、`plan_sha256`、`manifest_sha256`、同目录 `independent.json` 的 `review_sha256` 和 `skus`。OpenClaw 登记及核收，执行器只读上游并在 `roles/<run_id>/` 封存候选。保留旧入口用于复现。

- 小样指定跨品牌机型，按完整市场计算。每个战场从排序依据中单独移除一次，保留原始主推状态，独立复核全榜并封存 `masks.json`。独立签收单记录 `decision=pass`、`reviewer`、`manifest` 和 `sha256`，以及 `checks` 中各自通过的 `supply`、`masks`、`scopes`、`counterexamples`、`unknown` 和 `replay`。全量增加 `pilot={path, sha256}`，限同输入、程序和提交复用已验收的重排，核对小样逐项无漂移。
- `products` 按机型连接原始主榜、战场和理由。沿 `source.facts` 指向的封存图回查同一机型的 `index` 和对手证据。按市场、战场、可选的因素代码读取 `markets`。上层战场保留独立依据，不用子项合计。分组字段不可用来论证基础角色。
- `config[].supply` 只描述同字段同值的登记。`claim` 只描述图中参战或标准直连的宣传覆盖。口径互不传递，不能据此推断实测或购买动机。区间依次存下界分子、上界分子、分母。无资料或有冲突时计未知，其他有效登记只说明取值不同。暂按至少两个品牌支持且机型和销量覆盖下界均达到 90% 标记基础候选。未知会改变结论时保留待核。
- `focus` 分市场和战场内两种分母。主推款过半、过半有画像品牌内部主推过半、重排仍保留共同主推原对且剔除任一品牌仍有对手，标记相应核心候选。重排新增对单列。原对限段内跨品牌、至少一方列为主竞品，按无向对去重。特定对手、单品牌集中、依赖排序的证据分别保留。固定分母逐款撤主推，受影响的机型列在 `sensitive_to`，不据此取消候选。

这些是单期供给与竞争证据。不同战场可能共享原始材料。未入选、无当期市场和未识别因素都不能解释为价值不存在。不会改写上游或发布。

2026-12-20 奥维 A 隔离验收使用 `945a9423` 及 `mf229-f1`。首轮登记重复写入，执行器拒绝。`cb229-p2` 小样验收单 `20691b000cb6`，全量 `cb229-f1` 清单 `d81320915648`、图 `3a05e8c42ccb`、独立单 `10bbb0961228`。两次重排缓存摘要均为 `56bfa0a40759`。本轮仅验证同批次复算，跨期和跨品类仍待验证。

## 市场角色的竞争事实与证据（#229，PR-03 与 MR-04）

此步只封存 `role-facts-v1` 候选，供后续判断使用。旧 `market_roles.py` 用于复现原始批次，不能把旧角色标签接到新战场。

```sh
python3 -B tools/category_pipeline/role_facts_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

计划含 `action=project_role_facts`、唯一 `run_id`、源码 `commit`、`role_facts_order.program_hash()` 生成的 `program_sha256`、已核收全量整机比较 v2 的 `plan`、`plan_sha256`、`manifest_sha256` 和 `skus`。执行器复验上游来源、原始判读和当前复核状态，OpenClaw 登记范围和核收候选，建图过程无新增模型请求。输出位于计划旁的 `facts/<run_id>/`。

先选跨品牌小样。小样只对指定机型输出逐对比较，市场按完整成员计算。独立验收单包括 `decision=pass`、`reviewer`、小样 `manifest` 与 `sha256`，以及分别通过 `denominators`、`competition`、`counterexamples`、`unknown`、`replay` 的 `checks`。全量计划增加 `pilot={path, sha256}` 指向该单。应复用同一程序、输入和提交。执行器重验小样、核对全量中全部小样市场和证据，任何变化均停止封存。

- `markets` 区分市场成交、画像覆盖、未匹配及仅待核。按市场内 SKU 去重，各战场销量不可累加。配置分布只收登记原值，空缺不能当成无。无本期市场的机型保留在 `unplaced` 和证据索引中。
- `fields` 保留主推、可选在内的有效范围。只有同战场标准直连指向核心理由且该战场主推，才计因素主推。竞争对限同段跨品牌，至少一方将另一方列为主要竞品。无向计数，保留双方各自的复核状态。敏感性测试固定榜单，逐品牌剔除，另去销量最高的主推款，销量相同按机型代码先后。缺量时去头款结果待核。
- `products` 的比较池保留同品牌与跨段反例。按对手代码查 `index`。只有保留与收窄可展示局部引文。共同或对手单侧战场可沿 `context` 查购买理由及同一原始资料条目中的标准线索。后者和检索命中均不自动支持结论。图内来源与上游摘要可复核，不能据此推断消费者偏好或成交原因。

隔离验收记录（2026-12-20）以 `7f656f0d` 复用 `bp229-f1`。首轮小样缺少同源标准回查路径，修正后 `mf229-p2` 验收单 `73b45483c568`。全量 `mf229-f1` 清单 `ece77f76d4e4`，图 `f9de83d1733f`，独立单 `f6c14d5b8379`。本步未修改上游资料或发布。

## 整机购买理由与反例回查（#229）

用隔离候选环境执行。上游是已经核收的全量 `role_evidence_order.py` v2 计划和清单。只写新运行目录，不改原图和竞品榜。沿用现有执行器及模型环境。

```sh
python3 -B tools/category_pipeline/reason_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

计划指定 `action=compare_whole_reasons`、唯一 `run_id`、`commit`、`program_sha256`（由 `reason_order.program_hash()` 取得）、上游 `plan` 路径、`plan_sha256`、`manifest_sha256`、锚点 `skus`、首读批数 `batches` 及总调用上限 `max_calls`。小样只选跨品牌锚点，对照及语料频次仍来自整个封存池。批次输出在计划同目录的 `comparisons/<run_id>/`。执行前校验原图、单款版本、成交快照和回执。

- 先小样，后全量。全量另传 `pilot` 的 `path` 和 `sha256`。该文件包含小样清单 `manifest` 绝对路径、`sha256`、`reviewer`、`decision=pass` 以及 `checks` 中核实的 `anchors`、`counterexamples`、`ranks`、`limits`、`replay`。全量核对同版小样，重算检索、沿用判读，逐款比对。
- `reason_comparison.py` 对核心与重要理由逐一查询主榜、同段以及同规格和适用容量段的替代款。跨段要求至少两个不同业务周在同渠道同价带。辅助理由仍提供回查索引。基于整条理由和引文取两组卖点，排除客群资料。
- `reason_challenge.py` 另外扫描不同出处和共同表述。按原文去重后分批判读。复核只看购买理由、原文和对照摘录，使用相同模型的独立请求，不接收初判。初读每批最多88条，复读每批最多180条。缺失、超预算或不一致的判断保留原始线索。小样与全量合计最多20次新增分析调用。其他试验和登记回执另计，跨试验总预算由调度方控制。按请求摘要传入 `prior`（路径及文件摘要）可在 `max_calls=0` 下复用，复验必须再比较输出摘要。
- `reason_check.py` 独立核对范围、排名、交叉周、原路径、双方逐字引用和处理决定。读取 `graph.json` 的 `products[s].reasons[h].trials[t]`，用上游两端同款的 `passages` 解析引用。`slots`、`challenge`、`echoes` 均为查证线索。`prior` 是该理由的原共同路径。`review` 缺失表示没有有效判读。`check` 只是待核条件。
- 保留只限引文支持的可比利益。收窄仅供查证局部内容。撤回只放弃该次匹配。待核、未判和未匹配都不能推断对手没有能力。两侧同词同值不能推出同一效果，禁止合并不同对手的能力或直接用于市场角色和价格归因。判读明细在 `votes.json`，不以自由文本替代原证据。

### 主竞品检查优先级与增量复核

入口不变。首次执行省略 `baseline`。从 v1 补查时，小样及全量计划的 `baseline` 均填写原先已核收的全量整机比较清单 `path` 和 `sha256`。保留原计划、小样独立单、任务与核收回执、模型请求和判读文件。程序按 v1 请求恢复每一组已送判记录，包括原来未能形成有效判读的记录。原上游、清单或证据不一致时停止。此迁移入口只读取 v1，不能将 v2 再传作 v1 基线。

1. `reason_priority.py` 先给没有主竞品直连的活跃核心理由分配一次主竞品核查，优先共同战场和有证据线索的对照，按机型及品牌轮换。未获参考时最多换一款有不同材料的主竞品。多条理由指向同一对手的原文交集、部分缺口、重要理由及其他榜外线索轮流补查。既有主竞品名单和顺序保持不变。
2. 每轮先读至多两批，反向核验相同材料只算一次，剩余位置复查旧主竞品引用。建议按 `batches + ceil(batches/2)` 预留常规调用次数。重试也占用 `max_calls`。预算不足时不把空白解释为产品不具备该项能力。
3. 读取 `reason-comparison-v2` 的 `products[s].reasons[h].trials[t].business` 取得当前候选状态。`review`、`votes.json` 是原判读凭据。旧证据的复查只能收紧结论。两条独立核心理由共用同一句局部引文时，`shared_excerpt` 提示重新确认适用范围。`counterexamples` 提供同一个对手的多理由检索线索，仍要逐一检查对象与用途。`dispatch` 记录已继承检查、各轮送判和复核。按理由去重的 `gaps`、`eligible`、`sent_gap`、`supported_gap` 分别表示原缺口、有材料、至少查过一个主竞品、有局部参考。按组计的 `status_*` 使用复核后的状态。
4. 独立验收核对原始单款引文、排名、证据范围、已送判及其去向、换对照次数与多理由线索。冻结回放按请求摘要复用模型响应，另核对图、判读、统计及小样逐款一致。不得将保留或收窄解释为整条理由等同、市场独有或购买因果。

奥维 A 隔离候选上游 `vb229-f2`，基线 `be013c39 / rc229-f1`。程序 `f47b2db1` 的 11 款小样 `bp229-p2` 独立验收后执行 `bp229-f1`。361 款和 1,422 条主竞品关系不变。214 条原缺口中有材料的 212 条均已送判，程序局部参考从 9 条增至 176 条。独立审阅建议其中 16 条暂缓使用，另 160 条可做限定范围的比较。全量阶段新增 5 次分析调用，冻结回放一致。仅通过候选补查验收，未批准上线。

## 复合利益与分项证据复验（#229）

沿用下文的 `role_evidence_order.py`。在原计划中增加 `reference`，含上版已核收的全量 v1 证据清单绝对路径 `manifest` 和 `sha256`。仅回放该清单固定的画像、选择标准、目录意见、规格疑点、战场和有向主榜。跨批次、不同来源或未通过独立复验的输入会中止。新一轮全量仍须先提交同版小样的独立验收单。保留 v1 原路径并在 v2 增加 `benefits`。

- `value_facets.py` 以原归纳方案签名找回局部顾客利益、候选名及归并目标，存于 `benefits.products[sku].local`。从购买问题和比较内容生成通用分项目录，限定对象和引用词须在同一句。小样固定 `benefits.json`，全量复用。空目录项在 `pending` 单列。
- `benefits.products[sku].fields[topic].paths` 记录引用位置、来源记录号、原文匹配词 `anchor`、理由和标准。共同引用为 `shared`，单侧引用为 `local`。只解释原句中的匹配词，目录标题不代表厂家承诺。原文由 `products[sku].passages[ref]` 读取。单侧引用不能提升为 v1 的直接依据。
- `leads` 是另处原文或仍需核对的候选。`notes` 仅定位购买问题中的共同措辞。两者都不参加双端比较，未命中不表示缺少能力。整机按 SKU 和理由去重。同一战场双方独立取证且比较项与匹配词相同才进入 `benefits.pairs`。跨措辞的对应会保守遗漏。
- `value_facets_check.py` 从原始引文独立重建路径、核对待核项、反向目录和两端关系。验收同时检查原无路径、原补充或待核及有直接依据的组合。原 `empty_after` 保持 v1 口径，`remaining` 表示叠加分项后仍无依据的组合。不得用二者之差替代业务正确率。
- `max_calls` 控制本轮小样与全量可用的新增分析预算，计入失败重试。完全复用取 0，按既有 `prior` 结构提供原请求指纹对应的文件路径和摘要。新目录的质量仍需单独核查。登记和核收另计。

本次奥维 A 结果仅为候选。程序 `4f45742b`，上版 `de229-f2`，小样 `vb229-p6`，全量 `vb229-f2`。58 款小样和 82 条重叠有向关系未漂移。全量原 407 个无路径组合中，161 个得到分项原句，182 个待核，64 个未匹配。未评定市场角色或切换线上入口。

## 复核价值因素的产品与竞品证据（#229 第一步）

在隔离目录运行。输入为已由 OpenClaw 核收的 #142 有向主榜全量计划和清单。执行器沿计划回读同批 #141 战场、品类因素、原始画像、量价和证据，复验上游版本。输出仅供候选审阅，保留上游数据和线上入口。

```sh
python3 -B tools/category_pipeline/role_evidence_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

计划填写 `action=ground_driver_evidence`、唯一 `run_id`、`program_sha256`（取 `role_evidence_order.program_hash()`）、`peer_plan` 绝对路径、`peer_plan_sha256`、`peer_manifest_sha256`、`skus`，同时记录代码提交。小样使用跨品牌真子集，含待比较双方和反例。OpenClaw 登记和核收，批次文件保存在计划同目录的 `grounding/<run_id>/`。

独立验收单记录 `manifest` 绝对路径、`sha256`、`reviewer`、`decision=pass`，以及 `checks` 中逐项核实为真的 `anchors`、`counterexamples`、`unknown`、`conflicts`、`reverse`、`replay`。全量计划另传 `pilot` 对象，包含验收单的 `path` 和 `sha256`。全量复验小样并冻结目录、已审数值对象、单品与重叠有向边。小样使用三份匿名目录意见。小样及全量分别最多一批规格疑点，每批前 200 条，未判明对象保持未知。含失败重试的调用上限为小样 6 次、全量 2 次，OpenClaw 登记核收另计。

读取 `graph.json` 时，`products[sku].fields[topic].paths` 按因素分列。仅 `basis=standard` 有目录多数意见及本品选择标准与整机理由共同引用的原文。`supplement` 是经同一理由回查到的卖点线索，`disputed` 是有本地依据但目录意见不足的项。`held` 保留未采用的旧关联。按 SKU 与理由编号去重，引用编号只在本 SKU 内有效。核查 `questions` 与 `reasons` 的共同引用，回到 `passages` 读取原文，避免将复合理由的各部分互相证明。

从 `pairs[sku][peer].axes` 读取两端直接路径 `both`、待回查 `readback`、同目的其他因素 `alternatives` 和同项证据不足 `unknown`。`measures[sku + "/" + slot]` 区分整机待核、其他对象和未知。规格标记不改参数。证据关联不推断实际能力、独有性、优劣、销量归因或市场角色。

## 按购买目的检查有向竞品候选（#142）

在独立候选目录中运行。旧链继续读取 `category-fields-v1`。新入口只消费已经全量核收的 #141 购买目的图、同源单款、参数证据、分段和周渠道成交。原竞品排名、批准关系和线上入口保持不变。

```sh
python3 -B tools/category_pipeline/peer_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$OPENCLAW_WORKSPACE"
```

计划指定 `action=compare_purpose_peers`、唯一 `run_id`、`program_sha256`（取 `peer_order.program_hash()`）、`field_plan` 绝对路径、`field_plan_sha256`、`field_manifest_sha256`、`skus` 和 `facets`。建议另记 Git 提交。规格维度可由品类 inventory.breakdowns 登记的字段加 `P.` 前缀取得，无此类维度时使用空列表。仅采用同段内有不同已知值的字段，并从主打目的关联的配置补充比较条件。配置一致不等于效果相同。

1. 用跨品牌子集作为小样。完整上游细分市场提供普遍性和区分能力的分母，仅在选定 SKU 间生成和检查候选。OpenClaw 登记、核收，执行器不调用分析模型。检查 `peers/<run_id>/graph.json` 和 `manifest.json`。验收前不启动全量。
2. 独立核验本品归属、独立理由、必须放宽的条件、同周渠道成交、反例和乱序回放。验收单写 `manifest` 绝对路径、`sha256`、`reviewer`、`decision=pass`，在 `checks` 逐项记录 `identity`、`recurrence`、`substitution`、`price`、`negative`、`replay` 布尔结果。全量用新的批次目录和全名单，`pilot` 填验收单的 `path`、`sha256`。程序、上游、参数维度以及小样核收和复验都要一致。扩充候选后原优先级可变化，查 `displaced_by` 回溯。
3. 在 `category-purpose-peers-v2` 内由 `peers`、`reverse` 分别查正向关系和受影响的参照产品。按两侧 SKU 和 `shared` 目的回查 `nodes.lead` 中本款的理由与原文引用。关系 `direct`、`functional`、`price`、`internal` 可以并存。结合 `relax`、`unknown` 及双方 `parameters` 比较，`recheck` 和 `alternatives` 仅指单方主打。以 `pending`、`unplaced` 解释暂缓及缺少市场分段。
4. 外部重点只取同段、至少两周成交价接近并且关键配置与主打目的相符的 `key` 或独立目的反复竞争的 `repeated`。排除嵌套、普遍项和重复原文。对相同让步条件比较接近周数及销量，保留并列和不可互相取代的选择。跨段只做条件比较或观察。优先级与 `price_signal` 分开读取。只有在共同依据成立、条件无已知让步或缺口、对方窗口均价不低且至少两周可比时，末周全部可比渠道的价格反转才触发 `alert`。缺失渠道不能当成未反转。成交均价不证明官方调价、因果或真实转购。

### 逐款主要竞品与反查（#142，CR-05）

新建排序批次在上述计划中显式填写 `tracking` 对象，包含 `form`（细分形态的 P. 参数代码，无适用形态填 null）、`price_gap`（同周同渠道和均价的高低比减一上限）、`scale_gap`（规模的高低比减一上限，不比较规模填 null）。限差为 (0, 1] 的小数。规模来自市场程序的 `capacity_field`。规格字段取 `market.spec_fields`。不使用型号、品牌名单、期望顺位或预设战场词典。省略整个对象会选择原 v2 路径。两种路径的试验单不能互用。

1. 在小样中包含参照款、各滚动窗口可能进入的对手和稀疏、边界、备选证据等反例。小样的分母仍来自封存的全量上游。签收单除上述六项外，必须核对 `ranking`、`sparse`、`reverse`。改变程序、策略或来源都须重新验收小样。
2. `category-purpose-peers-v3` 用同一规格内有成交、有市场归属的外部产品建立名单。缺少规模时不补零，所需形态未知的按未核实条件记录。同一周多渠道只算一个接近周。至少两周同渠道可比，一方主打、另一方有主打或可追溯的备选证据。独立依据同时去除任一方重复的整机理由和引文。
3. 最近最多八周选长期对手，至少一条同周同渠道近期可比记录才能保留。最近四周允许形态预算、销量、购买理由三种角度补入新对手，不足三个时再考虑持续性。四个角度的 24 种出场顺序分别去重选择。五个滚动四周窗口统计各排列入围者在当期四席中的出现次数。历史少于八周时按实有窗口计数，少于四周拒绝生成。按累计出现、入围、首位、近期销量降序，最后按机型代码稳定展示。取 24 个名单长度的上中位数，最多五款。
4. 查询 `tracking.main[sku]` 的 rank、hits、history、ballots、first 和 roles。current、persistent 各指四周、八周是否满足条件。joint 为共同主打，covered 为我方主打对手备选，other 为相反方向。independent 依次为我方主打覆盖、共同主打、双方合计的独立依据数。按目的查 nodes 的 lead 与 option_evidence。相对顺位不推断消费者转购。
5. 通过 `tracking.tracked_by` 回查哪些名单包含本款。每条入榜记录必须同时出现在 peers 和 reverse，且不在 pending。recalled 保留旧筛选暂缓原因，不赋予强信号或新增价格预警。price_signal 保持独立。v3 的 with_primary 统计有名单的参照款，with_strong_signal 单列旧重点信号。少于三款时，tracking.leads 只显示相同形态下放宽一项的待核线索，不计为入榜。
6. 排序与验收使用确定性程序，复用已封存的 SKU 与战场，不额外调用分析模型。OpenClaw 的登记、核收单独核算。复验入口仍为 peer_verify.verify，核验从原始成交格、画像与引文重建顺位及反查，不使用旧榜提供候选。

## 按购买目的生成战场候选（#141）

使用已核收的全量价值证据回查批次（#242）及其同源市场与单款引用。旧版 `category-fields-v1` 继续向已有竞品、市场角色程序提供分项索引。新版独立生成 `category-purpose-fields-v2`，保持两者的引用边界，不能直接用新目录的 ID 替换原驱动因素 ID。

```sh
python3 -B tools/category_pipeline/field_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$OPENCLAW_WORKSPACE"
```

在既有品类执行环境中创建独立任务目录。计划包含 `run_id`、`action=compare_purchase_purposes`、`program_sha256`（由 `field_order.program_hash()` 取得）、`evidence_plan`、`evidence_plan_sha256`、`evidence_manifest_sha256`、`skus`、`workers`、`budget`。证据计划、验收单和清单路径用执行机上的绝对路径。摘要按实际文件字节计算。模型与品类继承上游计划。可用 `prior` 按请求指纹指定原响应文件的 `path`、`sha256`，仅精确匹配的请求可以复用。

1. 小样须来自多个品牌，尽量保留完整子市场、反例和低频用途。OpenClaw 登记后，执行器归纳目录并复核独立购买目的，再分批归类整机理由。每个市场只以本次所选产品为分母，小样不外推市场总量。
2. 逐条检查 `purposes/<run_id>/` 下的 `graph.json`、`audit.json`、`review.json` 和 `manifest.json`。盲评不采用已生成的归属。对尚未归类的核心理由，回查本款原句后仅补充备选证据，并复验所有原有关系、交集和量价。超出上下文的未判项留待核。
3. 独立验收通过后，验收单填入 `decision=pass`、`reviewer`、`manifest`、`sha256` 及 `checks`。核对 `coverage`、`counterexamples`、`overlap`、`evidence`、`review` 后逐项填写布尔值。全量任务使用新批次名、全部上游 SKU 和 `pilot={path, sha256}`，指向这份验收单。保留原程序、输入、预算、目录和小样逐款结果。全量包括仅有交易记录的市场成员。

每个购买目的分开查看 `lead`（主打）、`extended`（含备选）、`review`（仅弱线索）、`configuration`（配置检索线索）。缺少资料为未知。配置关联可能过宽，不得独立判定效果。市场行状态为跨品牌候选、单品牌、已归画像普遍覆盖或缺少主打。相交目的的 `narrows_both` 反映两侧名单是否均有缩小，`separate` 记录存在不重合原文编号的 SKU。二者仅供复核，不能直接认定实际替代关系。各目的成交量不能相加，不能分摊为消费者动机。结果仅为候选，不自动切换线上图谱。

## 消费者需求候选（#140）

在隔离区接续已签收的 #199 单款接入和 #139 全品类通用卖点。两份清单的原目录、部署单及证据要保持可读。旧五维导出和正式图入口不变。

```sh
python3 -B tools/category_pipeline/need_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

每批建立独立目录，部署单 plan.json 的摘要由调度方传入。使用 action 为 induce_common_needs，run_id 为新编号，program_sha256 取 need_order.program_hash()。manifest、manifest_sha256 取接入清单路径和摘要，claims_manifest、claims_sha256 取卖点清单路径和摘要。skus 为目标清单，model 为登记模型。workers 默认 8，size 默认 80。初次用跨品牌子集，包含独有利益、相似主题不同结果及缺证据反例。resume_calls 的格式沿用 #139，两个输入清单及 SKU 范围要一致。

小样通过业务核对后，独立验收人出具签收记录，写入 manifest（本轮小样清单路径）、sha256、reviewer、decision（pass）和 checks。checks 的 audiences、tasks、scenes、concerns、standards、links、negative 要逐项核实。全量部署单添加 pilot 的 path 与 sha256，锁定签收记录、程序、两个来源、模型和分包大小。沿用小样提议词表作为可选项，其他产品仍可提议新义。

1. 先按 SKU 和题号接入原任务、场景、标准、产品回应、整机依据。缺失独立保留。
2. A 读取厂家人群原栏。问题只从明确引用该原栏的题中选，允许只保留人群。逐字出现的客群保留原词。复核其他客群时需要列出额外限定。全量只沿用签收材料中原词与客群名均相同的判断，题目关联仍按本题的实际引文核对。
3. B 归纳任务与场景。场景原文缺失时不补写。不同使用条件可对应同一任务。
4. C 和 B 同批读取，单独保存关注点和共同标准。本款标准、技术路线、比较前提和原文可沿原题查询。
5. 先查原文和候选的错配，再只读被质疑的关系。明确错误局部撤回，疑案留待核。每条修改保留前后编码。独立程序从两份封存材料重算正反向关系。
6. OpenClaw 登记与签收。候选在 needs/<run_id> 下。graph.json 的 catalogue 按五项反查原栏或问题，questions 中 claims 是同片段候选在原栏的零基索引。直接回应依照 links。audit.json 保存提议样本、归属复核和撤回记录。manifest.json 记录摘要、分母和请求用量。复核和发布分开，禁止把厂家定位当成实际购买人群。

顾客利益沿用单款产品项。products 下各机型的 benefits 按原编号保存原始利益、技术、功能、性能及依据，questions 只反查直接回应的问题。空列表表示暂时没有直接对应的购买问题，保留在供给侧。共同标准只用于发起比较，回答问题须回读本款原文与证据。通用问句中列出的全部效果不能自动视为产品具备的能力。

归属包的外层 JSON 损坏时只拆失败包，最多递归两层。缺行只补缺行。仍缺的购买问题只允许一次数字选择，不能新增类别。最终未收到归属的记录见 audit.missing。独立核查程序不为追求覆盖率重写证据或猜测缺项。验收还要比较同批材料在不同分包下的实际归属，固定响应重放只能说明投影可复现。

## 封存单款五组接入（#199）

作为品类建图的独立第一步，读取已签收的 compact-v2 批次。此动作没有单款生成、目录归纳或发布权限。原五维入口保持独立。

使用隔离工作目录，将以下配置写入接入部署单。source 是相对本单的源工作目录，含原 deployment.json 和 candidates/<source_run>/report.json。报告摘要取自原签收。scope 的四项按源批次登记，excluded 列出所有不可用款及其原状态（review 或 failed），无排除时用空对象。不能排除 complete 或 partial。program_sha256 由本版 tools/category_pipeline 下的 intake.program_hash() 计算。

```json
{
  "action": "intake_sku_profiles",
  "run_id": "<新的唯一任务编号>",
  "source": "<封存工作目录>",
  "source_run": "<封存批次>",
  "program_sha256": "<接入程序摘要>",
  "report_sha256": "<源报告摘要>",
  "scope": {
    "project_id": "<项目>", "category_code": "<品类>",
    "version": "<源字典版本>", "fact_snapshot": "<事实批次>"
  },
  "excluded": {}
}
```

```sh
python3 -B tools/category_pipeline/intake_openclaw.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$AGENT_WORKSPACE"
```

OpenClaw 按登记单提交并核收。执行器调用 start.py --await-intake-order，逐款对照原件和 semantic.material 的回读结果。完整性或范围错误不得交接。单款错误留在清单的 errors，其他款继续检查，整批状态为 blocked。相同登记可补签收，不覆盖结果；中断且无清单时另建批次。

下游从 intake.verified_materials(manifest, checksum) 读取，manifest 为 intake/<run_id>/manifest.json，checksum 从本次 OpenClaw 签收单读取。逐款按 identity 和局部编号寻址。groups 完整保留五组候选和待核信息，passages 回到原文，point_whole 反查整机理由，provenance 保存原审计摘要、资料疑点及状态。semantic.material(doc) 提供客群、任务、场景、选择标准和产品利益。客群不自动套用到各题。补充依据、前提、未知与否定均保留原语义。不得让旧版目录任务直接扫描此目录。

## 从新版接入归纳通用卖点候选（#139）

本入口只读上一步已签收的清单。单独使用隔离工作目录和新的 run_id，禁止覆盖旧目录或调用发布入口。OpenClaw 提交任务、核收回执，Python 执行器用已配置模型读取材料和复核，凭据仅由运行环境提供。

在计划文件中填写以下字段，路径使用执行环境中的绝对路径。

| 字段 | 内容 |
|---|---|
| action、run_id | `induce_common_claims`、唯一批次名 |
| program_sha256 | 当前执行环境 `claim_order.program_hash()` 的返回值 |
| manifest、manifest_sha256 | 新版接入清单路径及其 OpenClaw 签收摘要 |
| skus | 去重后的机型编号数组，先取跨品牌子集 |
| model、model_dir | 已登记的模型名、已有本地向量模型目录，文件按配置核验 |
| workers、size | 并发数与首读每包最大原栏数，另受字符预算限制 |
| pilot | 小样省略。全量须提供独立验收文件的 path 和 sha256 |
| resume_calls | 可选。给定前一批响应索引的 path 和 sha256，索引和 calls 位于同一目录。索引记录 manifest_sha256、排序后 skus、requests（请求摘要到响应文件摘要）。同一输入范围、模型、阶段及完整提示一致才复用，每次回读都核对摘要。复用单列计数，不重复计费 |

```sh
python3 -B tools/category_pipeline/claim_order.py "$PLAN" "$PLAN_SHA256" \
  --agent "$OPENCLAW" --workspace "$WORKSPACE"
```

向量只决定阅读顺序。相同片段及同款利益共用首读。首读格式不完整先按最多八条重读，再补读单条。目录按候选短词归纳，跨页时再比跨品牌用途。对改变了名称的候选，按不同的原称和建议用途组合各核对一次，不能直接推出的保留原称。

每个原栏独立保存厂家承诺、原文位置、实现及数字。程序用建议用途、本款承诺和同栏原文核对归属。词面相近本身不足以生成新承诺。归属不明确才交给模型按同栏材料选择已有答案，拒绝或缺失均保留原称。其他品牌常见的表达和原文明说的独立功能可以提示漏项。前者按 SKU 去重并排除当前品牌，后者不要求其他品牌也出现。两者都要有本栏引文并经过确认。背书、参数等无承诺栏不补用途，检查不能重写承诺或另造数字。

输出在 `claims/<run_id>`。graph.json 的 `checked-claims-v2` 将每条承诺的原称放在 name，最终统计用途放在 use。相同原称在不同原栏可以对应不同用途。catalogue 按 use 反查原栏和承诺位置，comparisons 是单独的统计视图，只在已有跨品牌用途之间提议按同一结果归组。只提议一个原用途字面包含的另一个既有用途，且该原用途超过一半的不同机型有其他品牌提供的同一条原文线索。多个候选或跨层推断保留分项。用途范围核对通过后取 SKU 和品牌并集。用 children 反查细项。核验后不改写本款原称、用途或证据。读取旧批次才需用 aliases 查全局映射。audit.json 记录归并建议、审查后用途、同栏暂缓、漏项提示及修订前后。核验程序回到接入清单重建成员关系，再检查修订记录、暂缓项与最终结果一致。

calls 保存逐次用量及批内可复用响应。manifest.json 记录摘要和覆盖。中断后按原登记重启。不得改写结果，或拼接旧批次的部分文件。回读时将签收摘要传给 `intake.read`，再核对图及审计摘要。使用 `claim_checks.evidence(doc, graph)` 查原文、实现、数字和同款关系。原文引用可能指向实现方式，需要结合整栏判断。同栏利益和购买问题只定位材料。厂家宣传覆盖不证明技术等价、消费者认可或市场渗透率。

独立验收须回查原文，核对共同用途、不同路线、独有功能、反例、作用范围和次要独立用途。通过后在独立文件写入小样清单绝对路径 manifest、清单摘要 sha256、decision 为 pass、checks 内 common、routes、unique、negative、scope、secondary 均为 true。全量核对同一接入版、程序、模型与包大小，按全量材料归纳。全量后须复查小样和其他品牌。候选目录不自动晋升为已批准目录。

## 全机型池竞品任务

### 全池补查和复核口径

全池补查按 `tools/sku_competition/pool_alternatives.json` 的品类代码读取附加条件，摘要保存在 `input_hashes.pool_alternative`。只对常规规则未通过且仍在补查范围的候选尝试一次。既有同周价格、价带和基础市场定义保留原值。新路径要求两条独立双端证据、至少一条重要理由、实际同渠道成对价格，且两端没有已知销售单元或量值冲突。洗衣机相似度分支仍须通过原有证据和规格检查。

| 品类 | 额外允许复核的条件 |
|---|---|
| 空调 | 同规格段、规格比至少 0.90、共同任务、升级反向价比至少 0.65 |
| 电热水器 | 同规格段且量值相同，低价替代价比至少 0.50 |
| 油烟机 | 同形态、规格比至少 0.90，低价替代价比至少 0.50 |
| 冰柜 | 同形态同用途，低价替代规格比至少 0.90、价比至少 0.50。单独复核规格差时大值与小值之比至多 1.48 |
| 冰箱、洗衣机 | 同形态，低价替代规格比至少 0.90、价比至少 0.50。单独复核规格差时大值与小值之比至多 1.32 |
| 电视 | 相邻屏幕档仅在尺寸比不超过 1.15 时补查 |

规格取舍须有共同任务并通过原渠道预算。不得同时放宽规格与价格，也不得以低价比推高升级上限。低价和升级按各自渠道及报价差复核，不能将有条件替代直接解读成同预算。逐款表的 regular_budget、trade_up、lower_price、other_conditions、missing_price 合计为 unblocked，含未审部分。新增替代须检查业务结论，不自动发布。

登记部署可选 `"compact_audits": true`，仅将逐对候选核验写为 gzip CSV。范围审计、价格复算和诊断读同一文件，若同批同时出现两个版本则停止。全榜和验收回执格式保持不变。

### 任务登记

使用已审阅的事实与战场快照。网关登记部署文件和入口 `deploy/run-category <deployment.json> --request <order.json>`。开发环境等价入口为 `python3 tools/category_pipeline/start.py <deployment.json> --request <order.json>`。部署文件由负责人登记，OpenClaw 只提交匹配的任务单。示例中的路径和摘要需换成该批次实际值。

```json
{
  "action": "review_model_pool",
  "run_id": "weekly-01",
  "mode": "review",
  "workers": 2,
  "workbook": "<工作簿绝对路径>",
  "workbook_sha256": "<工作簿文件摘要>",
  "output": "weekly-01",
  "categories": {
    "TV": {
      "work": "<已审品类工作目录>",
      "config": "<competition-config.json 绝对路径>",
      "config_sha256": "<配置文件摘要>",
      "binding": "<任一已审品牌的 rank-brand-1-bind.json 绝对路径>",
      "binding_sha256": "<绑定文件摘要>",
      "snapshot": "<事实批次键>",
      "project_id": "<项目>",
      "brain_id": "<实例 ID>",
      "battle_sha256": "<battle-verify.json 的 manifest_sha256>",
      "prior_shortfalls": [],
      "prior_rejections": {}
    }
  }
}
```

任务单仅含 `{"action":"review_model_pool","run_id":"weekly-01","deployment_sha256":"<登记部署文件的 SHA-256>"}`。新一轮请用独立输出目录，禁止覆盖旧批次。按品类增加 categories 条目。每项可指定 acceptance_options 绝对路径，默认使用品类工作目录下的 acceptance-options.json。并发进程各自沿用该文件的业务复核并发设置。

冰箱、冰柜、电热水器按厂家主标题中明确标出的单一升数核对容量字段原值。仅当主标题与有依据的原值不一致时，记录容量疑点并阻止相关榜单发布。其他卖点可能描述分区、内胆或连续出水量，保留原文供复核，不能用来抵消主标题冲突。字段单位与实际容量仍以核准后的事实为准。

1. 将工作簿机型池与冻结事实按品类、编码、品牌和完整型号核对。未匹配项仅在 pool.json 中列出。使用全部已匹配款轮流作主体，外牌池排除自身品牌及同组品牌。旧榜的主体也须重算。目录与战场回执只证明指定快照，发布前仍须核对线上前序版本。
2. 每款先按原规则计算。短缺时才复核有直接依据的近规格替代。升级方向采用原市场最低价格比的反向界限，低价方向沿用配置低价替代下限。这两种跨档路径要求至少两项独立购买利益、双方重要且至少一方核心的共同依据，保留原预算结论。不同洗衣结构、家用冷冻柜形态及冰箱门体限规格比至少 90%、两项独立利益、共同重要任务及可比价格或缺价跳过。明示套装只与明示套装比较，禁止推算拆分价。成交单元或容量原文冲突未核实时阻断发布。
3. audit 只做范围、证据结构、同周同渠道价格和覆盖核对。shortfalls 额外复核短缺款与 prior_shortfalls 指定的历史问题款。只有 review 对完整品牌前十含并列逐对复核。把同快照的历史 回避的理由证据.json 文件绝对路径及对应 SHA-256 放入 prior_rejections 映射，程序按原运行摘要核验后合并，不复制旧名次。发生新否决时按证据编号重算和重审。短缺品牌仍需检查其他机型。
4. 查看 pool-report.json、pool-skus.csv、各品牌 result.json 和最后一次排名的 diagnostic/feedback.json。状态 incomplete 代表中断，blocked 对应退出码 2，pending_business_review 只代表阶段完成。只有 passed 才代表全池验收通过。任务不会发布图谱。正式入图仍走原品牌发布流程，发布器校验本次榜单与业务回执并逐对检查通过状态。

### 按购买决策复核全池

登记部署时将 mode 设为 `decisions`。每次使用独立目录，并由 OpenClaw 向原登记入口提交任务单。工作簿或事实批次变更后，先更新上游核准快照与配置摘要，重新核对池内名单。仅同快照可继承已否决的证据编号。原榜沿用 shortfalls 复核范围，新增选购关系对所有主体运行。

每款从未被阻断的原榜优先取最多三款，再从不同需求、价格和结构路径交替补查。首轮最多送审六款，通过数不足时再核最多六款新对手，保留两轮结论和补查名单。套装只比较厂家明示的套装方案。洗衣机主标题明确的单一公斤数与图中量值不一致时，保留原值、屏蔽争议量值，不推定字段单位。优先使用预算内的同周同渠道价格，再选相对价差最小的渠道，其他报价保留在候选证据中。

仍有短缺时，程序从同一品类核准快照重新读取逐款厂家原句。按 `alternative_tasks.json` 查找其他共同用途，每轮最多四款，达到品类最低数或该用途候选用尽即停止。关键词只供检索。独立复核须引用双方原始编号并说明取舍，补查只产生方案或场景关系。不同购买条件允许重新审查同一对手，原先通过的对手不再送审。补查记录在选购方案复核文件的 `supplement` 中，`offers`、`checks`、`previous` 分别保留新证据、补查意见和已有判定。计数按有向机型对去重。图中的 `task_proof` 指向两端的具体原句。

空调单机优先核对推荐面积交集。厂家同段列明多个匹数时按本款明确匹数核对。缺面积时只可比较同市场、同形态的舒适需求，不能推断适配。商用定位还须满足同规格且双方明示商铺用途。商铺存在两个机位时可另查双机分区方案。两端均须有商铺或门店原文，两个服务区各自处于对手推荐面积范围内，店面整体处于本款推荐范围内。仅作方案筛选，实际负荷和安装另核。按单机价格估计两台硬件费用时保留价格来源，不得当作成套报价、预算匹配、性能等效或两个竞品。

多筒洗护中心与套装均明确独立分洗和烘干时，可比较分区洗烘用途，屏蔽容量和价格，不推定销售单元。冰柜补查须逐端核对家庭或商户场所证据。

同一工作簿与品类快照可以在登记文件中设置可选的 prior_cache。directory 指向已结束的 decisions 输出目录，sha256 为按相对路径排序的复核缓存清单摘要。清单每行依次为文件 SHA-256、两个空格、不带前导 ./ 的相对路径、换行。只读上轮，校验摘要后复制到本轮独立目录。仅在提示、模型和完整输入的联合摘要匹配且返回结构通过校验时才复用。发生数据更新应使用新登记及全新目录。

验收时先核对当批机型池主体及排除项，再查 `purchase_graph.coverage_met` 和 `below_three`。当且仅当全部主体各有至少三个不同的通过对手时，三款覆盖达标。补查次数 `task_checks` 可包含原对手，补查通过数 `task_passes` 已含在总关系数中。原榜发布阻断仍独立生效。

独立复核分别记录具体任务、必要条件、可放弃的偏好、改选收益和代价。每条通过关系有直接、方案、场景三种主类型之一。只有跨出同预算范围并通过改选复核，才按价格方向追加升级或降级标签。标签数不可相加计算对手数量。缺价、套装、容量争议或房间适配待核不计直接竞品。

`pool-relations.jsonl` 每行是一对从本款指向候选的关系，保留证据、渠道、限制、版本和复核状态。反向关系单独判断。未通过、未送审、未找到候选分别查最后一轮的选购方案复核、候选和 pool-skus.csv。按每款 choice_pass 统计去重后的通过数，purchase_graph 汇总关系、覆盖和摘要。原榜 unblocked 仍含未经业务复核的估计，两种口径不得相加。未取得三个通过方案不代表市场上没有三款对手。独立模型复核仅供业务确认，不改变原榜和发布状态。

### 只补充未进入选购图的本品

使用 `tools/category_pipeline/own_choice_package.py`。各命令依次接受动作、已登记部署文件、冻结输入目录和独立计算目录。运行时将仓库根目录和 category_pipeline 模块目录加入 PYTHONPATH。原版已有主体不重审，外牌只取同品类已授权的监控池，校验品牌组。原榜只用于安排检索顺序。按品类选购期使用已去重周成交，同周同渠道才比价。只有厂家原文的机型仅用两端原文做任务补查。

1. `freeze` 另传 `--bundle`、`--metric-root` 和 `--manufacturer-rows`。最后一项为按品类和机型编码分层的 JSON，限本期厂家补充机型，来自对应型号、品牌、月份和记录 ID 的前三个槽位标题与说明。冻结后由计算账号只读使用。不要把现场输入提交到仓库。
2. `prepare` 只算候选。`review` 使用登记的独立复核模型，补查未达标机型。仅同一批次使用同一计算目录。
3. `package --output 新目录` 重放复核，按主体和目标分别建索引。未达三款的主体保留，整批阻断。反查不生成反向关系。
4. 负责人确认报告和关系两个摘要后，运行 `own_choice_release.py 结果目录 冻结输入目录 计算目录 新目录 审批文件 程序提交`，审批字段沿用下方 approval。重放一致才生成已批准的增量图。使用只读版本目录，由管理员原子切换 `own-choices/current.json` 到该目录的 manifest.json。保留原图包和前一入口，更新基础图时重新核验。使用 `python3 -m tools.metric_graph.published --store 存储目录 --category 品类代码 --choices 机型编码` 分别回读正向和反向命中。

### 新增竞品的有向补图

以正式机型池、已授权补充竞品和当前图入口冻结同一批输入。用 `peer_choices.calculate` 在隔离目录计算同一基础市场的候选，从已发布价格带和选购观察周核实同渠道价格。优先送审一款最接近的同市场本品，沿用同一复核标准。不同规格或缺乏成对成交时不得认定直接替代。只在不足三款时按双方原文再查共同任务。同组品牌、池外机型、未通过的判断不写关系。

`peer_choice_package.package` 重算候选并核对复核凭证、任务出处、成交和方向。负责人授权的本批范围、关系及报告摘要交由 `approved` 重放核对。将返回的分品类内容作为 `peer_increment` 附加到原增量图副本，独立保留 `peer_approval` 和各品类规范内容摘要 `peer_hashes`。原图、原本品关系和证据编号均保留。按现有发布事务固定版本、预验、切换并通过 MCP 回读。后续事实更新沿用原复核期和证据，授权和画像有变需重新审核。

在竞品影响接口的 `alternatives` 读取该款出发的替代关系，`matches` 单列与指定本品的交集。两项有重叠，不得相加或倒推反向关系。

### 发布已确认的选购竞品

选购图以同一购买任务为依据，每个品类有独立的 `sources/<项目>-<小写品类代码，横线分隔>-purchase-competitors-current` 入口。按 SKU 查购买替代关系时读取这个入口。只有用户明确要看原始排名、分数或并列时才查各品牌的原竞品榜。两种结果分开计数。新图不会改变原榜的阻断状态。每条关系保留独立模型复核时的原文、条件和限制，外层另记本批发布确认依据。

负责人确认指定批次后登记独立的发布文件。以下路径及摘要均应替换为现场值。计算部署文件仍用原件，结果目录保留原分片或同目录的 `review-evidence.tar.gz`。新版本填写每个品类已回读的上一批 batch，首次为 null。版本由计算批次确定，已登记的输入、确认记录和程序提交不可原地替换。

```json
{
  "action": "publish_purchase_graph",
  "run_id": "approved-run",
  "program": "<正式程序的完整提交>",
  "calculation": "<原计算部署文件>",
  "results": "<原报告和证据目录>",
  "output": "<独立发布目录>",
  "previous": {"AC": null},
  "approval": {
    "decision": "approved",
    "reference": "<业务确认依据>",
    "report_sha256": "<pool-report.json 的 SHA256>",
    "relations_sha256": "<pool-relations.jsonl 的 SHA256>"
  }
}
```

1. 使用现场的图谱环境运行 `python3 tools/category_pipeline/purchase_release.py <发布文件> --preview`。程序逐品类重放最终复核，复读 Excel、事实包、上游回执和当前指针，不写图。旧榜不足三款不能用来否定另一种口径的选购关系，也不允许将选购关系填进原榜。
2. 登记 `deploy/run-category <发布文件> --request <新任务单路径> --await-pool-order <发布文件SHA256>`。OpenClaw 只提交 action、run_id、deployment_sha256 三个字段，action 必须为 publish_purchase_graph。计算任务单没有发布权限。
3. 所有品类先写版本包并核实双向关系，之后按品类前序批次切换，再逐品类回读。跨实例切换逐个进行。中断时先检查各品类的 stage、activate、verify 回执和线上入口，只用原登记版本续跑。前序发生变化须重新核对。只有所有品类完成才签发 `acceptance-report.json`。程序回退与图数据回退分别处理，保留旧版本和图包。
4. 通过 `deploy/run-category <发布文件> --request <原任务单> --verify-purchase` 独立回读。在该版图谱程序下运行 `python3 tools/category_pipeline/purchase_release.py <发布目录>/acceptance-report.json <品类代码> <SKU> [--reverse]`。索引用于定位，关系从目标脑实时读取，当前版本变化则拒绝冒用旧结果。

### 历史复核

旧品类配置未指定 business_review_retries 时，全池任务最多进行 3 轮纠错。显式为 0 时关闭自动纠错。没有新证据可剔除则立即结束。下一批仍使用相同快照时，将上轮报告各品类的 next_rejections 原样登记到对应项的 prior_rejections。新快照须重新核对证据，不跨版本照搬否决记录。

在禁止通用命令的 OpenClaw 会话中，网关可先为本批登记一次性命令 `deploy/run-category <部署文件> --request <固定任务单路径> --await-pool-order <部署文件SHA256>`。网关等待最多 600 秒。OpenClaw 在工作目录写入上述三字段任务单即触发计算。使用独立的新文件名和输出目录。任务单不接受命令或覆盖部署参数。任务退出码 2 仍表示验收被阻断。

全池按容量冲突及本轮整对否决、待定结果扣除后判断是否补查。复核后新出现的缺口在配置的重试轮次内触发补查，整对否决保留原始记录。仅在逐条错误类型、解释和序号对应时回避相关证据。套装冲突在没有候选时同样列出。报告中的 unblocked 包含待审，unblocked_unreviewed 单列待审。原始认定和已复核通过数分开读取。

每类图谱生成后由独立的 `stage_review.py` 复核封存版本和测试脑回读。画像和语义归属阶段核对逐款原文证据、参数关系及版本。调度器保存复核报告，根据已登记的错误调用修复程序，独立复验后继续下游。不同阶段可限定复验次数，同一失败重复出现时保存断点和诊断。同一批最后执行总验收。

竞品短缺反馈包含品牌和受影响的本品 SKU、候选清单摘要和同周同渠道价格复算结果。原竞品程序基于原事实与全部外牌候选定向重算。复验核对候选清单、原始价格证据和认定数量。仍未达到门槛时记录复验失败，测试脑不会发布该批竞品。已封存的既有断点可用 `start.py <部署配置> --resume-review competitors` 只复验竞品和随后适用的总验收。文件保存在批次目录的 `stage-reviews/`，总报告记录所引用的阶段复核报告。

完整批次最后由 `acceptance.py` 自动验收。程序重新读 Excel 和源库范围，核对每款事实、画像、语义归属和战场，调用各图的只读 `verify`，再逐品牌核对本品榜、外牌候选、前十并列及双向关系。厂家资料不足、机型池内自有品牌和语义分类失败各有单独记录。

业务检查使用独立的模型请求逐 SKU 审查主张、维度、战场，逐对审查入榜竞品的购买问题、双方原句、规格和可用的同渠道价格。通过结论须有对应引用，回复缺项、待判断或模型不可用均不能签发通过。可在品类配置的 `acceptance.model` 与 `acceptance.workers` 设置质检模型及并发，默认沿用该品类的模型和并发配置。模型审查是对现有证据的判断。

独立执行入口为 `python3 tools/category_pipeline/acceptance.py --plan <批次目录>/pipeline.json --options <批次目录>/acceptance-options.json`。沿用生成程序的数据库、只读核验及模型运行环境，无需 Codex。结果写入 `acceptance-report.json`，完整逐项业务判断在 `acceptance-business.json`。只有 `passed` 返回 0。`failed`、`needs_review` 与 `incomplete` 返回 2。上游中断时调度器自动生成诊断报告，可按其中的阶段、SKU 和证据定位。竞品数不足时报告附各本品认定数，并按比较路径、裁定和原始理由汇总短缺型号的全部候选。程序核对逐对清单、去重候选数和竞品阶段回执，保留清单摘要供回查。

`run.py --config <批次配置>` 读取部署方维护的 JSON。各阶段按依赖顺序运行命令，保存日志和可校验的输出摘要。失败后用相同命令续跑。状态可用 `--status` 读取。受控试跑可以使用 `--until <阶段>`。

新品类从部署配置启动。OpenClaw 调用单一程序建立或复用配置指定的独立脑，回读技术验收页，将实例 ID 绑定到本批，再启动业务流程。命令任务可用 `--request` 指定 OpenClaw 工作区中的任务单，核对批次、品类、目标名和获批目录摘要。

```sh
python3 tools/category_pipeline/start.py "$deployment"
```

标准顺序为 Excel 名单与事实、事实图回读、市场调研和字段释义、行业知识图、逐款画像与解析卖点图、通用卖点图、客群、场景、任务、关注点、价值战场、本品竞品。无目录的品类在解析卖点图之后，从本批事实中的厂家原文和已抓取的调研来源提炼目录。细项超限时按原草稿编号归并，自动复验后续跑。完整批次的程序验收核对一级项数量、细项去向、原文引文和 SKU 关联，签发绑定当前目录摘要的确认回执，随后发布通用卖点。已有获批目录时在同一位置逐栏核对原文并复用。

已有绑定实例时也可以先生成完整计划再运行。

```sh
python3 tools/category_pipeline/prepare_plan.py prepare /private/refrigerator-deployment.json
python3 tools/category_pipeline/run.py --config /private/fridge-worksheet-trial-v1/pipeline.json
```

部署 JSON 参照 `configs/category-pipeline/refrigerator-deployment.example.json`。把配置中的路径指向该环境的实际文件。GBrain 目标使用建脑程序已回读的实例 ID。数据源使用事实配置已有的连接环境变量。价控程序使用 `pymysql`，Excel 只读解析使用 `openpyxl`，原文向量阶段使用现有分组程序所需的 Python 运行环境与模型。

配置包含 `run_id`、`workspace` 和 `stages`。每个阶段配置 `name`、参数数组 `argv`、`depends_on`、用于计算摘要的 `inputs`、`outputs` 及可选的 JSON `checks`。相对文件路径以工作目录为准。阶段间通过文件和回执交接。输入版本与输出摘要相同才复用已通过阶段。

部署计划从同一份品类配置生成各阶段实际使用的子配置。调整战场参数时，仅重算战场和依赖该结果的竞品阶段。

在已有当前版本的测试脑更新战场或竞品时，在部署配置填写 `previous_battlefield` 或按品牌填写 `previous_competitors`，值取已回读的当前图包批次键。程序保存新图包，并由 GBrain 核对前序版本后切换当前入口。

Excel 适配器 `scope.py` 从「本品机型」和「机型池」读取品类、品牌、型号和机型编码，核对属性表与有实质内容的厂家卖点，保留所选记录的原行和资料期。数据集保留合格本品和外牌候选。竞品计算与发布绑定同一份 Excel 范围的摘要。每品牌均保留完整的认定、待核和排除清单。前十名含并列，现有最低竞品数按既有发布规则执行。

第一段执行名单、属性、周零售、价控和事实图谱。行业来源由品类配置登记，调研程序保存抓取的正文、按题回执、引用原句、缺口与属性字段注释。SKU 画像通过品类配置选择 `model_provider`。设为 `deepseek` 时使用 `DEEPSEEK_API_KEY`，由现有输出与证据校验器验收。后续阶段使用已保存的画像生成通用归属工作单，再调用现有审阅和图谱发布程序。`continue_plan.py` 将这些下游阶段接入同一份部署计划。

品类选项中的 `market` 和 `competition` 可以分别填规则对象，也可填相对于品类选项文件的 JSON 路径。空调可直接引用 `../sku-profile/market-battlefields/air-conditioner.json` 和 `../sku-profile/competitors/air-conditioner.json`。引用已有规则时，上游通用关注点等编码须与该规则一致。调度器记录源文件摘要，源文件变化后重新执行 `prepare`。

已有完整战场规则可直接复用。需要提炼时，每个基础市场按核心问题覆盖数选择代表原文。模型只能建议主题，每个组合都要回到本市场全部 SKU 核对，同一款的同一核心购买问题必须有直接依据支持组合中的每项标准。确认的主题保留原文和卖点编号，并沿用 V2 的 `needs_match: all`。待核组合保存在 `pending_fields`，未分配的标准和 SKU 保存在 `unresolved`。

竞品配置支持 `benefit_scopes`，用选择标准触发核对，逐项查双方的直接卖点、对应引文和属性。冰箱启用 `review_focused_if_short`，只有次要购买理由相同的候选保留在逐对待核明细。

竞品配置可启用 `allow_focused_recheck`。核心购买问题的竞品不足时，使用同样的规格、价格及双方直接证据核对本款的重点比较问题，并在榜单标明适用问题。对于有同期同渠道价格的型号，`minimum_peer_price_ratio` 可限制远低于本品的价位。缺同渠道价格时，继续核对其余依据。

OpenClaw 的命令任务启动同一个 CatForge 入口。配置中的工作目录、数据目录、GBrain 绑定和模型凭据由服务器提供。给命令任务设置覆盖全批的执行时间，按阶段日志和 GBrain 回执核对实际状态。图谱回执固定目标脑 ID 和数据源。相同配置也可从命令行直接续跑。

同一批次的画像结果通过现有清单安全续跑。配置 `result_cache` 后，只有通过校验的模型响应才进入共享缓存。下一批使用同一份实际输入、模型和规则时复用响应，并在新批次重做原文与关系校验。新的事实快照仍使用新批次目录。批次目录和缓存须位于获准保存 SKU 数据的路径。

### 单独审阅通用卖点

首次建目录的顺序为 `claim-source → claim-details → claim-catalogue → claim-approval`。来源阶段沿用事实名单的属性与规格条件。细项层保存技术实现、适用对象与原句。一级层归并购买利益，按合格名单为每一细项登记去向，按 SKU、原文栏、一级项去重。确认时同时绑定 `claim-hierarchy.json`，里面保留逐条引文、SKU 特征、待核、零覆盖项和缺少一级归属的 SKU。

品类选项 `catalogue_policy.max_primary` 设置一级项上限，首次归纳默认 25，可按品类配置至 50。无历史目录时模型按当前原文生成并复核归并方案。可在 `catalogue_policy.reference` 引用品类的参考划分。参考项按名称、定义及边界的组合摘要识别；新增或业务含义改变的细项需要重新对照引文。已有获批目录继续走原有入口。洗衣机参考文件登记的是候选审阅方案，业务发布仍须单独确认。

洗衣机首轮配置见 `configs/category-pipeline/washer-review-deployment.example.json`。省略 `claim_seed` 时，程序按 Excel 两张表确定本品与外牌范围，在本品类厂家资料中按品牌、型号核对，选择有有效卖点的最新原表行。每个栏目保留期次和原行定位。只需部署现有向量模型与 Python 环境、配置行业资料和模型服务，即可启动审阅。

```sh
python3 tools/category_pipeline/prepare_plan.py prepare-review "$deployment"
python3 tools/category_pipeline/run.py --config "$work/review-plan.json"
```

程序核对每个原文粗组，结合研究资料提出候选，回查第一次未覆盖的原文，复核每条归属的连续引文。目录保留最多 50 项。审阅包含候选表、原文关联、逐栏结果和粗组去向。单条原文可支持多个不同利益，也可留待审阅。此时状态为 `awaiting_confirmation`。经业务负责人确认该版本后登记候选文件的 SHA-256。

```sh
python3 tools/category_pipeline/claim_catalogue.py approve "$work/claim-catalogue-candidate.json" "$confirmed_sha" "$work/claim-approval.json"
```

完整部署沿用相同的批次、工作目录和来源，另配测试脑、可比规格、基础市场与竞品规则，使用 `prepare` 和 `run.py` 续跑。属性与厂家卖点均合格的 SKU 才进入事实图谱。写卖点图时复用获批原文关系，每款逐栏比对原表定位、品牌、型号和正文；来源变化需要重新核对。要更新源库数据时创建新的批次重新取快照。

### 竞品关注点版本及断点

品类竞品规则引用关注点编码时，用 `python3 tools/sku_competition/criterion_binding.py 已审关注点目录.json` 取得 `criterion_binding`，核对业务含义后将其登记在该品类的竞品配置。该值绑定项目、品类及全部编码、名称、定义和边界。名称或含义变更会中止复用旧规则。纯通用策略可以用当前品类实际生成的关注点计算。重建计划后，竞品代码模块、实际目录或评分配置的变化都会使竞品阶段重算，仍可复用输入未变的上游阶段。

可在部署配置中指定 `profile_repair_model`。完成首轮逐款尝试后，修复模型只处理尚无有效结果的 SKU，常规校验照常执行。逐次执行回执注明实际使用的修复模型。
