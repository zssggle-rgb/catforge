# 经营答复独立验收 v1

供 [#386](https://github.com/zssggle-rgb/catforge/issues/386) 隔离验收使用。先封存经营目的检查通过的答复和同期诊断回执，核对清单摘要。工具只读私有材料，正式问答、MCP、建图、聊天投递都不引用它。保留同一提问的重复结果，禁止把题号、专家标签或变更说明交给审查模型。

## 输入

以下文件均为隔离环境内的 JSON，勿提交样本、凭据或答复。外层清单负责来源真实性，运行前核对摘要。程序不重新确认用户身份或获取权限。

- `records.json` 是按验收顺序排列的数组，元素含原始 prompt、第二组已核对的 plan、evidence 及 answer。审查可见的 headline、判断依据、适用边界及 action。对照题只变一个可见字段或 decision 的一项结构信息。主动撤回的字段不复审。封存原答保持只读。
- `graph.json` 的 responses 是按请求保存的同版诊断回执对象。用 analysis_id 关联，核对实例内的版本、品类、主体、证据范围及交易摘要。每份诊断包含八周 decision_inputs，缺报保留未知，份额仅对固定成员计算。
- `census.json` 是可选的同版全组回查数组，无数据传空数组。每项提供 sku、edition、channel、totals、rank。rank 每项含 sku、model 和 nums。totals 与 nums 都按前四周、近期前两周、近期后两周、末周的顺序存放销量。须从同批授权资料取得全组，核对渠道、版本、成员、合计及可见成员量。总量无法对账时保留待核。未提供全组时不推断其他成员的排名。指定双方时不引入其他型号。

## 事实发现与复算

独立于原答审查的离线入口。沿用下文的 records、graph。只把已确认的 plan 和匹配的诊断传给事实程序，原答、审查意见、反例标签及题号均不参与选取。每个经营对象须唯一匹配同版本、同品类、同版次的诊断。内部输入应先通过封存文件摘要检查。

在授权读取侧，将同版本 snapshot、本品 sku 和 DecisionInputs 传给 `catforge_gtm.discovery_cohort.discovery_cohorts`。逐条保存返回值的 `model_dump_json()` 至私有 cohorts.jsonl。每条只含一个授权固定组，保留图谱周和交易周。只在隔离目录处理，不导入生产候选名单。可省略该文件，此时未扫描的成员为未知。

```sh
umask 077
node "$QA/fact-replay.mjs" records.json graph.json cohorts.jsonl > facts.json
```

`operating-facts-v1` 以问题、SKU、渠道和证据版本为界。channels 包含最近两周对前两周、末周对上周、四周趋势去周检查。价差为本品减对手，成交均价以总额除总量。oneUnit 仅标记相差一台，tiedShare 同步调整固定组分母。competition 按销量、净增、份额增量和末周增量分别保留正向领先者及并列项。watch 表示跟踪之外待核，同门单列。focus 只索引需要关注的比较，明细保留在原表。profiles 和 comparisons 分开保留单款依据与定向比较。D、P、R 分别表示双方有据、部分重合与回查线索，未知不推定缺少功能。

`fact-check-v1` 的 verified 仅表示事实复核通过，review 需查看 issues，命令退出 2。输入错版、范围错误或少列必要证据时不得当作通过。可另行调用 `probeFacts(plan,receipt,books)` 对同一资料的内存副本模拟遗漏、错向、重排和同周等权。复核不产生经营决定、不会修改图谱，也不调用模型。

## 经营问题与备选方案

在上述事实通过复核后执行。仅使用私有验收目录，与事实发现使用同一份问题、诊断及可选成员资料。下例的 facts.json 是 fact-replay 的原样输出。

```sh
umask 077
node "$QA/choice-replay.mjs" records.json facts.json graph.json cohorts.jsonl --probe > choices.json
```

每条只读取 prompt 和已确认的 plan。按分析来源、型号、对手、目的和渠道匹配事实，再对照同版回执复算。重复来源须一致。输入错版、缺少指定对象、无法唯一匹配时该题返回 review，不阻断其他问题。检查异常退出 2。不得透传未验收的记录。

- `choice-input-v1` 的 problem 绑定原问、引用片段、需求及 scope。ledger 是解析后事实对象的 JSON 序列化摘要。evidence 中的 ref 只在当前题内有效。product 的 claims 由同份事实的 profiles 按 SKU 和 evidence_id 回查原文及适用限制。产品证据与渠道交易分开。
- trade 和 pair 的 fourWeek 对应八周的前后四周。recent 和 last 分别对照后四周内的前后两周及末两单周。各期间以销售额除销量计算均价。份额与双款占比单位为百分比。flip 只表示扣除该固定组成员时末周方向反转。boundaries 限定相关信号的使用范围。
- options 按问题保留并列方案或解释。support 表示值得考虑的理由，limits 表示反例或限制，均须连回同题的渠道和对象。condition 是改变选择的前提，未经确认。列表顺序无优先含义，不能以引用条数投票。直接作答题列表为空。
- `choice-check-v1` 复用声明式选项和使用边界，独立检查事实、链接和遗漏。verified 只表示本步结构及事实核对通过。可选的 --probe 在副本中替换对象、窗口、条件和证据或调整顺序。它不评估自然语言结论。入口不调用模型、初判、反方或裁决，也不写回正式服务。

## 分题盲测

仅限已授权环境。先验证所有封存文件摘要。questions.json 是仅保留 prompt 和 plan 的原问数组，baseline.json 是同一顺序的原答记录。每次提问保留一个位置，包含同题复问。不得传入标准结论或标签。前述 graph、facts、cohorts、choices 应属于同一批次。

```sh
umask 077
node "$QA/question-replay.mjs" prepare questions.json facts.json graph.json cohorts.jsonl choices.json > packets.json
node "$QA/question-replay.mjs" write "$OC_ROOT" < packets.json > written.jsonl
sha256sum written.jsonl > written.sha256
sha256sum -c written.sha256
node "$QA/question-replay.mjs" requests packets.json written.jsonl baseline.json > requests.json
node "$QA/question-replay.mjs" review "$OC_ROOT" < requests.json > replies.jsonl
node "$QA/question-replay.mjs" score packets.json written.jsonl baseline.json replies.jsonl > scores.json
```

只有 write 与 review 使用已登记的 OpenClaw SDK 模型。以独立只读服务传入 OC_ROOT、已配置的模型环境及 openclaw.json 服务凭据。只挂载源码和运行时，通过标准输入提供本阶段数据。不要向模型进程挂载基线、标注、历史会话或业务凭据。两个阶段都无工具和共享会话。初判与反方仅有同一份事实。每道作答题有独立记录，裁决不复用其他问题。仅匿名评审可见一份待核答案，顺序按请求摘要打散。

中断时保留原始文件。完整行中已有的阶段按摘要回放，缺少的阶段才发起调用。先执行 `node "$QA/question-replay.mjs" resume packets.json written.jsonl > resumed.json`，再将 resumed.json 交给 write，写到新的文件。输入摘要不符、整行丢失或重复时先查批次。请勿手工改写答案。后续 requests 和 score 使用封存后的同一份新文件。

输出中 trace 保存阶段、摘要与结构化意见，events 用于重放。effect 记录反例是否改变结论范围、先后、对象或动作。candidate 是待审答复。previous、current 分别是同一标准下的原答与新答审查。usable 可用，qualify 需限定，revise 需修订，pending 暂无可靠裁决或审查。仅核实答复可见的实质主张。模型在不同阶段使用同一服务，独立上下文不代表独立模型。检查与重放均不会自动发布。

## 执行

在私有隔离目录执行。将 QA 指向本目录，OC_ROOT 指向项目已有 OpenClaw SDK 根目录。准备和重放均不联网。

```sh
umask 077
node "$QA/business-replay.mjs" records.json graph.json census.json > requests.json
node "$QA/business-replay.mjs" records.json graph.json census.json reviews.json > scores.json
```

首次在两条命令之间由已授权的无工具审查进程处理 requests.json。每个请求独立，无聊天历史。可以按请求摘要分批，按 digest 合并，不允许对同一摘要挑选更喜欢的答复。项目测试机通过服务管理器注入模型配置和获准的模型环境变量，使用 SDK 适配器的命令如下。

```sh
node "$QA/business-judge.mjs" "$OC_ROOT" < requests.json > reviews.jsonl
node --input-type=module -e 'import {readFileSync} from "node:fs";console.log(JSON.stringify(readFileSync(0,"utf8").split("\n").filter(Boolean).map(JSON.parse)))' < reviews.jsonl > reviews.json
```

`reviews.json` 是含 digest 和 body 的数组，body 为审查返回的 JSON 文本。封存首次完整响应供重复验收。超时可只补缺失项。仅使用已授权服务，不提供图谱访问令牌。单测注入模拟响应，不调用外部模型。

## 结果

`business-audit-v1` 按输入顺序保留样本摘要、作用域、审阅摘要和原始发现。每条发现绑定 field、code、impact、refs 和 why。F 为输入证据，Q 为原问，M 为独立交易计算，W 为市场及业务周。审查者不参与生成。observations 是可复核的计算线索，涵盖销量仅差一个单位、价差由本品主导、价差扩大同时量份下行、末周分母敏感和跟踪范围外的异动。线索不能计作发现，更不能直接认定为因果或转单。

- usable 表示本次未发现需处理的判断。qualify 保留主要结论并提示局部补证。
- revise 指至少一个字段被审查者建议修订，须由业务验收者确认。修改理由不必改变决定。limited 保留原有局部限制或退回事实。
- invalid 表示目标、引用或数量等基础检查未通过。pending 表示输入不完整、范围错误、审查缺失或格式异常，评分命令返回 2。进程完成不等同于业务验收通过。
- 独立评估时区分原答、重复、反例和合理改写。按变更字段与实际错误核对命中，保留无关告警及误报。不同审查者可有合理分歧，不自动发布、改写或否决原答。
