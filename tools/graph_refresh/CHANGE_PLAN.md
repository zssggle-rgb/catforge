# 原始资料变化识别与影响清单（#145）

本入口仅在工厂生成待核清单。不会调用建图、批准、导出、切换、回滚或写入正式检查点。定时器仍用原安全条件。历史业务期取厂家资料期，抓取时间独立记录。不能把重新写入数据库的时间当作产品变化日。

## 输入版本

在授权的只读环境封存 JSON 输入。原始内容与模型回执只留在受控环境。用未经格式化的原文件内容计算 SHA-256。

| 字段 | 来源 |
| --- | --- |
| project_id、category_code、captured、through | 项目、品类、采集时刻、共同可用周 |
| previous、review、baseline | 旧检查点事件、待审包摘要、旧 semantic.json |
| roster、material | 同范围机型池、`sources.profile_sql(cfg, include_dates=True)` 在只读事务返回的配置及所有期厂家资料。保留原字段、标签、行号和业务期。小数按字符串读入 |
| before、inventory | 旧 pool.ev 中的 pool.profiles，以及按 model_code 索引的 inventory 各款 claims |
| positions | 与旧资料型号、品牌、期间和原始行号匹配的旧审核包定位原文。无档时留空。只有还原各期来源行号后摘要完全一致时可承接 |
| control、previous_edges、candidates | 同次旧检查报告的 semantic、待审包 previous 和 candidates 行数 |

旧指纹继续用于复现原检查，只读比较入口另算业务摘要。上市周和月相对封存图谱比较。新增、退出、身份异常和已有待核不得混用。新机仅建议五组分析，退出名单仅记录。已封存画像是当前复用依据，旧刷新检查点仅用于分析重复导入。历史相邻两期都要从当期厂家材料读，禁止套用当前画像。

## 执行

沿用 category_pipeline 运行环境和 sku_openclaw 的登记及回执。计划放在隔离批次目录的 plan.json，工作区登记名须唯一。

- `action=audit_material_changes`，指定代码 `commit` 和 `change_order.program_hash()` 返回的 `program_sha256`。每个计划绑定唯一 run_id、skus、model、workers、limit。
- raw 和 accepted 各给 path 与 sha256。前者指向上述数据，后者指向 #143 的全量独立验收单。
- 先做跨品牌子集，小样的 pilot 为空。全量的 pilot 指向同一输入、版本和模型的小样独立验收单（path、sha256），验收须覆盖 sources、history、limits、counterexamples、replay。小样结果随全量重验。
- 可选 answers 引用已核收的旧批次 manifest（path、sha256），只读取完全相同的模型、提示和输入对应的模型原答。不能以历史答复替换验收。limit 在本入口按本批保存的调用记录总数限制，含复用，失败和实际调用分别从回执统计。
- 运行 `python -B tools/category_pipeline/change_order.py PLAN SHA --agent OPENCLAW --workspace WORKSPACE`。读取 `audits/RUN/manifest.json`、`changes.json`，用 `change_order.readback(path, sha, workspace)` 独立回读和逆序重放。验收单由独立核验方另行封存。

## 判读

每款的 current 只反映候选图谱到本次材料的差异。history 存放历史对照，不会进入当前执行范围。保留原有可用性限制。重绑时须用新原文定位引用，不能沿用旧字符位置。改变的数值和同值不同上下文都会保存原文。相同数字、近似标题、相同词组均只提供查证线索。模型建议的新增及少证必须有原文，反向回查覆盖另一整份资料。少证不能直接判为缺少功能。

本步只形成复用、待核、局部检查或新款建图建议。方向列表表示需要复查的本品与对手，不自动重新排行。量价分流仅有依赖规则及离线测试，本次未接入生产价格或周成交刷新。实际更新、变更后的结果与重建是否一致、正式提供给专家均需另验。
