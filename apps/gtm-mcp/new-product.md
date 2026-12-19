# PI-01 冰箱新品定义候选

[单题 Issue #185](https://github.com/zssggle-rgb/catforge/issues/185) · [隔离回放](../../docs/expert-qa/PI-01.md)

调用 `get_product_value_map`，传 `category_code`、`view=new_product`、准确的基础市场名称以及已发布渠道。可用 `need` 和 `band` 收窄到已发布的需求分组与价带。沿用 `version` 查询同一版；`week` 和 `compare_week` 可指定发布窗口。

```sh
python ops/client.py --category REFRIGERATOR --product-value "$SCENARIO_JSON" --report
```

`SCENARIO_JSON` 只含 `view`、`market`、`channel` 等工具参数。调用方可保存 `structuredContent.new_product_plan`，以 NewProductPlan 1.0 重读。程序 `read_new_product_plan` 直接读取同版结果，`build_new_product_plan` 可接收已经保存的同版上游数据。

直接编排时，CR-04 结果须覆盖所选基础市场的全量战场、授权成员及所选渠道的发布价带。范围不齐时程序会在生成候选前返回错误。

- 候选组合来自同档本品观察缺口或待补证区域，同时要求有对照机型的同款同题证据，给出该市场观察量价和对应战场的竞争参照。先看已有明确观察缺口，再看相同渠道内的观察成交范围。每个价带和需求组保留一个方向，最多三个方向。
- 目标人群、场景、任务、拟议核心价值和对标机型沿直接证据回查。优先验证原核心问题的对应标准。缺核心标准时可将已观察的同题标准列作首轮试验条件，保留原证据角色。
- 观察价带用于选择试验场。关键规格、可选项、暂缓项与验收目的单列。目标零售价、真实未满足程度、成本、制造、合规和经营收益在立项前验证。
