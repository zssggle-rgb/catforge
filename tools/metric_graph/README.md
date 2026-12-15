# 周成交指标与工具引用图

首批用冰箱验证机型名单、配置身份和周成交。目录位于 [catalog.json](../../configs/metric-graph/catalog.json)。7 套品类配置用于定位来源。只有本次冻结输入中可核实的数据才参与建图，其他来源区分目录登记和待补证据。本包为候选审阅结果，不切换当前业务入口。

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
