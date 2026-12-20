# PI-01 冰箱新品定义候选

[单题 Issue #185](https://github.com/zssggle-rgb/catforge/issues/185) · [隔离回放](../../docs/expert-qa/PI-01.md)

调用 `get_product_value_map`，传 `category_code`、`view=new_product`、准确的基础市场名称以及已发布渠道。可用 `need` 和 `band` 收窄到已发布的需求分组与价带。沿用 `version` 查询同一版；`week` 和 `compare_week` 可指定发布窗口。

```sh
python ops/client.py --category REFRIGERATOR --product-value "$SCENARIO_JSON" --report
```

`SCENARIO_JSON` 只含工具参数。下例仅演示调用形状，市场登记名、业务周和渠道必须与授权版本一致。

```json
{"view":"new_product","market":"多门冰箱","channel":"专业电商","week":"26W50","weeks":1}
```

## 保存与复读

- 在请求时用 `read_new_product_plan` 重建基础市场、渠道周表、分档、价值、需求和战场。可由 `NewProductPlan.model_validate` 重读 `structuredContent.new_product_plan`。旧版 1.0 没有同题原文复核结果，不能当作 1.1 的试验建议。
- 直接编排 1.1 时，调用 `project_product_layout(..., proofs=proofs)` 收集 PR-04 的逐条证据，再向 `build_new_product_plan` 同时传 `product` 与 `proofs`。CR-04 必须覆盖所选市场内的完整战场、授权机型及渠道档位。仅用旧版四份投影调用仍走 1.0。
- `review.roster` 包含同市场成员、角色与本周成交证据。`directions` 保留筛选内全部需求价值组合、同档本品、未决机型、直接参照及撤去最高销额参照后的结果。`combined_skus` 与 `combined` 是去重成员和量额。`totals` 分列现款、迭代、新品假设和待核。缺本版分界时 `rules` 为空，方向和候选为空，只提示缺证。
- `examples[].index` 与 `trials` 指向 `directions` 的零起始位置。试验每档每项需求最多展开一种实现，合计不超过三项，按相同顺序保留 `candidates`。其中可以有待核试验，需联读对应方向。先核同题直接回应和原始适用条件，能用现款解决就停止新增。不能将观察价带、厂商主张或样机假设写成可行售价、已验证效果或上市收益。
- 编号追问传原条件、`version` 与 `follow_up={analysis_id,question}`。原问题直接从 `follow_ups` 取，核对返回的 `reply`。换条件必须重查，不能沿用上次的分析编号。

[给经理的示例和反例](../../docs/expert-qa/delivery/PI-01.md)
