# GTM MCP 独立服务发布

## 单款竞争画像

在已配置的工厂环境完成自动审稿，使用新目录。批次中的 `profile.json` 是该款带条件的六类判断，独立于网页，和原决策逐项对应。私有资料留在工厂。选定全部通过的批次后显式制作只读图包。

```sh
cd apps/gtm-mcp
umask 077
export PYTHONPATH="$PWD/src:$PWD"
python -m ops.sku_decision auto --release "$release" --work "$work" --target "$batch" --channel "$channel" "$sku"
python -m ops.sku_competition_graph --batch "$batch" --output "$new_graph_dir"
```

多个互不重复的批次可重复传 `--batch`。同一项目、品类、SKU、渠道只能选择一份定稿。缺少 project_id 的早期回放须另传 `--scopes`，按品类代码提供已授权的 scope（project_id、category_code）、v1（version、graph、board）和八周 weeks。没有对应版本不得补填。校验凭单、最后审稿结论、正文、成交、引用、比较对象及画像一致后，生成 index.json 和按摘要命名的只读文件。

经发布审核后，运行时只分发新图包。将输出的绝对路径与摘要配置为 `CATFORGE_COMPETITION_INDEX` 和 `CATFORGE_COMPETITION_INDEX_SHA256`。摘要从可信发布记录取得。更换版本须同时更新二者，回退时恢复上一次配对。未配置时原有能力可独立使用。运行时核对项目、品类、图谱、榜单、授权对象、交易版本和八周日历。更换竞品组须在工厂重算并明确选定发布批次，禁止叠加不同范围。未通过、注入测试模型、范围冲突或摘要不符的批次不发布。不得将原句、私有审批材料或模型输入复制到服务。

