# PS-02 单渠道促销方案

[问题 #189](https://github.com/zssggle-rgb/catforge/issues/189) · [能力登记](../../docs/brand-manager-expert-capabilities.md#ps-02)

为同一渠道选择 1–5 款授权我品，明确目标、优惠组合、活动时长、商家投入及对同门成交的观察指标。程序读取同版 PS-01 单品基线和 BA-04 组合成交，按最近四周的观察值折算适合活动长度的对照基准。

```json
{
  "name":"get_market_size",
  "arguments": {
    "category_code":"REFRIGERATOR", "channel":"专业电商", "view":"promotion_plan",
    "promotion_brief": {
      "objective":"inventory", "duration_weeks":2, "seller_budget_cny":"5000",
      "items":[{"sku":"A","sibling":"B","page_price_cny":"2099","regular_hand_price_cny":"1999",
        "can_stack":true,"discounts":[{"mechanism":"shop_coupon","amount_cny":"100","seller_cny":"100"},
                                      {"mechanism":"platform_coupon","amount_cny":"50","seller_cny":"0"}]}]
    }
  }
}
```

取 `structuredContent.promotion_plan`（`PromotionPlan` 1.0）和中文审核稿。输入用授权 SKU，目标选择 `traffic`（获客试行）、`inventory`（库存周转）或 `volume`（销量测试）。每个优惠填相对于常规到手价的新增减免和拟定承担额，保留页面标价、常规到手价、活动试算到手价、历史实际成交四种口径。有多份减免时须已确认叠加规则，未确认时保留到手价待核。授权 CLI 可用 `--category REFRIGERATOR --market-size '<arguments 中去除 category_code 的 JSON 对象>'`。

计划按 1–4 个完整业务周安排。以折算的观察销额除以活动试算价并向上取整，得销额持平的销量门槛。已知各优惠的每单商家承担时，可据门槛试算商家费用并与传入预算对照。该口径用来审核试行规模，实际分账、毛利与销量反应须另核。对指定同门核对价序，实际外溢需同期成交和独立证据。活动期间观察量价、费用和价序，触发预警暂停，结束后复核恢复常规条件。

研究程序用 `read_promotion_plan` 复用同版输入，或用 `build_promotion_plan` 直接重算已保存的 `Portfolio` 和各款 `PriceAdjustment`。可重读 JSON 后带回相同 `version` 与计划参数进行复查。
