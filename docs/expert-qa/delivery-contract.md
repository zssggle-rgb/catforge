# 小奥分题交付约定

**待评审的接口草案。** 先依据[业务分析和实现设计](design/README.md)判断是否需要修改研究程序、证据和展示。下列分题模块只覆盖入口与表达的一部分，不能约束研究深度。若与分题设计冲突，先修订本约定。

[业务计划](delivery-plan.md) · [能力登记](../brand-manager-expert-capabilities.md) · [第一批运行方式](task-routing.md)

每题一个独立模块。使用原授权 MCP 工具及其已发布结构化返回，保留原调用方、原版 Skill、原字段与运行边界。优先在既有 Python 研究或呈现层补真正缺少的经营判断。分题模块负责从原问明确范围和从有依据的结果定位必读项。禁止直接在客户端另算市场分母、价格或推断缺失值。禁止直接把模型生成的文本当作研究结果。

## 分题接口

在 `tools/openclaw/manager-answer/studies/MR-03.mjs` 这种按题号命名的文件默认导出下列对象。编号、标题、工具、Skill 由公共目录提供。无需修改其他题的注册代码。纯 ESM、无顶层异步、无网络与磁盘访问。专属确定性测试放同级的上一级 `tools/openclaw/manager-answer/MR-03.test.mjs`，由已有 CI 自动发现。样例仅说明接口。

```js
import { requireInput } from "../study-kit.mjs";

export default {
  match({prompt, models}) {
    return !models.length && /市场地图/.test(prompt) ? 2 : 0;
  },
  args({category, channel}) {
    requireInput(category, "请指定品类。");
    return { category_code: category, ...(channel ? {channel} : {}) };
  },
  present(data, ctx) {
    // 核对本题特有的结构化字段、对象、过滤条件、范围、分页和适用条件。
    // 缺少必要信息时用 requireInput 返回准确提示，回执错配时抛 Error。
    const rows = data.report.findings;
    return {subjects: [], primary: rows.slice(0, 2), optional: rows.slice(2, 4)};
  },
};
```

- 三个函数均为同步。公共上下文 `ctx = { prompt, models, category, channel, channels, dates, dimension, question, args }`。prompt 为原问。models 是按出现顺序去重的完整型号或已核准原文简称数组。category 是显式品类代码，无则 undefined，不猜测冰箱。channel 是唯一渠道文字，无或两个则 undefined。channels、dates 是原文条件数组。question 在 args 和 present 可用，args 只在 present 可用。品牌、参考、比例、市场、战场、预算等特定条件由本题解析和核对。不能无视用户明确的限制，条件不够或接口不支持时明确澄清。
- match 使用 0 表示无关，1 是隐含意图，2 是明确专业诉求。禁止只用型号、品牌或品类决定题目。不要抢走第一批的普通竞品、双品选择、产品定义、人群、经营表现和竞争压力问题。原题落到新题之前应有特有的分析意图。模块独立编写正例、口语改问和相邻题反例。
- args 仅构建原工具真实有效的查询字段，如需型号请明确 lookup=model。无模型的市场和品牌请求需要指定品类，不能写死任一品类。单款若工具不要求品类，允许依原范围授权查款。公共调度控制版本、重试、候选、模型、收件人和访问权限。不得自行设置密钥、AI、自由工具名或输出目标。多款角色、简称或指定规格无法确认时先澄清。
- present 收到现有完整 structuredContent。必须按代码验证该问题特有字段和对象，不能只看 summary。返回 `{ subjects: string[], primary: Finding[], optional?: Finding[], headline?: string, actions?: string[] }`。subjects 为实际绑定的完整型号，非型号题用空数组。primary 和 optional 是回执 report.findings 的原对象子集，禁止重复、改写、伪造。选出最有用的少数必读发现和例外，其余原始结构仍由 MCP 提供。不要将第一页当作全量。无发现允许空数组并明确缺失。headline 默认为原 summary，也可选原 report.title、report.context、完整 manager_report 或某一原始发现的 detail。actions 可选 1 至 3 条单行核查建议，必须以“建议”开头，不能新增事实、数字、因果或经营承诺。默认保留原 report.focus。公共层核对证据、版本和追问，保留口径与 gaps 并控制体积。原回执不符合 Presentation 时先保留既有兼容并适配公共层，不允许跳过核对。
- 如需精细控制经营重要性，在 Python 侧保留完整的原始结构，输出带依据的排序及缺口。Skill 对该题的增补写入复用 Skill 目录内的 `studies/MR-03.md` 等对应小节文件，公共运行时按题加载，避免每个请求塞入其余 31 题。明确主次、反例和不应说什么，不允许使用自由生成的数字。遵循共用 PICK 机制。

## 提交与评审

1. 每题从最新 `origin/codex/expert-152-delivery` 单独建分支，原题 Issue 写明版本、依赖。题号沿用原 45 题。仅在本轮上游通过并已合入隔离分支后实现。允许提前研究设计，转做独立题。
2. 提交题目模块、真实业务规则、Skill 增补、测试、对应能力表行和章节、`docs/expert-qa/delivery/MR-03.md` 这类独立的验收说明。开草稿 PR 指向隔离交付分支。不得改动用户主工作区、部署或合入主干。
3. 运行项目远端或 CI，在许可范围复用快照验证，输出可审阅的品牌经理回答、关键证据与已知限制。地图按授权冰箱全品类核对，单款按不同状态。无真实数据时明示，不能把合成样例当现场结论。只做开发的会话不在奥维 A 启动工作进程。独立评审负责重算、检查反例及是否误路由。原始业务明细、主机密钥、对话不进仓库。
4. 上游合入后核对组合问题。按题记录实际完成到开发、CI、集成、业务证据中的哪一层。不得因存在文件或 PR 直接视为验收完成。
