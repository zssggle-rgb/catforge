# 冰箱品类图与专家服务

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
