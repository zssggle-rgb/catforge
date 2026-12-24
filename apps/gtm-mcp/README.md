# CatForge GTM MCP

### 专家分支的竞争场景简报

在[六项专家研究的指定视图](../../docs/expert-qa/wave1-business.md)传 `compact=true`。例如调用 `analyze_new_competitor_impact`，参数为 `{"competitor":"美菱502","view":"dynamics","compact":true}`。允许传授权编码、完整型号、品牌与型号，冰箱另支持品牌加容量。跨品类重名时显式传 `category_code`。选择结果包含 `status=choose_model` 时展示 `options` 和 `manager_report`，请用户确认型号或链接。多款预览不能替代单款结果。

简报 1.2 将事实正文和可选的 `next_checks` 分开。直接渲染正文，需要时从同次结果中追加一条核查建议。OpenClaw 通过[单轮客户端与受限插件](../../docs/expert-qa/wave1-business.md#经理简报的交付与复验)交付。普通聊天原稿仍需核对。

已定位单款后展示 `structuredContent.manager_report`。将同次结果的 `follow_ups` 作为推荐提问，沿用工具、明确视图、机型、范围和 `version`，传 `follow_up={"analysis_id":"原分析编号","question":"原问题"}`，读取 `reply`。程序复用、查证和审计按同一明确视图去掉 `compact` 读取完整结构。新增视图先在隔离环境验收，接入前检查目标服务工具签名。

多品类正式服务共用 `/mcp/gtm`。先调用 `query_monitored_products`，空参数返回已开放的品类、授权本品和竞品数量、支持的分析、周次、渠道和各自版本。传 `{"category_code":"RANGE_HOOD","limit":10}` 可查看油烟机实报量价和首批机型。用 `next_offset` 继续分页，或传 `product` 指定 SKU 编码，传完整型号时加 `"lookup":"model"`。每一行只统计同渠道、同周的授权机型，未报与零销量分开，量额名单不一致时均价为空。仅监控品类可以查竞品量价，不能用池外本品作对照。

新批次机型范围为有有效卖点的本品及价格监控成员，按机型去重后应用访问授权。`own` 表示本品，`in_pool` 表示价格监控成员，旧数据未声明时保留未知。目录的本品数只统计可查的本品。仅有厂家资料的补充本品可查原文与实报量价，不补造购买问题或竞品关系。

以下分析入口在多品类模式下均接受 `category_code`。市场地图必须指定品类，其他分析可省略并用唯一匹配的授权编码或完整型号选品类。重名时指定品类，追问沿用该品类和版本。跨品类对照会被拒绝。旧版单品类包和样例维持原有工具协议。

按[专家能力登记表](../../docs/brand-manager-expert-capabilities.md)查找分析程序与 Skill。先调用 `tools/list` 确认当前授权和图包实际提供哪些工具。

| 工具 | 用途 | arguments 示例 |
| --- | --- | --- |
| [`analyze_new_competitor_impact`](competitor-relations.md) | CR-05，从我品查备选竞品，或从竞品反查涉及的我品 | `{"own":"A"}` 或 `{"competitor":"X"}` |
| [`analyze_key_product_performance`](business-performance.md) | 复盘一个我品，可指定同门。BA-05 视图查询单款近四周、近十三周成交及店铺报价 | `{"own":"A","view":"business_performance"}` |
| [`analyze_key_product_performance`](product-diagnosis.md) | BA-06，逐渠道与大盘、同门、主要竞品对照并列可核线索 | `{"own":"A","sibling":"B","view":"diagnosis"}` |
| [`compare_products`](competitive-comparison.md) | CR-06，双品选购问题、产品价值、同渠道成交及观察份额 | `{"own":"A","competitor":"X","view":"competitive_comparison"}` |
| [`compare_products`](iteration-plan.md) | PI-02，基于同档能力、需求和双品对照查看冰箱迭代候选 | `{"own":"A","competitor":"X","channel":"专业电商","view":"iteration_plan"}` |
| [`get_sku_profile`](product-definition.md) | PR-05，按同一规则查看授权我品或竞品的单款产品定义、价值、卖点、登记配置和原文 | `{"sku":"A","profile_type":"product_definition"}` |
| [`get_sku_profile`](consumer-demand.md) | CI-04，目标人群、场景、任务、需求与本款直接回应 | `{"sku":"A","profile_type":"consumer_demand"}` |
| [`get_sku_profile`](purchase-decision.md) | CI-05，候选入选条件、比较因素和可核验的消费者自述 | `{"sku":"A","profile_type":"purchase_decision"}` |
| [`get_brand_profile`](brand-audience.md) | CI-01，按冰箱授权目录读取品牌服务人群、共同任务、关注点和机型明细 | `{"brand":"登记品牌","category_code":"REFRIGERATOR"}` |
| [`get_market_map`](market-map.md) | MR-03，规格与价格带、战场成员、交集及单款回查。需要授权战场图，样例包不含此图 | `{"category_code":"REFRIGERATOR"}` |
| [`get_market_size`](market-environment.md) | BA-03，逐渠道看市场、需求关联货品、竞争与本品变化 | `{"category_code":"REFRIGERATOR","view":"environment"}` |
| [`get_market_size`](portfolio-performance.md) | BA-04，逐渠道查看授权本品组合及单款增减贡献 | `{"category_code":"REFRIGERATOR","view":"portfolio","weeks":4}` |
| [`get_market_size`](brand-performance.md) | BA-01，逐渠道看品牌量价、份额和增长来源 | `{"category_code":"REFRIGERATOR","view":"brand_performance","brand":"样例品牌"}` |
| [`get_market_size`](brand-risk.md) | BA-02，逐渠道看单款集中度、持续失份额与增长线索 | `{"category_code":"REFRIGERATOR","view":"brand_risk","brand":"样例品牌"}` |
| [`get_market_size`](market-competition.md) | CR-03，战场领先品牌、接近对手、集中度和可比变化 | `{"category_code":"REFRIGERATOR","view":"competition"}` |
| [`get_market_size`](market-size.md) | MR-04，按授权成员计算周成交、同成员增速与构成份额。需要授权市场图和正式周表 | `{"category_code":"REFRIGERATOR","dimension":"brand"}` |
| [`get_consumer_map`](consumer-map.md) | CI-03，消费者需求分组、同题依据、关联机型、交集及观察成交 | `{"category_code":"REFRIGERATOR"}` |

T7 和 T8 在进程内复用[产品知识读取](product-knowledge.md)和[双款产品比较](product-comparison.md)。顾客取舍及带价选择见 [T6 用户原声设计](t6-voc.md)。

## 给工作台和智能体

服务的文本结果直接给人阅读。GTM 工作台读取 `structuredContent.summary`、`report.findings`、`report.focus` 与 `gaps`。问答按钮用 `follow_ups[].question`，点击直接用返回的 `answer`。沿 `evidence_refs` 找到 `provenance.evidence` 中对应的 `field_path`，在同一业务对象读取底层依据。1.2 保留反查原有结构化明细。解析旧版文本 JSON 的客户端应改用结构化字段。

分析工具及追问统一使用 `/mcp/gtm`。建议在同一连接里先取报告，再按需追问。

1. 首次调用省略 `ai`。有可展示发现时，`result.structuredContent.follow_ups` 包含三组 `question`、`answer`、`evidence_refs`，`generation` 为 `rules`。总结下方的「你可能还想问」按返回顺序显示原题，点击直接展开答案和依据，无需再请求。无可用发现时返回空数组，隐藏栏目。
2. 自由追问再次调用原工具，沿用原参数并加上 `version`、`ai: true` 和 `follow_up: {"analysis_id":"原标识","question":"还需核实什么？"}`。取 `reply`。服务器按当前授权重算原分析并校验标识。数据版本或分析内容已变化时重新获取报告。MCP 会话维护协议状态，服务端不保存多轮对话历史。
3. 首问传 `ai: true` 时，支持 MCP sampling 的客户端可以在已选答案的可用表达中选择直接展示、分段或先给核查动作。模型只返回 `choices`，按 Q1、Q2、Q3 顺序各给一个 `key` 和 `style`。服务端保留原题、顺序、限制和依据。采用客户端选择时标记 `client_ai`。不支持、拒绝、超时或输出无效则整组保留规则版并标记 `fallback`。自由追问另用带引用的自然语言回答，仍需结合原文复核。

### 总结和「你可能还想问」

默认按本次 `summary` 选题。程序从授权结果中形成候选，按与总结的关联、是否已答、业务优先级和证据选取三个不同意图。允许三题追问同一个现象的不同侧面。没有足够数据时说明可见范围或如何核实。当前以规则估计阅读兴趣，没有按用户点击历史建模。

若工作台自己撰写 AI 总结，可在调用原工具时附加 `displayed_summary`（最多 4000 字符）。若改写发生在首问之后，可带原 `version` 和原业务参数再请求一次，省略 `follow_up`，使用新报告的题组和 `analysis_id`。继续追问时保持该参数不变。工作台展示服务原总结时无需这一轮请求。

外部总结只参与本地文本匹配和排序，不写入报告，不进入采样提示，也不能提供新的数字或证据。能识别已出现的结论、数字格式及部分关键词，不能保证识别所有同义改写。首问模型只收到已选问题所需的证据摘要，超出输入长度时回退。自由追问按相关性取最多 12 条摘要。升级选题规则后旧分析编号可能需要刷新。

T4 的原始选购边可能保留历史报价，供回查。推荐答案不把它当作周成交。T7 用两期可比渠道核算增减和均价构成。T8 的销量差按我品减竞品、价格差按竞品减我品。T7 的 `placements` 复用产品知识中购买问题到原始栏目的映射，缺少直接关系时只描述可见资料。

T7、T8 的 `lookup` 默认按编码，传 `model` 时所有型号均传全称。每个工具都要求有证据权限，T8 还需竞品清单。双品 MCP 已移除 `scenarios` 输入和 `comparison.scenarios` 输出。旧客户端应刷新工具定义并移除该参数。产品本身的尺寸、安装相关配置及原始卖点保留。

- 正常分析返回 `ok`。实际成交缺报、缺可比周等影响本次量价结论时，返回 `partial` 并列出原因。无可读发现返回 `unavailable`。状态只说明本次分析的可用性。
- 无有效消费者反馈时略过偏好分析。厂家资料按同一来源最近两期比较，`selling_point_change` 为 `changed` 时才报告卖点变化。两期标题及顺序相同为 `unchanged`。只有现有卖点且没有可比版本时按无变化沿用，记作 `assumed_unchanged`，不据此声称已核实历史。完全没有卖点资料时为 `null`。这些可选资料不触发缺口和降级。
- `channel` 仅筛成交记录。多期成交按渠道周汇总，缺渠道不拼总量，缺周不算环比，零销量不算均价。成交均价按总额除总量。详见[分批验收范围](reports-plan.md)。

## 调用

应用只绑定本机回环地址。使用 systemd 凭据或私有环境变量 `CATFORGE_GTM_TOKEN`。客户端每次请求发送 `Authorization: Bearer <token>`，通过 Streamable HTTP 连接本机 `http://127.0.0.1:8765/mcp/gtm` 或网关的同一路径。每个实例使用单独的凭据和只读授权清单。见[部署、同步和真实客户端验证](ops/README.md)。

从无状态客户端迁移时，先执行 MCP 初始化，后续请求携带服务器返回的 `Mcp-Session-Id`。支持 JSON 和 SSE 两种响应，按事件读取 JSON-RPC 结果。官方 SDK 会管理初始化后的会话。过期或服务重启后重新初始化。旧路径 `/mcp/gtm/ai` 是兼容别名，新接入无需配置第二个地址。

在已有安装的隔离环境运行 `catforge-gtm --sample`，或运行 `catforge-gtm --release /path/to/release.json`。二者必须且只能选择一个。未配置凭据、绑定不匹配或图包损坏时拒绝启动。样例永远标记为 `sample`。

`tools/list` 返回输入、输出 JSON Schema。保留 #63 的工具名称，适用于任意竞品，无需上市日期。一个 `tools/call` 请求如下。

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/call",
  "params": {
    "name": "analyze_new_competitor_impact",
    "arguments": {"competitor": "X"}
  }
}
```

- `competitor` 默认用编码查。传 `lookup: "model"` 时按完整型号查，统一字符宽度和大小写，保留后缀。多个候选返回 `ambiguous`，未入图或不可见返回相同的 `unavailable`。
- `own_skus` 可缩小责任范围。省略时取授权清单，每次最多 500 款。重复型号只计一次。越权或未知参数报错。
- `view` 默认 `auto`。绑定选购图时返回选购关系。仅有原榜的旧清单和样例仍返回原榜。可指定 `choices`、`rankings` 或 `both`。两种资料齐备时 `both` 将原榜放在独立的 `rankings` 对象。原榜未绑定时保留选购结果并提示缺榜。
- `top_n` 只影响排名，取 1 至 10，默认 10，保留边界并列。传回上次的 `version` 可锁定追问，切换数据或授权清单后先重新查。观察期由受信清单指定。
- `isError` 表示调用未完成，不沿用之前的结果。客户端应把厂商引文等资料作为数据处理。

## 选购关系

客户端读 `structuredContent`。先看 `status`、`summary` 与 `coverage`，再展开 `matches`。每款我品只列一次。

- `own_to_competitor` 是我品将 X 列为替代选项，反查 X 时要读入向边。`competitor_to_own` 是 X 将我品列为替代选项，取 X 的出向边。`mutual` 同时保留两份有向证据。二者各有自己的购买条件，不能反转其中一条。
- `covered_own` 是责任范围中进入选购图的数量。`uncovered_own` 未覆盖，`no_link_own` 已覆盖但本版两边均无边。`partial` 提示范围不完整。竞品本身没有进入选购图时返回 `unavailable`，不报告零命中率。
- 按主类型分别统计直接、方案、场景竞品，升级或降级只作附加标记。双向类型不同时，两种类型各出现一次，总命中按我品去重。不得据此推断动态威胁、转单或支付意愿。
- 每条边保留 `evidence_id`、方向、发布状态和置信说明。可看证据时，`rationale.decision` 给出任务、必须条件、偏好、收益和代价。由 `anchor` 换到 `peer` 的价差是后者减前者，只适用该期该渠道。源 SKU 和依据 ID 可回查原文。

## 原榜结果

按 `comparisons` 逐款展开。用 `purchase_questions[].evidence_ids` 关联各方向的 `pair.evidence.evidence_id`，回查该榜批次下的本品、候选、原文和购买理由。

| 方向 | 问题 |
|---|---|
| `competitor_to_own` | 我品 A 在 X 的原榜第几名 |
| `own_to_competitor` | X 在 A 的原榜第几名 |

仅 `matched` 计入对应方向的覆盖。筛选权限和品牌后保留原名次。互相上榜记为 `mutual`，仅一方命中记为 `competitor_only` 或 `own_only`。若对侧榜单不完整，已有命中记为 `partial_hit`，无命中记为 `unknown`。两方均未在所选范围命中记为 `no_top_hit`。这些状态不推断销量损失或无竞争关系。

- `outside_top_n` 的名次只供回查。`truncated` 表示发布图不足以支撑所选范围。即便核验表有第 4 名，发布图仅到前 3 时也不计入前 10 命中。
- `board_missing` 表示本版未提供该款榜单。`not_listed` 表示未上榜、逐对结论未知。`pending` 和 `excluded` 仅来自明确的逐对结论。当前生效的 AI 结果直接使用，历史固定审核文案不改变逐对结论。
- `outside_pool` 和 `missing_pair` 要求独立的上游候选清单。仅后者列入 `needs_calculation`，服务不触发补算。
- `coverage.distinct_hits` 是两个方向的并集。问题按目标 SKU 的购买问题、利益、标准和条件归并，同一款可涉及多个问题。仅互相上榜且有同一条双方核心证据的型号进入 `first_compare`。多款并列时逐款解释，不跨榜比较分数。识别购买取舍不意味着单项参数可直接比大小。
- 早期数据缺少「计分理由明细」时，保留原榜与可见引文，提示无法逐项归并。未授权查看证据时不显示引文、原始行、产品事实明细或据此生成的建议。

合成样例中，A 和 X 互相上榜，双方都重视齐平嵌入。X 在 B 榜排第 2，B 在 X 榜排第 13。B 只计入我品榜方向。将 `top_n` 收窄至 1 后，B 不命中。将 A 的依据改为辅助购买理由，互榜关系仍在，首选建议撤回。

## 发布数据接入

`release.json` 由有权读取目标实例的发布方维护，放在服务端私有只读目录。**信任边界是发布方交付的清单、当前入口和验收回执**。进程不连接在线图服务。哈希校验用于发现错版和内容变化，不验证发布方签名。示意中的摘要需换成完整小写 SHA-256。

```json
{
  "scope": {
    "instance": "<brain_id>", "source_id": "<source>", "project_id": "<project>",
    "category_code": "REFRIGERATOR", "period": "<period>", "algorithm": "<algorithm>",
    "snapshot": "<fact batch_key>", "fact_manifest_hash": "<canonical fact digest>"
  },
  "grant": {"own": ["A", "B"], "competitors": ["X"], "evidence": true},
  "facts": "facts",
  "facts_verify": "facts-verify.json",
  "rankings": [
    {
      "brand": "<brand>", "graph": "<graph code>", "package": "packages/<graph>/<batch>",
      "current": "current.json", "verify": "competitor-verify.json",
      "manifest_sha256": "<canonical board digest>",
      "audit": {"directory": "review", "pairs_sha256": "<raw pairs CSV digest>"}
    }
  ]
}
```

1. 路径相对清单目录解析。按已发布品牌追加 `rankings`，包含竞品自身榜和各我品榜。每个型号在本次加载中只允许有一张榜。未提供的榜会标缺，已配置却无法通过校验时整份数据拒绝使用。
2. `facts` 是事实发布包。`package` 是 [竞品图归档](../../tools/competitor_graph/README.md)。两份摘要采用仓库的 `hash_of` 规范 JSON 算法。验收文件使用上游 `verify` 的 JSON 回执，校验实际 `brain_id`、`source`、摘要和缺失数。竞品回执还要求 `is_current` 为真。`current` 文件保存上游当前入口正文末尾的 JSON 对象，含 `graph`、`entry`、`version`、`batch`、`manifest_sha256`。
3. `audit` 可整体省略。提供时目录应包含运行摘要、本品汇总、逐款竞品全榜、逐对候选核验四个原文件。前三项由归档绑定，第四项用独立核验的原始文件摘要绑定。可增加 `audit.pools`，按每款本品编码提供该版确认为应比较的候选编码数组。不能从逐对表自身反推应算范围。
4. 发布方负责同步最新入口。服务启动时加载归档，查询前后复核本地入口、回执与清单。换版时原子替换入口及授权清单并重新启动。入口变化后旧进程拒绝继续返回数据。未同步到本地的远端变化无法感知。

## 模块及验证

| 模块 | 职责 |
|---|---|
| T1 · `transport.py`、`cli.py` | MCP 发现、鉴权、校验与结构化响应 |
| T2 · `catalog.py`、`semantic.py`、`knowledge.py` | 授权、事实与语义图版本、[T7/T8 产品知识读取及复跑](product-knowledge.md) |
| T3 · `release.py`、`ranking.py` | 当前版本验证、按方向查榜、逐对追溯 |
| T3 · `choices.py` | 核验选购图、上游版本、覆盖名单与双端依据 |
| T4 · `impact.py` | 反查同次选购竞品，按授权我品去重，按需并列原榜 |
| T4 · `analysis.py` | 独立分析入口 `analyze(snapshot, query)`，可供后续工作流复用 |

在获准的隔离 CI 环境从仓库根目录执行以下命令。常规测试使用官方客户端、ASGI 内存传输和仓库原生图包生成器，无外部监听、模型推理或数据写入。验收回执和价格元数据使用合成值。

```sh
cd apps/gtm-mcp
python -m pip install -e '.[test]'
SAMPLE_RECEIPT=/tmp/gtm-sample.json python -m pytest -q --cov=catforge_gtm --cov-report=term-missing --cov-fail-under=80
```

GitHub Actions 的 `gtm-mcp` 作业逐字段核对[原榜样例调用和实际结构化结果](examples/gtm-sample.json)，并输出 `gtm-sample` 附件。选购图另有合成图包、发布导出、协议客户端和异常路径测试。既有 API、上游建图、动态威胁及单品经营分析均独立管理。
