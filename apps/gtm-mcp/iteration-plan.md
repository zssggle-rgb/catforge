# PI-02 冰箱产品迭代方案

[单题 Issue #186](https://github.com/zssggle-rgb/catforge/issues/186) · [隔离回放](../../docs/expert-qa/PI-02.md)

通过 `compare_products` 传 `{"own":"A","competitor":"X","view":"iteration_plan","channel":"专业电商"}`。指定准确本品和竞品，完整型号用 `lookup=model`。可传 `conditions` 指定同档安装条件，和 `product_benchmark` 的安装契约一致。已知版本时传 `version`，追问同样沿用型号、条件、版本和原分析编号。

```sh
python ops/client.py --own "$OWN" "$PEER" --lookup sku --channel "$CHANNEL" --iteration-plan --report
```

调用方可保存 `structuredContent.iteration_plan` 为 IterationPlan 1.1。用 `IterationPlan.model_validate_json` 可重读 1.0 和 1.1。程序 `build_iteration_plan(benchmark, pair)` 可直接复用同版 ProductBenchmark 和 CompetitiveComparison，后者保留 CI-04 的单款需求。MCP 由 `read_iteration` 在同一授权快照核对完整参考组并保留上游分析编号。老版记录不具备新校验所需的完整依据，不能作为本次卡片的原件。

| 清单 | 生成依据 |
| --- | --- |
| P1 保留 | 本款核心选购问题已有直接回应，建议保留该用户任务和适用条件 |
| P1 改进 | 本款有直接资料明确达不到调用者指定的安装或取物条件，建议先验证适用场景及样机条件 |
| P2 新增验证 | 同一选购问题、共同关注点、双方原文和同一测试条件都能对齐，且本款已核不满足、对方满足，才验证新增或替代实现。异名先核对 |
| P3 精简验证 | 同一辅助标准存在多个直接回应，候选为验证可否合并实现或操作。各回应的独立收益未确认时保留 |

每条方案包括用户目标、证据 ID、可回查问题、约束及验收条件。候选取舍属于专家推断，厂家原文和选购条件说明其依据。实际使用频率、购买动机、投入产出与生命周期信息需要独立资料。建议正式排期前完成样机、同条件使用测试和可制造性核验。

## 冰箱迭代 1.1

- `source_analyses` 记录 PR-06 本款、CI-04 双方和 CR-06 双品分析编号。点名对手不在参考组内且明确给出条件时，按同版同渠道另读该款 PR-06 并保存编号。分档表缺失时不创建参考名单或同档票数。未指定条件不补机身尺寸。
- `reference_state` 区分 `no_band_table`、`unassigned` 和 `grouped`。前两种停止改款排序，允许列出有独立依据的绝对限制。已分档时按 `reference_scope` 和 `capabilities` 核对完整同档成员及已知票数。少于三款、不到半数或平票均不下多数结论。点名参考款只认该 SKU 的直接结果。
- `obstacles` 保留双方条件、来源和原文。尺寸用 `{"metric":"body_width","maximum":"600","unit":"mm"}` 或同格式的 `body_depth`，单位为 cm 或 mm。完整取物用 `{"metric":"drawer_removal_90"}`。MCP 可一次传三项，口语入口一次只收一个机身轴及取物条件。全组任一失败视为不满足，缺项待核，全通过也不保证实装。
- `alignments` 区分补证、核等效和可试验，`order` 指向四类 `actions` 或 `verify` 对应的待核条件。追问只回同版原答。验证方法与数据限制见[交付记录](../../docs/expert-qa/delivery/PI-02.md)。
