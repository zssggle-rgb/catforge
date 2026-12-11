# 批次绑定与审阅包

在同一份部署配置中指定输入、品类定义、输出及可选的逐条复核文件。路径相对于配置文件。空调的候选表达规则保存在仓库 `configs/sku-profile/common-selling-points/air-conditioner.json`。其他品类独立维护定义。

```json
{
  "version": "1.0.0-candidate.1",
  "coarse": "groups/original-release",
  "definitions": "category-benefits.json",
  "decisions": "batch-review.json",
  "output": "candidate-output",
  "review_examples_per_group": 6,
  "max_categories": 50
}
```

品类定义文件包含 `project_id`、`category_code` 和 `categories`。每项给出 `code`、`name`、`definition`、`contrast`（易混类别编码）及 `pattern`（能证明此利益的原文表达式）。可用 `requires_context` 在整栏寻找必要的对象或条件，`exclude` 排除引文中的其他含义，`exclude_row` 排除标题显示为其他对象的原文。换批次可沿用定义，复核新表述后再修订；换品类先审阅该品类的实际粗组。

逐条复核文件的 `source` 为 `prepare` 返回的成员表 SHA-256。`decisions` 数组支持 `add` 和 `remove`，每条含 `row`（SKU/原文编号）、`code`、`action`、`reason`。增加关联时还须给出 `field`（原文说明或原文标题）和逐字引用的 `quote`。`dispositions` 可将整栏设为零关联，值选“配置或技术证据”“品牌或认证背景”“无具体购买利益”或“购买利益待判”。第一到三种是已核对的保留原文，第四种是待定；未经处置的未匹配项为“待审原文”。整栏零关联决定优先于表达式命中，不能同时人工添加关联。`examples` 可按候选编码指定有真实关联的本批代表原文。

输出包含候选表、逐栏核对、逐条原文关联及粗组去向。读取整包时核对 `核对.json` 中的文件摘要。该清单记录输入、定义、复核文件与程序摘要。候选表的关联数按（SKU、原文栏、候选）去重；跨类一栏多条，SKU 数在每项内单独去重。引文中的数据代表厂家声明。证据等级说明通过何种方式建立关联，未校准为统计概率。