[查询与字段](../public-api.md#单款竞争画像) · [六类判断与专家分工](../../../docs/expert-qa/sku-competition-knowledge.md)

## 单款竞品业务报告

在工厂已授权的图谱环境按比较组准备，使用与服务相同的 release.json、品类包及授权配置。请求文件是同一品类的 JSON 数组，每项为 public-api.md 的 sku_report 请求，使用已解析编码并省略分析锁。以独立目录、受限权限运行。真实材料、引用、模型记录与分析包不得入仓。

```sh
cd apps/gtm-mcp
umask 077
export PYTHONPATH="$PWD/src:$PWD:$PWD/../../tools/sku_profiles"
python -m ops.sku_business_batch generate "$release" "$queries" "$work" --model "$model" --jobs 3
```

generate 使用现有工厂模型客户端和已配置凭据。每组两次独立选择，另行核对跨款对应、建议和范围。按单款检查配套商品，原文必须匹配，范围结果按输入复用。工厂按产品代号提供购买理由、厂家原句、已核参数、适用条件、操作及双向回应依据。成交均价、销量、原榜名次和客户标识不进入审阅请求。程序限制主次、双边证据、对应机型及操作建议。手动复核主要差异与反例后才能另行发布。

新版 prepare 生成含 `context` 的输入。sku_plan 会在独立选题、对照、范围复核后由 sku_editor 综合审阅定位、专题及产品行动。程序按匿名机型和购买理由核对双方的连续引文，拒绝无对照、越界机型、无依据数字和危险演示。离线保留 notes.json、editor.json 和 result.json。新包绑定产品比较摘要，参数、条件或比较发生变化时要重新准备。同一渠道成交周变化只重算经营判断。没有 context 的历史输入沿用 v2 路径。

模型引用原句只能证明出处。仍需逐项检验结论是否得到引文支持、是否漏掉更有力的反例、同一场景是否适用以及行动能否改变产品投入。检查时分开记录原图、模型生成和报告渲染的影响。验收样本的预判与模型输入目录分开，禁止将专家预判交给生成程序。

### 离线业务综合与独立导出

`sku_panel` 根据双边证据准备专题和组合选项，`sku_challenge` 按对手检查替代条件。重新审查整体否决的购买问题时仍须两次初读均选中且原句有效。登记与宣传冲突的选配内容由 `sku_scope_guard` 和 `quarantine` 限制。检查程序 `sku_business_batch.replay_one` 逐条比对引文、摘要及审阅版本。

原模型工厂与渠道业务综合可以分开回放。后者使用已获准读取成交材料的独立本地会话。每个请求在 reports 和 inputs 中使用相同的 JSON 文件名，输入目录仅含待审请求。资料包含真实销售和产品信息，不得发送给外部生成服务。模型依照 [通用业务规范](sku_desk.md) 逐份读取 tasks，每个任务仅交同名的结构化 JSON 到 responses。不能向生成会话提供评分、参考报告或业务预判。

```sh
python -m ops.sku_desk "$reports" "$inputs" "$tasks"
python -m ops.sku_bind_desk "$bundle" "$responses" "$tasks" "$reports" "$inputs" "$reviewed" --model "$reviewer"
```

每章的 `summaries` 只概括本章对比共同说明的业务问题，不能照搬第一条明细或用行动建议代替。新任务八章都须提交独立小结及本章依据行号。旧审阅包可以回放，缺少独立小结时按整表呈现。导出旧 JSON 时仅在首段与所存首项完全吻合、后续明细一致时还原首行。独立追加的榜外对照行保留。

业务任务同时给出固定样本的两期总量、入选补充机型的逐周量价和授权范围内的厂家原句。补充观察用 X 编号，不能混入指定榜单。先比较同条件的用户选择，再决定是否建议跟价。生成任务与绑定结果必须采用同一版本的完整回放及其补充清单。

两条命令均可附加同一个 `--images "$approved"`。已复核目录按请求文件名提供清单，键为产品代号加 `.I` 和原图编号。值含 `sku/name/mpc_id/image_id/period/sha256/observation/limit`。图片原件按 `<image_id>.jpg` 存放。取得清单前须从厂家原表和附件表按型号、资料行、资料期及图片归属核对，逐张目视复核，保留版本说明和适用限制。OCR 用于定位。不能用其他资料期的规格回填历史成交。原图必须在授权环境中留存。程序复算文件摘要、同款归属和任务内容，图片不能替代组合所需的购买理由原句。未提供补充资料时沿用原流程。

仅在独立回放进程指定新包路径和命令返回的 SHA-256，沿用下文 replay 流程。核对 `business.desk` 与送审的原始依据、正文和渠道。不得覆盖历史包。结构回放不能替代业务评分。要从完整 MCP 回执导出独立网页，执行 `python -m ops.export_sku_html "$full_json" "$html"`。目标为已有目录时，使用 `python -m ops.export_sku_html "$full_json" "$output_dir" --category-label "$category_label"`，文件名包含主品品牌、品类和完整型号。文件名里的型号斜杠改用全角斜杠，正文保留原型号。仍支持指定 HTML 文件路径。导出端只给原句分段，不改写结论。

### 单款竞品自动生成与审稿

`sku-manager-v2` 在工厂私有目录运行。使用已获准处理这些资料的 Codex CLI 会话，需事先装好并完成登录。每次推理都使用独立临时目录、只读沙箱、禁用网页搜索和子代理，不读用户配置和历史记忆。命令行在本机运行，推理由已授权账户的模型服务执行。未获准将产品和成交资料用于该服务的环境不得运行此入口。客户运行时继续使用原 MCP，不携带这些脚本、审稿意见和缓存。

单款使用时，运营人员可为每个授权范围配置一个独立私有目录，通过 `CATFORGE_SKU_REPORT_HOME` 指定。在该目录的 `manager.json` 写入例如 `{"release":"inputs/release.json","labels":"labels.json"}` 或 `{"source":"inputs/full","specs":"inputs/specs","claims":"inputs/claims","labels":"labels.json"}`，也可限定 `category` 和 `channel`。路径相对该目录解析。设置好 Python 运行目录后只需运行 `python -m ops.sku_decision auto "$sku"`。该命令和 `python -m ops.sku_manager "$sku"` 共用同一入口。私有缓存保存在 `work`，每批输出到 `reports` 下的新目录。显式指定数据入口时不读取这个配置。

批量作业配置好品类资产、渠道和权限后，在 `apps/gtm-mcp` 运行下列任一入口。参数可传一个或多个已授权的本款 SKU 编码或完整型号。目录可由工厂作业统一配置，产品经理只需给出本款。

```sh
umask 077
export PYTHONPATH="$PWD/src:$PWD"
python -m ops.sku_manager --release "$release" --work "$private_cache" --target "$new_folder" "$sku"
# 已有同版 MCP 完整回执时，按目录中的本款直接重放
python -m ops.sku_manager --source "$full_reports" --work "$private_cache" --target "$new_folder" "$sku"
```

- `--release` 使用现有品类包和授权跟踪榜取竞品，沿用单品专家分析。未指定渠道时取最近八周本款有量额记录周数最多的渠道。缺少唯一匹配时用 `--category`、`--channel` 限定。`--source` 仅接受 `view=sku_report`、`detail=full` 的同版完整回放，沿用该组已确定的对手与周次。两个入口均不要求预先撰写报告正文。
- `--labels` 可提供品类编码到中文名的 JSON 字典。直接读取品类包时同步读取厂家原句。回放时可通过 `--claims` 指定同名的原句档案，内容为 `identity`、`category_code`、`claims` 和可选 `context`，使用 `sku_brief.materials` 和 `inputs` 的同组输出，禁止混用资料期或比较组。`--specs` 可提供已经过复核的同版图片观察记录，仅含 `binding` 和 `images`，回放时按原回执同名读取，直接取数时按分析编号命名。校验业务身份、比较组、机型及绑定后使用。不得混入标准答案、历史正文和业务验收材料。
- 程序按用户问题和实际成交选主对手、核心卖点与反例，独立生成六章，逐行核对依据、适用范围、成对引用与卖点分类。业务审稿检查结论，终审检查家庭选择、对手优先级、投入顺序及反向成交事实。退回时仅修改受影响的判断和明细，再复审整稿。连续退回时同时复核前次意见和排版时补入的量价表。交付前回看未被引用的原句和规格，按实际使用过程修订，独立复审。检查组合少一个条件时的独立价值、反向限制、基本效果与改款优先级。发生实质变化后必须再次签审。若修改涉及主推、组合、补强或行动，回读改动前后的取舍，检查共同能力重复计价、条件互相抵消，以及改写后丢失的应用场景。交付前再检查双方都能完成基本任务时还有什么区别、连续使用或共用资源时谁需要让步，以及哪些成交变化能提前发出预警。对照各项失单风险，检查家庭优先级、补强方向和行动是否承接。最后独立审读首屏、小结和高价值卖点名称，防止摘录后把有条件的体验写成保证。更新后须重新签审。事实不充分时仅写有依据的产品比较，不造交易数据。
- `--jobs` 默认 1，每份默认最多退回 16 次，可用 `--max-revisions` 设置上限。连续退回达到上限、调用重试失败或修订仍无效的机型不出正式报告，批次返回非零。逐款状态见新目录的 `batch.json`。每份通过后原子写出独立 HTML、结构化报告、决策明细、依据、审稿记录和凭单。仅 HTML 面向产品经理。保留私有工作目录，失败时更换输出目录并复用同一工作目录。只有请求和结构完全一致、回答摘要校验通过的步骤才可复用。新一轮独立模型验证使用新工作目录。

专题若含笼统的加价或省钱前提，程序会核对引用对手的成交范围及价格方向。价格条件不一致时改问具体使用取舍。将缺货、曝光或权益变化当作已证实原因的表述，也要返回核实和复审。

批次结束后，可以通过 `--feedback 意见.json` 接受独立业务复核，常规单款作业不需要这个参数。文件是按 SKU 编码索引的对象，每款提供 `source`（首轮 `receipt.json` 中的 `source`）、`decision`（首轮 `report.json` 中的 `measures.response`）和 `issues`（具体质疑的字符串数组）。仅提交有异议的机型，复用相同来源、工作目录和审稿配置，指定新输出目录。程序要求意见对应原数据和已签审的原稿，将意见交回模型逐项核实，新的引用只能来自原有同款事实。复审将原稿摘要与意见摘要记入新凭单。版本不一致或问题未解决时不交付。新增的外部意见不计入首次独立生成的能力。

### 单款竞品六章决策报告

`sku-decision-v1` 复用完整 MCP 回放中的已审业务明细。前提是同一版专家成果内已有 desk、独立小结、来源映射和主品成交。以下输入均在授权的工厂私有目录内。禁止把认可稿、验收规则、样例结论放进任务目录。

```sh
umask 077
export PYTHONPATH="$PWD/src:$PWD"
python -m ops.sku_decision prepare "$full_reports" "$tasks"
# 已授权的独立本地模型会话按 sku_decision.md 逐份生成同名 JSON，放入 responses。
python -m ops.sku_decision generate "$full_reports" "$target" --responses "$responses" --model "$reviewer" --labels "$labels"
```

`--labels` 可选，内容为品类编码到展示名称的 JSON 对象。生成器不调用外部服务，不会把历史样例移作新款答复。新的比较组或证据变化需要重做对应业务分析。已有同版模型结果时可直接运行 generate。每批使用空的新路径。输出包含独立网页 html、结构化六章 analysis、版本及摘要 receipt.json。单份导出可使用 `python -m ops.export_sku_html "$full_json" "$output_dir" --decision "$response" --category-label "$category_label"`。不传决策结果时仍能导出原有八章。

核对每项依据时，按同名响应及 evidence 找到任务行号，再由 sources 和完整回放查询原有引文、规格及成交。版本或引用不符须退回纠正。检查未被宣传的能力、互斥方案和体验差异时，仍须审查句意和适用条件。数字出现在资料中不等于与该型号有关。未获准的材料不得出域，模型回答、验收对照、原图和真实报告不得入仓。

中断时可复用已完成的 prepare 输出和模型缓存。分步运行允许逐阶段验收。

```sh
python -m ops.sku_business_batch prepare "$release" "$queries" "$inputs"
python -m ops.sku_plan "$inputs" "$analysis" "$model"
export CATFORGE_SKU_BRIEFS="$analysis/bundle.json"
export CATFORGE_SKU_BRIEFS_SHA256="$(sha256sum "$CATFORGE_SKU_BRIEFS" | cut -d' ' -f1)"
python -m ops.sku_business_batch replay "$release" "$queries" "$reports"
```

准备及回放要求输出目录尚不存在。回放走真实 1.3 简报和展开流程，逐条复核原句、量价与重复执行。授权白名单、图版、购买理由或选品变更后重新准备。成交周更新但产品依据未变时可复用产品判断。只有服务端受控文件和固定摘要同时匹配才启用。未配置时不调用模型，不把基础对照标为完整专家报告。工厂生成不会切换服务或修改图谱。回退时恢复上版包和摘要。

该服务与样例工作台、图谱发布程序分别安装。单个进程绑定一个服务身份和一组独立核验的品类，每个品类各有只读授权清单。客户端只能进一步缩小范围。服务始终只监听 127.0.0.1。跨机接入可使用受控的本地端口转发，凭据通过已有的私密通道管理，不写入 Git、命令参数或回执。

## 独立开发令牌

正式凭据仍由 systemd 的 `LoadCredential` 提供。服务可另设一枚限时开发令牌，两个身份共享当前只读清单和工具，使用不同的 MCP 会话池。数据授权随正式服务同步变化。开发令牌不授予写入、管理或登录服务器的权限。

服务单元的 `CATFORGE_GTM_DEVELOPER_GRANT` 指向可选的授权文件，路径放在发布目录之外。管理员用安全随机源生成 32 字节，按 URL 安全的 Base64 无填充编码，加前缀 `gtm_dev_`。仅通过私密渠道交付原值。客户端使用相同的 Bearer 头，不需要额外参数。

授权文件为 JSON 对象，只含 `token_sha256`（含前缀、无换行的完整令牌的 SHA-256 小写十六进制摘要）和 `expires_at`（含时区的 ISO 8601 截止时间）。目录和文件由 root 所有，服务组只读。管理员在同目录写临时文件并原子替换，禁止将原值写入授权文件。续期只变更截止时间，轮换时同时更换摘要。移除授权文件即可撤销。

每个新 HTTP 请求检查开发授权，包括已有会话的请求和兼容路径。没有配置、文件不可读、记录无效、令牌不符或达到截止时间时，开发请求返回 401，正式凭据继续有效。撤销不主动中断已接收的请求。首次部署该功能需更新服务单元并重新加载 systemd，之后变更授权文件无需重启。发布核验须验证两种凭据分别建连、跨身份会话不可用、开发失效后正式调用仍可用。

## 同一入口发布多个品类

在主品类计划中按需加入 `additional_categories` 数组，每项都是同一项目和来源下的独立发布计划。每个品类须自带获准的名单摘要、实例、选购图索引、正式周表回执与证据许可。导出核对每个实例的当前版本，根清单固定各子清单的摘要。任一品类验证失败即停止整包切换。主品类保留原先的目录结构，旧版单品类计划仍可用。

当正式分析名单确实没有本品时，才可在该子计划指定 `monitor_only: true`，仅允许查授权机型和分渠道周量价。仍须有非空竞品授权。不指定时继续拒绝签发无本品的分析授权。部署探测在原有检查外逐品类校验目录、版本和查询。回退使用上一份完整服务包。

新清单 `pool.scope_rule=own_or_in_pool` 保留本品与价格监控成员的并集，常规授权仍取上游名单交集。对未进入上游事实图、已有正式厂家证据的监控池外本品，发布计划可逐品类通过 `supplemental_own` 显式列出获准的 SKU 编码。只有同批已核实且标记为 `manufacturer_only` 的本品可补充。保留厂家的原始行号、资料期和证据，不授予选购关系。上游正式收录后应移除该项并重新核验。回退时同步恢复此前的发布计划。

## 首次安装

适用于使用 systemd、GNU 工具和 CatForge 图谱发布目录的 Linux 主机。安装包只取 CI 验证过的冻结提交。提交中的测试包括临时回环端口、独立 Python 进程、官方 SDK 的完整握手与真实请求。

1. 创建专用系统用户和组 `catforge-gtm-mcp`，禁止交互登录，无图谱或 Docker 权限。在 `/srv/catforge-gtm-mcp` 下准备 `runtime/py`、`releases` 和 `bundles`。基础目录及后两者允许图谱发布用户穿越，禁止写入。运行环境按本项目 `pyproject.toml` 安装依赖，并用 pip check 核验。发布后代码和运行时由 root 持有，服务用户无写权限。
2. 从 `git archive "$SHA":apps/gtm-mcp src ops pyproject.toml` 解包到 `releases/$SHA`，把完整提交写入同目录的 `SOURCE_COMMIT`。不将其他项目、代码仓库或密钥打包。
3. 在 `/etc/catforge-gtm-mcp` 中准备以下三个文件。该目录由 root 持有，图谱发布用户组可穿越，服务账号不可读。使用 `systemd-analyze verify` 检查服务单元。将 `catforge-gtm-mcp.service` 安装在 `/etc/systemd/system/`，运行 `systemctl daemon-reload`。
4. 按下一节发布。成功后执行 `systemctl enable catforge-gtm-mcp`。由管理员用 `systemctl show catforge-gtm-mcp -p ActiveState -p MainPID` 和 `ss -lnt 'sport = :8765'` 确认独立服务及回环地址。

| 文件 | 内容及权限 |
| --- | --- |
| token | 高熵独立凭据，root 0600，systemd 通过 LoadCredential 传入，客户端和服务端不输出原值 |
| probe-model | 已授权的一个完整竞品型号，用于发布探测，root 0600 |
| source.json | 由管理员固定以下字段，root 持有，图谱发布者只读，0640 |

```json
{
  "index": "<已发布选购图的 acceptance-report.json 绝对路径>",
  "brain": "<该品类的图谱目标配置目录>",
  "category": "REFRIGERATOR",
  "project": "catforge",
  "instance": "<明确登记的实例 ID>",
  "source": "default",
  "scope_sha256": "<获准 excel-scope.json 的原始字节 SHA-256>",
  "board_receipts": [],
  "evidence": true
}
```

`board_receipts` 可列出同实例、同批次、同算法的各品牌正式核验回执绝对路径。空数组仍可提供选购关系。按已核准名单中的 anchors 与 candidates 固定我品和竞品。责任范围变化须核实新名单并更新摘要。配置、结果及实际型号留在授权环境。

## 同步、验证与回退

正式激活三工具时，管理员在 source.json 增加 `metric_release`（对应品类的 verified.json 路径）和 `metric_release_sha256`（该文件所指正式回执的字节摘要）。发布前核实本期窗口、身份、名单和审批范围。导出读取 publication.metrics 的 manifest、roster 与 weekly，核验回执、哈希及实际角色和完整型号，仅复制授权成交事实。周成交整窗替代选购图中的旧周表，不拼接、不重复判重、不用旧销量填空。新版本通过显式发布同步。每次发布用 `--verify-weekly` 交叉验证三个入口，探针应命中有同周同渠道成交的授权机型。旧服务回退仍使用原客户端。

产品返回的 weekly_edition 记录周图版本、业务周、原始输入和发布文件摘要，provenance.weekly_version 用于定位周证据。scope.snapshot 仍标识产品资料与选购关系所用的事实版本。结构化 own/other.retail.totals 和 channels 的 growth_rate 是带两位小数的百分数，正增长 40% 返回字符串 `40.00`。按相邻 ISO 周的销量差除以前周销量乘 100，四舍五入。前周为零、断周、当前或前周缺量时返回 null。change_units 保留可算的增减台数。跨渠道按完整渠道合计计算，双品只在同周同渠道列出差值。

T7 与 T8 直接复用事实图中已授权型号的周成交。发布计划可在 `knowledge` 中按域列出 `package` 目录与 `verify` 回执路径，`field_dictionary` 指定配套字典。清单中的每个语义包都须匹配选购图上游的同版本入口。未绑定时返回证据缺口。只传一份旧事实图不会自动补齐半年数据。

可选的 `observations` 文件及 `observations_sha256` 由发布方在可信计划中一起绑定。补充包包含同一 ProductScope、各来源 `windows` 的 start 和 end，以及可选的 weekly、revisions、reviews、selections。周窗口按 ISO 周一判定，跨年时纳入真实周一。周记录以型号、渠道、周唯一，不能重复包含事实图已载周。其余窗口按厂家资料日期、原评或决策日期判定。字段定义可用 `Observations.model_json_schema()` 查看。只接收已获准、有引文依据的脱敏资料。每个取舍事件只收一条经核的双款比较，选择引文应只指向被选型号，同时同权益报价须有可核依据。服务不采集原评，不推断缺失的购买事件。

```sh
base=/srv/catforge-gtm-mcp
"$base/releases/$SHA/ops/activate" "$SHA"
```

每次图谱版本、授权或代码变化后执行一次。以图谱发布账号运行导出，读发布索引、图版本入口及上游指针，复制必要的事实和关系文件，再次核对入口。这个同步是显式发布步骤，服务不轮询远端。新批次切换后应同步更新 source.json 指向的新索引和正式回执。未同步前服务只能返回上一次加载的版本。

发布过程加锁、使用独立目录并先以只读账号加载与核验。出错时不切换入口。通过后原子替换 active 链接、重启独立进程并实际执行 SDK 探测。探测失败切回上一个活动版本，首次安装失败则停止服务。旧目录保留用于回退。回退前核对该版本授权仍然有效，再运行 `"$base/active/app/ops/activate" rollback`。如须立即撤销访问，停止服务、撤销客户端授权并轮换凭据，不能依赖数据回退。

已审批的补充本品选购图使用 `own_choices` 和 `own_choices_sha256` 绑定当前增量清单及文件摘要。所有品类绑定同一批次，导出时只复制对应品类获批的关系。服务须验证原选购名单、周成交版本和两端权限。更新任一依赖时先核验增量，过期版本不得混用。旧版计划省略这两项时仅加载原有关系。回退同时恢复原计划、图谱入口和服务版本。

## 客户端接入

配置一个 Streamable HTTP 地址 `/mcp/gtm` 即可同时使用报告、预设问答与可选的客户端采样。通过 HTTPS 网关接入时，核对 DNS、证书、Host、Origin 和回源端口，再使用客户端凭据。网关应保留路径、Authorization、Mcp-Session-Id、MCP-Protocol-Version 及响应会话头，支持 POST、GET、DELETE 和 SSE，关闭响应缓冲及缓存。不要记录令牌或会话标识。兼容旧路径时直接转发原请求，避免重定向。

升级原无状态调用方时，使用 SDK 完成初始化并复用会话。若调用方手写 HTTP 请求，需接收 `application/json` 和 `text/event-stream`，并携带服务返回的会话标识。发布探针验证会话建立、鉴权与分析结果。会话采样和规则回退的调用步骤见[接口说明](../README.md)。

官方 Python MCP SDK 使用 Streamable HTTP，连接 `http://127.0.0.1:8765/mcp/gtm`。使用已获授权的客户端凭据，可通过 `CATFORGE_GTM_TOKEN` 或 systemd 的 `gtm-token` 凭据注入。命令只向标准输出写 JSON，写文件时先设 `umask 077`。

```sh
python3 ops/client.py "$FULL_MODEL" --verify
python3 ops/client.py "$SKU" --lookup sku --view both
python3 ops/client.py "$COMPETITOR_MODEL" --report
python3 ops/client.py --own "$OWN_MODEL" --report
python3 ops/client.py --own "$OWN_MODEL" "$COMPETITOR_MODEL" --channel "$CHANNEL" --report
```

默认调用检查工具发现和结构化结果。用 `--report` 直接查看中文简报和问题答案。`--verify` 还核对未认证与错误凭据拒绝、型号和编码一致、版本锁定、越权、未知型号和命中后的单款收窄。客户程序可直接读取 `structuredContent`。选购方向、覆盖和原榜含义见[接口说明](../README.md)。完整 SDK 结果包含授权数据，不上传公开 CI 或 GitHub。
