# 奥维 A 的 GBrain 品类图谱发布

## 范围

毕昇管理建图程序、配套配置和规则的 Git 版本。旧后台 Docker 镜像、旧小奥指令、GTM 样例及现有静态站点均不进入这个包。现场的 GBrain 实例、当前图谱、API 凭据、部署 JSON、批次目录和 OpenClaw 工作区由现场保管。

| 事项 | 负责人和入口 | 成功依据 |
| --- | --- | --- |
| 候选程序 | 毕昇的配对开发机和测试机，使用 [.forgemind/qa.json](../.forgemind/qa.json) | 只在测试用户的 `~/.local/share/catforge-graph-qa` 进行安装与启动检查，探测返回实际 SHA |
| 正式程序 | 负责人在毕昇选择 main 冻结提交，使用 [.forgemind/release.json](../.forgemind/release.json) | 当前链接、启动器、实际文件摘要、Git 树和提交一致，启动帮助可用 |
| 业务数据 | OpenClaw 通过现场 `deploy/run-category` 和已登记部署配置运行[共用流水线](../tools/category_pipeline/README.md) | 各阶段复核、目标脑读回和独立 `acceptance-report.json`，按批次验收 |
| 后续页面 | 页面服务通过约定的只读接口读取已验收的当前图 | 区分实例、品类、项目、批次和图版本，保留来源与证据，单独验收页面和业务数据 |

管理页显示的站点地址只作访问导航。既有站点 HTTPS 探测只说明网络或旧站可用。图谱版本以原生 probe 为准。新页面的接口和上线范围另行确定。

## 图谱变更如何生效

程序发布只切换代码。每一类业务图的修改需要另行核对输入、品类、实例、上游版本和业务确认，生成不可变版本包，验证原生关系并切换对应入口，最后独立回读。事实按快照验收。行业、解析卖点、通用卖点、客群、场景、任务、关注点、战场和品牌榜通过 `graph_stage` 统一核对发布及回读的实例、来源、版本、当前入口和缺失数。已有阶段保留各自的业务检查。新增图可复用 `graph_delivery` 分阶段写入和核验多个实例，提供该类图的业务复核和查询。

