# 品类图与专家服务

## 多品类清单

[跨品类验证 #350](https://github.com/zssggle-rgb/catforge/issues/350) 使用隔离实例。不同品类可以分别切换。正式环境保持原绑定，完成该品类的业务验收后才纳入清单。

1. 用原始授权快照启动只读候选实例。将 `CATFORGE_CATEGORY_REGISTRY` 指向不可变清单，`CATFORGE_CATEGORY_REGISTRY_SHA256` 取清单原始字节摘要。旧单包与单份复核环境变量须同时撤下，未使用清单时仍支持原配置。
2. 清单为 JSON 对象，`schema` 取 `category-registry-v1`。`entries` 每个品类仅一项。用原授权的 `project_id`、`category_code`、`instance`、`source_id` 和参数字典中的 `parameter_source`（取 `source_table` 原值）确定来源。`edition` 为该品类图的版次。`pack` 指向 manifest，选填的 `review` 指向该版的比较复核文件。两者均含绝对路径 `path` 与文件摘要 `sha256`。
3. 先从原始快照加载候选，逐品类检查主榜、授权产品、参数出处、成交周次和版本。1.2 读取旧合同。1.3 使用相应授权包，无包品类只提供已支持的查询。候选中任何一项错版或越权时拒绝该批装载，保持在用实例。
4. 回退时复制上一份清单中的对应条目，或删除首次接入的条目。保存为新文件，重新计算摘要，从原始快照重新加载。验证其他品类的版本与查询内容不变。不要覆盖在用清单，不要在已经投影的对象上叠加新包。

[变更跟踪 #336](https://github.com/zssggle-rgb/catforge/issues/336) · [对外接口 1.3](public-api.md) · [专家能力登记表](../../docs/brand-manager-expert-capabilities.md)

## 开发人员怎样查

对外客户端继续按 [1.3 使用说明](public-api.md)初始化并携带版本头。没有版本头及显式 1.2 的请求继续使用旧合同。配置图包后，1.3 冰箱研究改用指定版本的品类图。两个版本共用原有授权和周成交数据。请勿把不同合同的 version、analysis_id 或会话 ID 互换。

例如要看一款我品应跟踪谁，调用 `analyze_new_competitor_impact`。示例中的 A、X 是占位编码，实际调用请填授权清单里的编码。

```json
{
  "category_code": "REFRIGERATOR",
  "own": "A",
  "view": "both",
  "detail": "full"
}
```

| 问题 | 读取位置 | 解释 |
| --- | --- | --- |
| 我品主要跟踪谁 | `data.related_competitors` | 按本款跟踪顺序显示。过滤权限及 top_n 后保留原名次，从完整返回的 rankings 读取名次。 |
| 谁反过来跟踪我品 | `data.relations.rankings` | 以 sku 关联。own_status 为 matched 时读取 own_rank。competitor_status 为 matched 时读取 competitor_rank。两方独立，只有反向关系时不得补进我品主榜。 |
| 哪些型号存在更宽泛的联系 | `data.relations.choices` | 读取 basis 和两个方向标记。可与主榜重叠，不要把两组数量相加。 |
| 从某款竞品反查 | 改传 `"competitor":"X"`，移除 own | `data.related_own` 是本次视图可见的我品集合。own_skus 可限制责任范围。看我方哪些款主动跟踪该竞品，请筛选 own_status 为 matched 的记录。 |
| 指定两款比较 | `compare_products` 传 own、competitor 和 `view=competitive_comparison` | 先看 summary 和 report.findings 里的方向与依据。report.sections 逐项列厂家引文和同渠道成交。指定比较不自动建立竞品关系。 |
| 看单款定位及经营 | `analyze_key_product_performance` 传 own 和 `view=diagnosis` | 经营数据取周成交。产品所在市场、主打与可选主题、厂家依据和缺口随报告返回。 |

在该图版下，auto 和 rankings 查询主要跟踪及反向关系，choices 单查广义关联，both 同时返回。choices 单查时，产品列表随广义关系返回。dynamics 沿用周成交观察，关系和名次本身不足以判断是否转单。简报只展示主要结果，完整结构需要 detail=full。展开已有简报时同时带上原条件、版本和分析编号。

## 比较依据与补充复核（#242、#176）

图谱原判、按标准回查的两份资料、经营推断分别记录。主榜方向只在本款选择标准有直接回应、同款卖点和原文能互证时提取。未排入、未召回可以补查。原判为撤回、待核或判读无效的行不能借此升级。资料可以分别展示，共同标准不证明效果或支付意愿相同。

在隔离目录中用同版服务的 Python 环境执行 `tools/category_pipeline/export_comparison_review.py RELEASE MANIFEST SHA256`。三个参数分别指向周数据发布清单、品类图包清单和预先核定的图包摘要。标准输出是本品主要方向的待核材料。用已登记的 OpenClaw 运行身份执行 `node tools/category_pipeline/review_routes.mjs OPENCLAW_ROOT`，从标准输入读取这些材料，标准输出单独封存。两次新会话交换材料位置，分开判断利益和反例。两次都同意方可采纳，任一只支持部分就收窄，冲突或无答留待核。日志记录批次和调用量。不要将模型答卷、材料或服务配置入库。

用 `CATFORGE_PAIR_REVIEW` 和 `CATFORGE_PAIR_REVIEW_SHA256` 同时指定候选复核文件和独立核定的摘要，加载时校验项目、品类、图版、证据和方向。复核文件进入问答版本，变更需重新装载。不配置时仍可按题展示两侧资料，未核对项保留状态。调用 `check_comparison_review.check_release(snapshot, basis["profiles"], differences)` 从原始图层独立复验并列出剩余方向。对照旧版须分别报告原有双引文、补充一致、部分相通和待核，不可将覆盖数视为效果判断通过率。

待核关联按购买问题与卖点的组合排除。有其他关联待核时，只有同款、同购买理由、同标准、同原始证据的独立直接路径可以参与首屏候选。资料冲突、结论分歧和证据撤回仍阻断推荐。对多条件比较，逐项标明当前两侧引文未说明的条件。首屏试验只提供可验证的假设，投放前仍需核实实际配置。

## 小奥怎样复用

- PR-05、CI-04 用 `get_sku_profile` 分别传 product_definition、consumer_demand。通过产品主张、同题选择标准、直接回应的卖点和原文核对重点。实际购买动机和体验仍需消费者证据。
- CR-05、CR-06 分别调用竞品关系与双品比较工具。小奥按原 Skill 加 `compact=true`、`plan=true` 及当轮原问 `prompt`。用返回的编号选择已核对段落，不自由改写数值和结论。
- 复核时再传 `with_evidence=true`。从 `record.category` 读 edition、manifest_sha256、授权对象及依据，按 `evidence_paths` 查原文。经理报告只展示业务内容。缺项保留待核。

## 隔离回放

服务进程可设置 `CATFORGE_CATEGORY_PACK` 指向只读 manifest.json，同时设置 `CATFORGE_CATEGORY_PACK_SHA256` 为发布方给出的清单字节摘要。两个变量都不设置时沿用旧版。只配置一项、摘要不符、文件缺失、项目或品类不符时拒绝装载。正在使用的图包发生变化后，请重新核验和加载。不要把建图目录指针或访问凭据传给调用方。

以下示例只在已授权的隔离环境内读一个品类，无需启动 HTTP 服务、调用外部模型或发送飞书消息。RELEASE 指向已校验的冰箱 release.json。OWN_SKU 由测试清单提供。

```python
import os
from pathlib import Path
from catforge_gtm.category_pack import configured
from catforge_gtm.expert_dispatch import CategoryImpact, dispatch
from catforge_gtm.release import load_release

code = "REFRIGERATOR"
sources = configured({code: load_release(Path(os.environ["RELEASE"]))})
snapshot = sources[code]
assert snapshot.category_pack is not None
sku = os.environ["OWN_SKU"]
model = snapshot.catalog.view(sku).model
request = CategoryImpact(
    category_code=code, own=sku, view="both", compact=True, plan=True,
    with_evidence=True, prompt=f"冰箱 {model} 的主要竞品有哪些？为什么？",
)
result = dispatch(sources, request)
assert result.record["category"]["edition"] == snapshot.category_pack.edition
print(result.manager_report)
```

多品类服务使用已有入口。对外服务交给 public_application 原始快照集合，它内部独立绑定 1.3。小奥通过 collection_application 绑定同一图包。禁止将已经替换了专家语义的快照传入旧版公共注册表。

[图包与合同测试](tests/test_category_pack.py)使用合成图，覆盖授权裁剪、摘要、换版、单向跟踪、消费者同题归属和 1.2 隔离。[小奥回执测试](tests/test_category_receipt.py)在已有 Node.js 的环境再用真实的 verifyBrief 检查格式。程序检查与 OpenClaw 业务验收分别记录。
