# 周成交隔离重放

## 适用范围

冻结已验收的整图、机型池、原文、归属、规则和判读。以在用专家图为起点，对照同一年度连续增加一周的两条路径。两条路径复用已有算法，分别执行周汇总，独立生成结果文件。禁止外部模型判读，缺证据继续待核。产物标为 `publishable=false`。没有注册、审批、定时触发或切换命令。

第一步核对所有品类，保留每款待核原因、授权、专家图覆盖和资料指纹。新增标签、已有参数、授权差异和首次画像分别列出。核对结果不能代替资料复核。第二步一次只计算一个指定品类。

## 准备输入

使用读取端实际装载的清单路径和摘要。若有多个读取端，先在各端核对，结束后再核对一次。程序校验指定文件，无法自行判断运行中服务是否改指另一份清单。仅在获准的隔离工作区执行，生产目录只读，输出目录私有，关闭外部网络。复用现有建图和服务 Python 环境。路径与摘要由现场生成，原始资料、私有清单和目录名不进仓库。

输入 JSON 各文件引用均为 `{"path": "<绝对路径>", "sha256": "<文件 SHA-256>"}`。按以下字段组成清单，再从独立来源固定整个清单的 SHA-256。

| 字段 | 依据 |
| --- | --- |
| category_code | 指定目标品类 |
| registry | 当前读取服务的品类装载清单 |
| checkpoint | 同批正式刷新检查点 |
| result、reports | 已完成的 profiles 作业回执及其 reports.json。当前仅支持正式版本未变更且有逐品类底稿的批次 |
| categories | 以全部已装载品类编码为键。每项的 metric 指向经核验的周指标证书，release 指向该品类对应的服务发布文件，后者同目录包含 metric-weekly.json |
| proof | 指定品类在用专家包对应的整图验收回执。工厂源文件和全部上游固定版本须可读 |

## 执行

在仓库根目录运行。设置 `PY` 为建图解释器、`READER` 为带有该版 MCP 依赖的解释器、`QA` 为新建的隔离目录、`PLAN` 与 `PIN` 为输入文件及摘要。按现场配置追加已安装库路径。`INC_SHA` 和 `FULL_SHA` 取两次重放打印的回执摘要，`VERIFY_SHA` 取对照程序打印的摘要。读回示例的两个机型参数分别取本品和已授权对手编码。

```sh
umask 077
export PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH=".:tools/category_pipeline:tools/sku_profiles:tools/category_research:apps/gtm-mcp/src:apps/gtm-mcp/ops:${PYTHONPATH:-}"
D=tools/category_pipeline
"$PY" "$D/weekly_inputs.py" "$PLAN" "$PIN" "$QA/phase1.json"
"$PY" "$D/weekly_replay.py" "$PLAN" "$PIN" incremental "$QA/incremental"
"$PY" "$D/weekly_replay.py" "$PLAN" "$PIN" full "$QA/rebuild"
"$PY" "$D/weekly_check.py" "$PLAN" "$PIN" "$QA/incremental" "$INC_SHA" "$QA/rebuild" "$FULL_SHA" "$QA/verified"
"$READER" "$D/weekly_reader.py" "$PLAN" "$PIN" "$QA/verified/comparison.json" "$VERIFY_SHA" "$QA/incremental" "$QA/rebuild" "$OWN" "$PEER"
```

## 核对结果

- 当前完整窗口相同仅代表周序列相同。追加前还会复现基线的市场、战场和竞品，逐项核对身份和旧周事实。重复键、补录、修订、撤回、跨年、缺渠道、授权异动和基线不符时阻断。重跑使用新目录。
- 增量读取完整证书和冻结提取文件以校验范围，复用原周事实，仅汇总新周。全量从原始明细和 SQL 对账行汇总全部周。两条路径均按完整品类重算依赖市场、相对排名和反向关系的图层。共用计算规则，无法排除规则本身的系统性错误。
- `legacy` 和 `legacy_fields` 单独保留原证据口径下换周的对照。`old_scoped` 为原周按现行证据边界计算的主榜。仅现行证据检查通过的结果进入后续比较、角色、差异、价值依据、新兴趋势和专家快照。旧判读只能在内容与证据仍适用时沿用。
- `receipt.json` 记录每条路径的输入、程序指纹、统计和产物摘要。`verified/comparison.json` 保存两路回执、整图验收、进出榜、名次、反查核对和价格窗口变化。两路可比文件要求逐字节一致。汇总台账覆盖期不同，逐项比对新增周。
- 读回命令在临时目录组装仅供本进程使用的文件，调用服务原有装载与研究函数。核对完整主榜、市场分母与近期量额，抽查单品量价、双向竞品、双品比较及产品定义。输出仅包括核验数据和回答摘要。未覆盖公网传输、飞书或生产审批。