全池选购竞品参见[选购图发布说明](../tools/category_pipeline/README.md#发布已确认的选购竞品)。新图和原排名都有自己的当前入口。后续数据更新要用新批次重新验证受影响的下游，不能用旧报告代替线上查询。仅更新数据时可直接使用已部署的兼容程序。

## 接入及预检

毕昇项目登记中保留已核验的主机、专用部署身份、主机公钥、执行机和 main 分支。目标目录填图谱服务用户主目录下的 `deploy` 绝对路径。清空旧的 Compose 文件和应用脚本覆盖，保存后核对正式入口为 `scripts/release/deploy`、`scripts/release/probe`。检查配对 QA 使用 `qa-deploy` 和 `qa-probe`，避免旧的已安装热更新脚本覆盖仓库入口。

部署账号 `deploy` 通过非交互 sudo 以现有图谱账号 `catforge-graph-test` 运行，保留该账号的主目录和独立 Python 运行环境。发布程序不加载模型密钥、不访问业务数据库、不发起建脑或建图。站点预置的 `deploy/run-category --version` 须回读当前提交。执行机 Git 对象库应包含当前和候选提交。

毕昇传入 `FM_RELEASE_WORKSPACE`、`FM_RELEASE_SHA`、`FM_RELEASE_TARGET`、`FM_RELEASE_KEY` 和 `FM_RELEASE_KNOWN_HOSTS`。仅在已配置相同变量的执行环境中，以下入口可单独用于只读核查。

```sh
scripts/release/preflight
scripts/release/probe
```

预检会对照候选提交计算包摘要，`matches` 表示实际提交与候选提交是否一致。内容摘要相同的两个提交仍保留各自的 SHA。探测回传 `healthy`、`deploy_sha`、`source_tree` 和 `graph_sha256`。首次 QA 没有程序时返回未就绪。预览不触发部署。

## 仅在正式发布获准后

1. 确认候选 CI、配对 QA 和本次影响的品类检查。选择冻结提交，核对毕昇预览中的执行机、目标和 SHA。正式确认由负责人操作。
2. 程序从 Git 对象生成包，核对目标身份、当前程序和工作副本的提交，在独占锁内校验新目录。完整版本落在 `deploy/graph-versions/<SHA>`，同提交不覆盖。此前的 `deploy/releases/<SHA>` 原地保留。
3. 通过原子替换 `deploy/current` 切换程序。已启动的批次继续使用启动时解析的版本。不得改写已有批次和已冻结的计划。切换后探测失败会恢复旧链接。成功回执位于 `deploy/graph-history`，记录新旧版本、摘要和时间。
4. 若执行机断线，先回读 probe、当前链接及回执。若需人工退回上一套代码，由负责人核准后使用当前受信工具路径，将 `FM_RELEASE_WORKSPACE` 和 `FM_RELEASE_SHA` 指向上一提交的检出目录及完整 SHA，执行 `scripts/release/rollback --from-sha <当前完整SHA>`，再执行 probe。回滚会校验前后版本和摘要。图谱数据回退应按对应实例与批次另行审批。

## OpenClaw 自主分步调度

图谱网关的普通会话可以读写批次文件。命令任务由网关负责人登记。需要会话根据回执选择后续动作时，使用[调度脚本](../scripts/release/graph_session.py)。它独立于品类发布包，不修改全局工具权限或当前程序链接。

1. 负责人审核本批可执行的 Python 脚本、输入范围、目标、依赖和退出码。把调度器放在受信位置，创建本批专用的空回执目录，限制为服务账号可访问。清单和命令行均不得包含密钥。
2. 为清单填入实际绝对路径、会话键和脚本文件的 SHA-256。脚本以批次目录为工作目录，经当前解释器的 `-I -B -` 从标准输入运行，不能依赖 `__file__`。摘要只固定脚本本身，引用的代码、配置和版本仍须由脚本核对。以下为两个只读动作的清单模板。

```json
{
  "batch": "example",
  "session": "agent:main:graph-example",
  "gateway": "/path/to/openclaw",
  "receipts": "/path/to/batch/receipts",
  "goal": "先核对范围，通过后抽查名单。记录实际覆盖与缺口。",
  "actions": {
    "scope": {
      "script": "/path/to/check.py", "sha256": "<check.py SHA-256>",
      "args": ["--scope"], "requires": [], "uses": 1, "timeout": 300
    },
    "sample": {
      "script": "/path/to/check.py", "sha256": "<check.py SHA-256>",
      "args": ["--sample"], "requires": ["scope"], "uses": 1, "timeout": 900
    }
  }
}
```

3. 核实清单内容并计算其文件 SHA-256。用网关的一次性命令任务登记以下参数，工作目录设为本批目录，关闭外部投递。外层超时应覆盖各动作的运行时间和每轮决策时间，含最后一次结束决策，每轮最多 660 秒。

```sh
python3 -I -B /path/to/graph_session.py /path/to/registry.json "$REGISTRY_SHA256"
```

会话每轮只能选择一次已登记且前置动作最近成功的动作，或选择 `stop`。动作最多 32 项，每项允许 1 到 3 次，每次上限 86400 秒。只有可安全重试的动作才能多次开放。脚本超时会终止该进程组并记 124。摘要失配、非法选择或网关异常会中止任务。

查看回执目录下的 `session.json`、动作日志和业务验收报告。停止时未执行动作或有动作最后一次失败，调度器退出 2。退出 0 仅表示已选动作最终均成功，仍需按清单核实是否漏选，并检查实际发布版本、双向读回和质量门槛。中断后先核对已产生的效果，再用新回执目录登记剩余动作，避免重复发布。

## 维护

新增建图模块时同步核对 [发布范围](../scripts/release/receiver.py) 和启动依赖。CI 在临时目录验证旧版过渡、重复发布、异常恢复、回滚、内容篡改及 QA 隔离。所有测试都应避开正式目标。
