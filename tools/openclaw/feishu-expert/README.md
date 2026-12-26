# 小奥的飞书专家卡片

面向 [#152](https://github.com/zssggle-rgb/catforge/issues/152) 的六个既有专家问题。复用[六个 Skill、四个 MCP 工具及其视图](../../../docs/expert-qa/wave1-business.md)。入口保留原飞书可见范围，私聊直接提问，群内按小奥现有规则 @ 机器人。群内结果对本群成员可见。

## 经营问题裁决的启用与回退

仅在内部多品类 MCP 设置 `CATFORGE_WORKER_COHORTS=1`。诊断结果在私有元数据中附带同版、同授权的比较范围。公网服务保持默认配置。

专家工作进程须配套发布同一提交的 `manager-answer` 及其引用的独立检查模块和审查说明，设置 `CATFORGE_QUESTION_JUDGMENT=1` 后重启。经营问题依次经过初判、独立反方、裁决和业务审查。审查要求修改或未完成时只返回可核对的事实。核对实际请求的裁决方法、审查状态及比较范围。回退时先撤销工作进程开关，再撤销内部 MCP 开关，并重启相应进程。

## 用户操作

- 输入「专家 完整型号 经营五问」或「完整型号 经营诊断」，同一张卡片按渠道说明经营表现、外部威胁、双方价值、卖点和价格建议。成交均价来自完整周，试价建议须再核对官方价及权益。带渠道、指定对手或试算条件时继续使用对应的专项问题。参见[验收范围](../../../docs/expert-qa/delivery/BA-06.md#单品经营五问)。

- 选款和追问分别处理。例如先问「美菱502面向哪些家庭」，有多款时按卡片选定完整型号。系统保留原问中的人群、渠道与条件。双品两边都有歧义时逐一选定，完整报告还会复核题号、双方和版本。之后的数字回复按新卡片的追问编号解释。详见[四题简报与验收](../../../docs/expert-qa/four-brief.md)。

- 问「美菱502价格这么低，对我们哪些产品有影响？这些产品的销量有没有受到冲击？」首屏看优先核查对象、按渠道的我品销量和资料缺口。点开编号型号看报价及完整明细，回复序号用完整型号重查。
- 单款卡片的「你可能还想问」取自同一份 MCP 结果。回复数字或问题原文读取该版本的答案。群里每次都要按原规则 @ 小奥。卡片标题标明选的是型号还是问题。
- 相同帐号、会话、发言人和话题的上下文有效期 15 分钟，仅放在网关进程内。新问题覆盖旧卡片。重启或超时后，重新带型号提问。文字追问会重新调研，未取得可信结果时返回提示。
- 普通问题仍走小奥原有能力。带型号的经营问题自动识别，也可以用「专家分析 」前缀指定入口。此范围只交付已核对的经理简报，超出范围可能要求补全信息。

## 处理与权限

新版单元通过 `CATFORGE_TASK_ROUTING=1` 启用[按问题调度](../../../docs/expert-qa/task-routing.md)。复用 OpenClaw 模块，逐轮创建隔离的 Agent 和 MCP 会话。工作进程直接调用已授权的只读工具。仅连接重置或断管允许原参数重读一次。下面第 2 项描述开关关闭时的兼容路径。

1. [飞书入口](index.mjs)使用 OpenClaw 的 [reply_dispatch](https://docs.openclaw.ai/plugins/hooks/messages)。飞书插件负责 WebSocket、原账号访问策略和消息解析。只接收配置的 agentId，检查发送权限，使用宿主提供的原消息 ID 调用飞书回复接口。禁止从提问或模型文字获取收件人。
2. [独立工作进程](worker.mjs)使用 systemd 本机 Unix 套接字，只调用受限的[单轮客户端](../manager-answer/ask.mjs)，无需给飞书机器人暴露 MCP 密钥。使用现有只读图包，限制单次分析并发，最多排队两项。仅当客户端在 60 秒内明确拒绝回执（退出码 42），才允许以同一原问、新临时目录和全新会话重查一次。两轮不拼接，重查成功标记 retried。超时、取消和发送失败均不重试。模型无飞书发送能力。独立进程只传回该轮核对的正文、下一步、版号、分析标识或候选、追问选项，临时会话用后清理。
3. [展示](card.mjs)沿用原竞品报告和卖点价值卡片 2.0 的标题与正文分区。程序原文用 plain_text 展示，按型号或渠道收起长段落。竞品动态只从报告原文摘取有选购关联的渠道量、份额和明确缺报，优先展示核查对象，各最多四行。型号标题和候选顺序完全一致时才合并为一组编号，格式变化则保留原文和独立选项。缺失或矛盾的回执不交付，体积超限时不截断发送。卡片由[消息适配器](transport.mjs)以原消息派生的固定 UUID 回复。发送异常仅向原会话给出简短提示。飞书会话以实际送达的卡片留档，未将卡片写入 OpenClaw WebChat。
4. 插件只适用于已启用回复接管、已验证宿主字段的飞书部署。插件未加载时宿主仍可能按原小奥路径处理。上线前复核插件状态，使用实际私聊与群聊核对。不能以离线测试替代收到的卡片。

## 奥维 A 运维

新路径需要分析端 OpenClaw 的 `plugin-sdk/agent-core`、`plugin-sdk/llm`、已安装的 MCP SDK、使用环境变量引用的 openai-completions 配置。切换时需同步本版两个插件目录及分流 Skill，并更新 worker 单元，旧单元不会自动开启。先在独立进程验证，保留旧目录和原单元。若只回退调度程序，恢复旧单元并重启专用 worker 即可。

被测宿主为小奥 OpenClaw 2026.6.9，分析进程为 2026.12.4。复用两边已装运行时。以下目录和用户为[本机部署单元](ops)的参数。

- 将本版 `apps/gtm-mcp/src`、`tools/openclaw/{feishu-expert,manager-answer,skills}` 及 `workspace/skills/catforge-*` 以只读版本目录发布到 `/opt/catforge-feishu/releases`，通过 `current` 指向目标版本。仅复制本仓库专家 Skill 进工作区。
- 在 root 专用目录 `/etc/catforge-feishu` 生成独立的 gtm-token，由两个服务使用 LoadCredential 读取。将 ops/worker.json 与奥维 A 现有模型配置合并，只继承 models 和 agents.defaults.model。禁止复制渠道、绑定、会话与其他工具配置。模型授权沿用现有服务环境文件。
- 安装 ops 下三个 systemd 单元，启用 catforge-feishu-mcp、catforge-feishu-worker.socket 与 catforge-feishu-worker。只读 MCP 监听回环端口 46482，使用当前正式 release.json，随正式 MCP 重启重读。工作进程使用动态用户与私有临时目录，套接字 /run/catforge-feishu.sock 只允许宿主组访问。
- 小奥配置中将本目录追加至 plugins.load.paths，启用 plugins.entries.catforge-feishu-expert，授权 hooks.allowConversationAccess，config.agentId 指向原小奥，config.socket 使用上述路径。保留原插件与绑定。先在候选配置执行 `openclaw plugins inspect catforge-feishu-expert --runtime --json` 核对 loaded 与 reply_dispatch。切换后检查网关和飞书长连接。
- 回滚时移除本插件配置并重载网关，确认原飞书连接就绪后可停用三个专用单元。无需改动既有外部 MCP 或图包。

## 验收

从仓库根目录执行 `node --test tools/openclaw/manager-answer/*.test.mjs tools/openclaw/feishu-expert/*.test.mjs`。合成用例不访问外部服务。分别记录真实专家回放、模拟飞书入站、飞书卡片实体校验和真人收发结果。测试卡片可用合成数据调用 CardKit 创建未发送实体，避免将真实经营数据发到测试群。
