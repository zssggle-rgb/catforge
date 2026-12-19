# PI-02 冰箱产品迭代方案

[单题 Issue #186](https://github.com/zssggle-rgb/catforge/issues/186) · [隔离回放](../../docs/expert-qa/PI-02.md)

通过 `compare_products` 传 `{"own":"A","competitor":"X","view":"iteration_plan","channel":"专业电商"}`。指定准确本品和竞品，完整型号用 `lookup=model`。可传 `conditions` 指定同档安装条件，和 `product_benchmark` 的安装契约一致。已知版本时传 `version`，追问同样沿用型号、条件、版本和原分析编号。

```sh
python ops/client.py --own "$OWN" "$PEER" --lookup sku --channel "$CHANNEL" --iteration-plan --report
```

调用方可保存 `structuredContent.iteration_plan` 为 IterationPlan 1.0。用 `IterationPlan.model_validate_json` 重读。程序 `build_iteration_plan(benchmark, pair)` 可直接复用同版 ProductBenchmark 1.0 和 CompetitiveComparison 1.0，后者保留 CI-04 的单款需求。正常入口按授权发布包计算这两个输入。

| 清单 | 生成依据 |
| --- | --- |
| P1 保留 | 本款核心选购问题已有直接回应，建议保留该用户任务和适用条件 |
| P1 改进 | 本款有直接资料明确达不到调用者指定的安装或取物条件，建议先验证适用场景及样机条件 |
| P2 新增验证 | 双品同关注点中有另一种可查的做法，建议明确差异、核实本款能力并做同标准试验 |
| P3 精简验证 | 同一辅助标准存在多个直接回应，候选为验证可否合并实现或操作。各回应的独立收益未确认时保留 |

每条方案包括用户目标、证据 ID、可回查问题、约束及验收条件。候选取舍属于专家推断，厂家原文和选购条件说明其依据。实际使用频率、购买动机、投入产出与生命周期信息需要独立资料。建议正式排期前完成样机、同条件使用测试和可制造性核验。
