# 低价竞品会影响哪些我品，销量有没有受到冲击

[专家目录 #152](https://github.com/zssggle-rgb/catforge/issues/152) · 第一批业务复验 · 2026-12-20 · 冰箱 · 隔离分支

## 接口与分工

| 独立问题 | 现有工具和明确参数 | 简报内容 |
| --- | --- | --- |
| [CR-05](https://github.com/zssggle-rgb/catforge/issues/175) | `analyze_new_competitor_impact` 传 `competitor` 或 `own`，`view=both` | 按双方榜单和选购方向归并同款，区分缺榜与未上榜，简称多解保留候选。 |
| [BA-05](https://github.com/zssggle-rgb/catforge/issues/182) | `analyze_key_product_performance` 传 `own`，`view=business_performance` | 按渠道展示近四周逐周成交、十三周与末周对照。链接到手报价保留采样期，缺报保留未知。 |
| [PR-05](https://github.com/zssggle-rgb/catforge/issues/157) | `get_sku_profile` 传 `sku`，`profile_type=product_definition` | 按品牌和完整型号展示厂家定位、核心主张和相连卖点。缺分组时回到有来源的原文。 |
| [CI-04](https://github.com/zssggle-rgb/catforge/issues/168) | `get_sku_profile` 传 `sku`，`profile_type=consumer_demand` | 沿同题取人群、场景、任务、关注点与本款回应，区分资料不足与选型失败。 |
| [CR-07](https://github.com/zssggle-rgb/catforge/issues/177) | `analyze_new_competitor_impact` 传 `competitor`，`view=dynamics` | 分开三周压力信号、固定八周可比份额与末周恢复。简称多解分款观察，不合计销量。 |
| [CR-06](https://github.com/zssggle-rgb/catforge/issues/176) | `compare_products` 传 `own` 和 `competitor`，`view=competitive_comparison` | 同渠道分列两款近期与长期量价、我品减竞品价差、共同选购问题及双方回应。 |

四个入口共用[授权机型识别](../../apps/gtm-mcp/src/catforge_gtm/identity.py)和[请求分派](../../apps/gtm-mcp/src/catforge_gtm/expert_dispatch.py)。优先精确编码或完整型号，限定品类和我品/竞品角色，再按品牌及型号、冰箱品牌及容量识别。容量取型号的完整数字段，后缀不同的款不合并。跨品类同名需先定品类。不能把无权访问、角色不符或型号不匹配解释成零销量。

- 传 `compact=true` 获取经理简报。多解返回 `choose_model` 和至多 12 个授权候选。竞品动态在 2 至 5 款时分款预览，保留去重我品数和分渠道信号计数。多解结果不生成单款分析编号。预览先列最多三条待核组合，门店采样日期独立于实际成交周，禁止据不同日期的报价给全部候选排最低价。只在用户确认后缀或链接并能定位到授权型号后继续追问。
- 单款取得 `manager_report`、版本、分析编号和带证据引用的推荐问题。原始资料、图关系和可复用分析仍由同一明确视图的完整结果提供。程序直接查现有图和周事实，不开放任意路径查询。只压缩交付内容，完整分析仍在服务端执行。
- [Skill](../../tools/openclaw/skills) 负责选视图、保留比较条件和解释证据。产品主张、选购关注点和实际购买原因分开。报价按同一链接采样时点解释，成交均价按同款同渠道的销额除以销量。不同渠道不能直接相加。
- [竞争动态](../../apps/gtm-mcp/src/catforge_gtm/competition_review.py) 使用末三周的我品减竞品销量差连续缩小、竞品减我品均价差连续下降作为观察信号。三周缺观测时保留未知。前后各四周另用同基础市场、同渠道、连续八周量额齐备的固定成员对比量额份额，单列末周和维持前期份额的差额。双方须在样本内。三周与四周判断可以不同，差额不能当作竞品抢走的销量。双品比较按当期观察口径单独标注。
- [简报](../../apps/gtm-mcp/src/catforge_gtm/competition_brief.py) 同行绑定竞品、我品与渠道。优先核查有选购依据且量额份额双降、末周仍未完全恢复的组合。同渠道其他直接竞品降价放量可以作为核查线索。不能仅凭同时变化推断消费者转单。

## 经理简报的交付与复验

本轮代码文件集摘要为 `9d7c1107a8e61d31e2a5ceb300be1c9e4ccf787d11bc20a5d27c82434cc1a0fb`，覆盖 GTM 源码、运维脚本、Skill 和本地交付客户端。沿用下文冰箱图包，单独记录本轮数据。

1. 六题共用简报 1.2。页面直接展示本次 `structuredContent.manager_report` 的纯文本。需要下一步时，在同次 `next_checks` 中选一条。追问继续展示 `reply`，没有供本客户端交付的建议。竞品多款预览保留所有候选编号、同版号和分款缺报，不赋予单款编号。
2. 在 [OpenClaw 本地插件](../../tools/openclaw/manager-answer/index.mjs) 中用 `before_agent_finalize` 读取本轮实际工具结果。按会话、已接受的回答摘要关联一次性回执。仅接受指定服务、工具和题号的结构化字段。多个结果须同版，竞品影响题优先取唯一 CR-07，其他场景须有唯一简报。更换工具别名或调用封装要先复验。
3. [本地单轮客户端](../../tools/openclaw/manager-answer/ask.mjs) 只把用户原问题交给 OpenClaw 自选 Skill 和工具。最终正文直接取回执，末尾建议须与候选逐字相符，否则用首条并在审计中标记 `default`。回执冲突、缺失或工具失败无法取得简报时停止交付。客户端保证选中简报的内容完整，工具路由、证据是否足够和建议是否合适仍需独立验收。
4. 使用受限的专用 OpenClaw 配置，MCP 别名为 `catforge`，仅加载受信任的工具和本仓库 Skill。将仓库内 `tools/openclaw/manager-answer` 的绝对路径追加至 `plugins.load.paths`，启用 `plugins.entries.catforge-manager-answer.enabled` 及该项的 `hooks.allowConversationAccess`。如启用允许列表，加入插件 ID。该权限能读取对话，限用于授权的隔离工作区。未修改共享网关。
5. 从仓库根目录运行 `node tools/openclaw/manager-answer/ask.mjs '竞品完整型号近期价格有变化吗，对我们哪些产品有影响？这些产品的销量有没有受到冲击？'`。将“竞品完整型号”替换为实际品牌和型号。仅在私有验收环境于问题前加 `--audit`，取得草稿、正文、建议来源和版本。会话本身遵循 OpenClaw 留存策略。临时回执使用独立目录，用后清理。普通 `openclaw agent` 的草稿仍可能失真。
6. 使用 `node --test tools/openclaw/manager-answer/*.test.mjs` 检查误写、缺证、跨轮和冲突。业务验收将五个原问题按轮交错，各开三个独立会话。分别比较工具选择、型号及版本、原稿逐字一致率、最终正文与 SDK 独立调用的逐字一致率及实际建议来源。按末三周、前后四周和独立重算结果判读业务含义。验收统计见 [PR #244](https://github.com/zssggle-rgb/catforge/pull/244)，未公开原始经营数据。

## 上一版验收方法与范围

从 `codex/expert-152` 的 `0f23d6fb` 出发。奥维 A 仅使用独立测试账号与冰箱图包副本，入口摘要 `1728bc530a90`，周成交摘要 `f1297f24a7d4`。服务、运维脚本与 Skill 文件集 SHA-256 为 `79cad197749110ea044170de269587b6aa62d75d1314b98f6bec5480b4c337ca`。不切换线上服务。

1. [合成用例](../../apps/gtm-mcp/tests/test_manager_brief.py) 覆盖无权限、不同后缀、零基期、跨品类、缺周、缺选购图、固定样本、结构化协议及追问。原有单品诊断视图保留。
2. 真实 SDK 逐项比较上述六题的完整结果与简报，分析编号一致。六题各三条追问按原版本回放，18 条答复与证据引用一致。下表为同一组样本的 structuredContent 紧凑 UTF-8 JSON 字节数，不含协议封装，不能当作时延指标。

| 视图 | 完整结果 | 简报 |
| --- | ---: | ---: |
| CR-05 | 377659 | 2417 |
| CR-07 | 517804 | 7070 |
| BA-05 | 357362 | 2644 |
| PR-05 | 39558 | 3125 |
| CI-04 | 43673 | 3328 |
| CR-06 | 203320 | 3366 |

3. 逐页核对冰箱目录的 362 款成员。独立读取去重周事实和关系，核对 4 款同容量竞品和另 4 款不同状态冰箱。共 34 组竞品、我品和渠道组合的前后四周量价、末三周信号对齐，其中 20 组可按固定样本核对份额，其他组不补造基准。没有用单款击中代替品类全量验证。
4. OpenClaw 在奥维 A 的隔离工作区中只接收业务问题，独立选择现有 Skill 和 MCP。基线沿用同一图包、相同 16 次提问。额外的 4 次变体单列。按最终文本逐条检查型号、渠道、方向、缺报、反例和归因。仅记录本批实际覆盖范围，真实数据、逐字回答与调用明细保留在本地验收件中。

## 自主提问时需要逐条检查的误读

- 双向选购与榜单已经在一次调用中返回。竞品在谁的榜上、谁将谁列为备选各自有方向。不能将竞品传作我品来查另一向。竞品侧缺榜也不能表述成没有竞争。
- 观察信号只取最后三个可比周，逐周列量差与价差。两段四周用于识别市场变化和双方份额，不能用四周涨跌方向代替三周信号的条件。
- 对外转述应保留固定样本范围与不同渠道。销量回落、份额上升可以同时出现。不能因为对手没有放量就认定是我方库存或活动问题。
