# 品牌经理专家六批冰箱验证

[主 Issue #152](https://github.com/zssggle-rgb/catforge/issues/152) · [问题目录](../brand-manager-expert-questions.md) · [能力登记表](../brand-manager-expert-capabilities.md) · [批次与直接依赖](plan.json)

2026-12-19 从 #152 的 45 个子 Issue 读取 76 条直接依赖。六批分别 5、4、7、10、8、4 题。批次为优先级，按实际依赖放行。第 0 批代表等数据，七题保留在目录内。批次、编号、依赖有调整时，同步维护原 Issue 关系、计划和测试。

## 开工与集成

在独立工作树中更新远端引用，从 `origin/codex/expert-152` 建单题分支。未合入集成分支的并行分支、Issue 状态和本地文件均不能用于放行。以下命令示例检查 MR-04。

```sh
git fetch origin codex/expert-152
python3 -B tools/expert_queue/status.py --lane market
python3 -B tools/expert_queue/status.py --lane market --check MR-04
```

- `ready` 表示全部直接和间接依赖均已通过隔离集成验证。开工必须同时通过 `--check`，确认当前分支包含刚读取的集成版本。`waiting` 等依赖，`hold` 等数据，`accepted` 表示可以作为上游复用。
- 初始版本按提交祖先关系校验 PR-05 [#198](https://github.com/zssggle-rgb/catforge/pull/198)、CI-04 含供需关联 [#200](https://github.com/zssggle-rgb/catforge/pull/200)、MR-03 [#201](https://github.com/zssggle-rgb/catforge/pull/201)。前两项已合入主干，第三项只计隔离验证。此后每题由开发者随 PR 提交 `docs/expert-qa/编号.md`，如 `MR-04.md`。验收记录仅随通过独立评审的单题 PR 进入集成分支。禁止提前提交占位文件。
- 开工在原子 Issue 回填依赖版本与验证范围。每题一个草稿 PR，目标为 `codex/expert-152`。同步更新能力登记表、题目调用说明和验证记录。独立复核者核对依赖、当前代码、测试和真实输出，写明评分与退回原因或通过依据，只有通过才能合入隔离分支。用合入提交刷新子 Issue 和 #152。保留主干合并、部署、业务验收各自状态。
- 六条队列分别为市场 market、经营 operations、竞争 competition、产品 product、消费者与创新 consumer、传播与价格 strategy。只在各自队列内选已就绪的题。同一题只由一个会话处理。变更共享接口时合并最新集成分支并补回归。

### 每题沿用 PR-05 的交付方式

| 交付项 | 独立评审需要复核的内容 | PR-05 参考 |
| --- | --- | --- |
| 分析程序与成果 | 授权输入、方法版本、证据、结构化结果，重读后能供下游直接使用。写明由调用方保存还是已有存储 | [程序](../../apps/gtm-mcp/src/catforge_gtm/definition.py) · `read_product_definitions` · `ProductDefinition` |
| MCP | 在同一授权入口发现工具，按最小参数调用，检查业务摘要、结构化字段、追问与缺失情形。核对程序与接口口径，分页工具核对合并后的成员 | [调用说明](../../apps/gtm-mcp/product-definition.md) · `get_sku_profile` · `profile_type=product_definition` · `structuredContent.definition` |
| 专家 Skill | 名称、适用问题、对象消歧、工具选择、证据边界和品牌经理看到的回答顺序。区分规则审查、MCP 回放与 OpenClaw 实机验证 | [catforge-product-definition](../../tools/openclaw/skills/catforge-product-definition/SKILL.md) |
| 能力登记与实证 | 在登记表可按原编号找到程序、工具参数、Skill、成果和验证记录，原子 Issue 与 PR 可相互定位 | [PR-05](../brand-manager-expert-capabilities.md#pr-05) · [#157](https://github.com/zssggle-rgb/catforge/issues/157) · [#198](https://github.com/zssggle-rgb/catforge/pull/198) |

可共用程序、MCP 工具或 Skill。每题都要给出自己的调用路径、研究成果和验证依据。比如 CI-04 与 PR-05 共用 `get_sku_profile`，传 `profile_type=consumer_demand`，读取 `structuredContent.demand`。内部程序直接读同一版本的结构化成果。Skill 用于智能体选择和解释，工作台可以直接调用 MCP。程序输出可保存、可重读，不默认长期落库。策略建议应标出智能体推断和适用条件。

## 冰箱验收记录

1. 写明问题、业务结论示例、输入与下游用途。列出复用程序、计算方法、Skill 负责的判断、工具及结构化输出。共用接口需验证真实调用，避免重复建图或重复实现同一指标。
2. 保留上游版本、代码提交或代码树摘要、数据版本、期间、范围、分母、证据和置信度。使用隔离环境，记录测试命令与结果。原始数据和实际研究文件保存在授权环境中，仓库只存脱敏结论、相对位置和校验摘要。
3. 地图必须跑完整冰箱品类，校验全体成员、交集、去重、未归类与缺失，保留可复用明细和供品牌经理审阅的全图。单款题抽取多款有差异的真实 SKU 验证，检查型号、弱证据和空结果。品牌结论限定冰箱品类。经营策略需明确适用条件、备选方案、取舍和未来验证指标。
4. 每题从问题覆盖、证据与计算、决策价值、缺失处理、跨样例复用五方面各评 0–2 分，写明扣分原因。0 为缺失或错误，1 为部分满足，2 为有可复核证据且满足。建议至少 8/10。越权、错误分母、重复计量、遗漏地图成员、把缺失当否定或把相关性当因果均须修正后复验。分数用于隔离验收，业务方仍可据实际用途评估。
5. 初始冰箱快照摘要 `df0dfea48dfc`，范围 362 款。MR-03 四个基础市场、20 个价值战场、1,672 条成员关联，332 款有战场关联，30 款仅补充资料。完整结果 `MR-03.json` 的 SHA-256 为 `955651374820448846bce67e54a8c9e785636dd4ab299cf00a7418be7f060a86`。更新快照后按新口径复核，不能用旧数字补齐。
