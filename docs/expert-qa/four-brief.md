# 小奥的四项研究简报

沿用 [#152](https://github.com/zssggle-rgb/catforge/issues/152) 的四个问题和已有图包。先集成竞争题，再接入产品和消费者画像，分别按原题验收。

| 问题 | 原工具、视图和下游可复用内容 |
| --- | --- |
| CR-05 | `analyze_new_competitor_impact` 传 `view=both`，指定 own 或 competitor。[选购关系](../../apps/gtm-mcp/src/catforge_gtm/relation_study.py) 保留方向、任务、条件、原榜和缺口。核对指定一对时以竞品为起点，在原问中保留两款 |
| CR-06 | `compare_products` 传 `view=competitive_comparison` 和双方型号。[双品取舍](../../apps/gtm-mcp/src/catforge_gtm/pair_study.py) 复用共同关注点、测量方向、同渠道量额和固定样本，单独说明商品选择与成交表现 |
| PR-05 | `get_sku_profile` 传 `profile_type=product_definition`。[产品定义](../../apps/gtm-mcp/src/catforge_gtm/profile_study.py) 沿用核心组、配套卖点和品牌背书，点名承诺时先核对证明材料 |
| CI-04 | `get_sku_profile` 传 `profile_type=consumer_demand`。[消费者需求](../../apps/gtm-mcp/src/catforge_gtm/profile_study.py) 从已有客群、场景、任务、选择标准读同题回应。缺少资料时保留未知 |

## 读取与交付

```json
{
  "sku": "品牌和完整型号",
  "lookup": "model",
  "profile_type": "consumer_demand",
  "compact": true,
  "plan": true,
  "prompt": "品牌和完整型号主要解决什么收纳需求？"
}
```

- 提供 `prompt` 时保留原问中的单位和条件。普通调用方可去掉 `plan`，直接展示 `manager_report`。两项均未指定时保留原有调用结果。
- `method_version=1.3`。程序按需选出必须交付的观点、依据、反证和缺口，生成 `headline`、`sections`、`options`、`next_checks` 和最多三条 `follow_ups`。问题无法支持追问时允许空列表。
- [受控交付](../../tools/openclaw/manager-answer/contract.mjs) 只从本轮工具回执取得正文和选项。原有 Skill 选择补充、建议及首个追问。非法选择回到同范围默认稿，无法绑定本轮回执则停止交付。选款保留原问及版本，双边歧义依次选择。使用范围按飞书账号、会话、话题、发言人和最新卡片隔离。
- 再传 `with_evidence=true`、相同参数和 `version` 可从 `record` 取得原研究，`evidence_paths` 指向该完整响应中的字段。以 `scope`、`version`、`source_analysis_id` 核对来源，保留简报的 `analysis_id`。追问须绑定原参数、版本、简报编号和原题。
- 同一图包的冰箱每题选三组型号或型号对。每组主问和改问各在三个新会话提问。只提供自然语言，核对实际技能、工具与完整答案。独立对照选购关系、产品分组、需求标准和周成交。单列选错题、工具失败、默认回退和卡片测试。各题 Issue 区分隔离测试、合并、部署及真人验收。
