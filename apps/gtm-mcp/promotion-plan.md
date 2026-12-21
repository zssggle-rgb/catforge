# PS-02 单渠道促销方案

[问题 #189](https://github.com/zssggle-rgb/catforge/issues/189) · [能力登记](../../docs/brand-manager-expert-capabilities.md#ps-02)

为同一渠道选择 1–5 款授权我品，明确目标、优惠组合、活动时长、商家投入及对同门成交的观察指标。程序读取同版 PS-01 单品基线和 BA-04 组合成交，按最近四周的观察值折算适合活动长度的对照基准。

### 先筛选候选款

本轮两条路径都用 `get_market_size`、`view=promotion_plan`、固定授权 `version`、`weeks=4` 和单一 `channel`。下面是参数示意。版本和事实主品牌均须来自本次授权，不能把示例直接用于实际活动。

```json
{
  "category_code":"REFRIGERATOR", "view":"promotion_plan", "channel":"专业电商",
  "version":"<本次授权版本>", "weeks":4,
  "promotion_selection":{"brand":"<主品牌原名>","objective":"volume"}
}
```

选款只读 BA-04。回执 `promotion_selection`（PromotionSelection 1.0）的 `members` 覆盖该主品牌授权本品，`candidate_skus` 与 `excluded_skus` 无交集且合起来等于全名单。每款给两期量额、成交行、理由与证据。按最近四周和相邻前四周同款齐报的实际量额比价。冲量时优先看减量且均价未降的款，同级按绝对变动、当期销额降序、SKU 升序。均价已降仍减量时先查可售与权益。库存和获客仅列核查项。零基期不算增速，销量缺报保留未知。

### 确认参加款后单独试算

重新核对每款参加或对照身份及本次优惠简报。下列授权编码和金额仅作模拟。`promotion_selection` 与 `promotion_brief` 必须二选一。旧版简报仍可省略 `weeks`，成交窗固定四周。

```json
{
  "name":"get_market_size",
  "arguments": {
    "category_code":"REFRIGERATOR", "channel":"专业电商", "view":"promotion_plan", "weeks":4,
    "version":"<本次授权版本>",
    "promotion_brief": {
      "objective":"inventory", "duration_weeks":2, "seller_budget_cny":"5000",
      "items":[{"sku":"A","sibling":"B","page_price_cny":"2099","regular_hand_price_cny":"1999",
        "can_stack":true,"discounts":[{"mechanism":"shop_coupon","amount_cny":"100","seller_cny":"100"},
                                      {"mechanism":"platform_coupon","amount_cny":"50","seller_cny":"0","platform_cny":"50"}]}]
    }
  }
}
```

取 `structuredContent.promotion_plan`（`PromotionPlan` 1.0）和中文审核稿。输入用授权 SKU，目标选择 `traffic`（获客试行）、`inventory`（库存周转）或 `volume`（销量测试）。每个优惠填相对于常规到手价的新增减免和拟定承担额，保留页面标价、常规到手价、活动试算到手价、历史实际成交四种口径。有多份减免时须已确认叠加规则，未确认时保留到手价待核。授权 CLI 可用 `--category REFRIGERATOR --market-size '<arguments 中去除 category_code 的 JSON 对象>'`。

计划按 1–4 个完整业务周安排。以折算的观察销额除以活动试算价并向上取整，得销额持平的销量门槛。已知各优惠的每单商家承担时，可据门槛试算商家费用并与传入预算对照。该口径用来审核试行规模，实际分账、毛利与销量反应须另核。对指定同门核对价序，实际外溢需同期成交和独立证据。活动期间观察量价、费用和价序，触发预警暂停，结束后复核恢复常规条件。

研究程序用 `read_promotion_plan` 复用同版输入，或用 `build_promotion_plan` 直接重算已保存的 `Portfolio` 和各款 `PriceAdjustment`。可重读 JSON 后带回相同 `version` 与计划参数进行复查。

同级 `promotion_review`（PromotionReview 1.0）按 `items` 原顺序给出逐款 `variants`。每项 `splits[].index` 从零开始指向本款优惠。直减、店铺券、平台券各最多一项。多项仅在 `can_stack=true` 时合算，互斥或未知分别试单券，禁止累计不同方案。同种互斥券、分段满减、跨笔核销或部分可叠要拆成独立确认的合法组合。文字条件只作假设。出资按每台人民币元、精确到分，`seller_cny/platform_cny/brand_cny/other_cny` 分别是商家、平台、品牌、其他方消重后的金额。合计不得超过面额，`unassigned_cny` 保留待核余额，比例须先核定尾差归属。声明零与未填分开。

同渠道四周齐报且量额为正时，基准销额按活动周数折算，四舍五入到分。常规和活动门槛分别向上取整，增量相对折算观察销量。逐款门槛乘已知单件商家投入，再合计全单。缺商家分摊或门槛时不报完整费用，已知小计超过预算仍预警。单款已知单位投入为正时给预算可覆盖的最大核销数，多款共用预算不重复分配。双款参促按各自常态与活动价比，缺同场价格不能沿用历史价。未参促同门只看同期成交参照。
