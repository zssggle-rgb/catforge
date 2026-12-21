# 跨期购买理由复核（#145）

本入口只做候选复核。禁止把结果当成已批准的理由、实际功能变化或刷新任务。沿用 [原始资料变化清单](CHANGE_PLAN.md) 及其原始资料、历史答复和候选版本。不会调用建图、变更原始资料或切换读取指针。

## 操作

1. 在同一受控测试环境准备新的隔离目录，保留已通过的上游原始文件与 OpenClaw 登记和核收文件。逐个核验来源摘要。克隆上游程序时需保留被固定的源码版本，不能将旧回执绑定到变动后的上游。
2. 单独封存小样 plan.json。action 填 review_benefit_changes，commit 填已核对的代码提交，program_sha256 取 benefit_order.program_hash()。upstream 为原始资料变化全量独立验收文件的 path、sha256。指定唯一 run_id、跨品牌 skus、model、workers 和合计 budget。pilot 留空。rules 为当前期数值核对配置，允许空数组。每条由可信管理员给出 field 与 pattern，后者为带 amount 组的窄范围正则，只提取同量纲同口径数字。缺项或无法比对不作为一致。配置只提示核查，不参与历史输入或批准。
3. 在已有工厂 Python 环境运行 python -B tools/category_pipeline/benefit_order.py PLAN SHA --agent OPENCLAW --workspace WORKSPACE。先由 OpenClaw 登记，执行器计算，生成 reviews/RUN 下 review.json、crosscheck.json、manifest.json，最后由 OpenClaw 核收。独立运行 benefit_order.readback(path, sha, workspace)。检查资料期、同款引用、反例、漏项、待核、倒序复算和业务分歧。
4. 小样独立通过后，在新目录封存同版本的全量计划。pilot 给出小样独立验收单的 path、sha256。该单需要 decision=pass、reviewer、manifest、sha256，checks 中 origins、omissions、boundaries、counterexamples、replay 均为 true。全量必须覆盖原始名单，包含小样并复验其输出。
5. 可选 answers 只接收相同阶段、同名单、同资料和模型的已核收 manifest 引用。按完整请求摘要读取原回答复，重新判断和验收。spent 保守计入引用批次的请求记录和小样，开发试错费用需另按实际回执去重汇总。缺失、预算耗尽、失败、歧义均不能用默认无变化替代。

## 如何使用结果

- historical 按上游 pair 摘要索引。数字 origin 追溯到原 observations 的下标。补开头的是独立筛查。首先保留所有新增、少证提示，再双向扫描其他槽。标题与正文的相邻字母或汉字组合各自在另一份资料中重合不超过五分之一时纳入补查。此阈值只控制召回，句中小改动和同义改写可能漏检。没有命中只代表没有候选。
- 模型只返回判断及本题对侧编号。所有对侧标题可见，有用词交集或没有标题时也提供正文。程序从原槽取证。延续与补强要求利益、原文与引文有可定位的共同片段。可支持共同方向，不能证明复合承诺、条件和数值全部相同。detail 沿用旧利益摘要或标题，不能代替引文。少证保留历史，不推断功能取消。待核与 source_hold 均不得自动放行。
- followup 是后来逐字再现记录。crosscheck 独立反查更早资料和封存画像中已有购买理由的证据片段。只取新一期出现而上一期没有的文字片段。keep_for_review 要求保留有图证的线索。片段相似不等于同一价值，图证不反写历史。无匹配不等于无此能力。
- current 保留既有状态与限制。measurement_leads 为当期宣传与配置之间需核口径的原文，按原槽追溯。同款多处宣传可能涉及同一疑点，不能用引用次数统计矛盾数量。

## 验证记录

奥维 A 隔离验证，2026-12-21，执行提交 5b438b7a。上游候选 e81168637622，原始资料清单 75d335679e5f。小样 br145-er-p7 独立核验 32 项，全量 br145-er-f2 核验 35 项。全量 manifest 摘要 fa91bc467217，独立验收单 b054f123ee5e。历史期用厂家资料月份，周截止 26W50。

16 款 28 组小样先行，362 款全量范围内 131 款有 192 组可比资料。原有 90 条与补查 158 条分别记录。人工推演的 17 条非新增中仍有 3 条被高估。证据一致性、范围及程序复算通过，业务仅按待复核清单有条件通过。禁止据此自动改图。测试命令沿用 unittest discover -s tools/graph_refresh -t . 与 unittest discover -s tools/category_pipeline。
