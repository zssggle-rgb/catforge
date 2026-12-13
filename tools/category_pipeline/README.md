# CatForge 品类图谱分段执行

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
