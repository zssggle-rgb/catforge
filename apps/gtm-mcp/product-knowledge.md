# T2 共用产品知识读取

[#75](https://github.com/zssggle-rgb/catforge/issues/75) 延伸 [#66](https://github.com/zssggle-rgb/catforge/issues/66)。T7 从本款了解产品主张、购买问题、原文如何对应，可以加我方组合。T8 独立取我品和竞品，完整保留双方的题目。二者均为进程内函数。现有 T4 工具、参数及输出不变。

## 配置已发布数据

服务端持有私有清单。沿用 [T4 清单](README.md) 的事实目录、验收回执和授权规则。缺省模式 `ranked` 仍要求周期、算法、竞品和至少一个榜。仅供 T7/T8 读取时显式指定 `"mode": "products"`，不提供榜单，可以省略周期、算法及竞品。此模式不启动仅供 T4 的 HTTP 进程。下面用占位符说明字段，摘要须使用发布方核定的真实值。

```json
{
  "mode": "products",
  "scope": {
    "instance": "<验收回执的 brain_id>",
    "source_id": "<source>",
    "project_id": "<project_id>",
    "category_code": "<category_code>",
    "snapshot": "<事实 batch_key>",
    "fact_manifest_hash": "<事实清单规范 JSON 的 SHA256>"
  },
  "grant": {"own": ["A", "B"], "competitors": ["X"], "evidence": true},
  "facts": "facts",
  "facts_verify": "facts-verify.json",
  "knowledge": {
    "parsed": {
      "graph": "<发布图代码>",
      "current": "parsed/current.json",
      "verify": "parsed/verify.json",
      "package": "parsed",
      "manifest_sha256": "<已验收版本的清单摘要>"
    }
  },
  "field_dictionary": "field-dictionary.json"
}
```

`knowledge` 中每项采用相同绑定。路径相对清单目录或由服务端指定。只接收可信发布方提供的文件。当前入口保存已发布页面末尾的 JSON，含 graph、entry、version、batch、manifest_sha256、review_status。回执必须标明 verified、is_current、current_entry、entry、来源和实例。语义包读取 manifest.json、nodes.jsonl、edges.jsonl、review.json、fact-references.jsonl。最后两份仅用于定位和完整性检查。字段字典可选，须与解析卖点发布时锁定的原文件摘要一致。

| 绑定键 | 可读内容 |
|---|---|
| parsed | 本款解析卖点、原文摘录、参数关系 |
| claim | 通用卖点、原始栏位与映射依据 |
| audience | 客群、目标人群原文及其关系。单独绑定时不提供解析卖点支撑 |
| scene、task | 本款与通用的使用场景、任务 |
| criterion | 本题选择标准、条件及通用关注点 |
| battlefield | 产品分组、全部本款问题与角色、直接回应、战场成员依据、候选价值驱动因素 |
| industry | 战场依赖的行业版本，只核验入口、回执和清单，不向下游传递行业研究材料 |

绑定的图包必须同时提供其 upstream 内声明的依赖。客群图单独声明的 parsed_manifest 和 parsed_entry 在两包齐备时检查。上游文件摘要、SKU 归属或引文不符拒绝加载。发布方同步实际当前入口，新版本原子替换清单并重载。已加载快照在每次调用前后检查受信文件，本地入口未同步的远端变更不会被自动感知。

## 回放单款与双款

在已有依赖的隔离环境中，向以下示例传入私有清单路径和三个已授权的完整型号。只做单款读取时省去组合与对手相关行。不得将真实业务包、私人清单、明文样本或凭据提交到仓库。

```python
from pathlib import Path
from catforge_gtm.catalog import Selector
from catforge_gtm.knowledge import read_market_members, read_products, read_t7, read_t8
from catforge_gtm.release import load_release

def replay(path, own_model, sibling_model, other_model):
    snapshot = load_release(Path(path))
    a = Selector(role="own", value=own_model, lookup="model")
    b = Selector(role="own", value=sibling_model, lookup="model")
    x = Selector(role="competitor", value=other_model, lookup="model")
    solo = read_t7(snapshot, a)
    group = read_t7(snapshot, a, portfolio=(b,), version=solo.version)
    pair = read_t8(snapshot, a, x, version=solo.version)
    reverse = read_products(snapshot, [x, a], version=solo.version)
    sku = snapshot.catalog.resolve_sku(a)
    assert solo.products[sku] == group.products[sku] == pair.products[sku]
    assert pair.products == reverse.products
    for item in pair.products.values():
        for m in item.memberships:
            if m.field:
                result = read_market_members(snapshot, field=m.field, version=solo.version)
                assert m in result.members
    return solo, group, pair
```

- `Selector` 默认按编码。按完整型号查保留后缀，多解改用编码。无权限与未入图统一返回未找到。先核对全部对象，再返回每款的结果。按 SKU 去重，保留输入顺序。
- 每份结果携带版本、范围和原包版本。产品的 `identity` 只放身份，`materials` 保留原文、参数、栏目、商详位置、原表和行。参数解释按 `label` 查 `parameters`，保留原始单位和待核状态。厂商声明不作实测。
- `questions` 按本款题号列出。同一题可以有多条 `paths`，通过 `position` 和 `criterion` 定位选择标准。按 `relations` 的 source、target 连接身份、材料的 evidence_id、问题及 `definitions` 中的 node。保留一条原文支撑多个问题的关系。同号跨款没有对应含义。双款按各自问题展开，共同代码只提供可比线索。候选驱动因素保留选择假设和验证状态。
- `memberships` 的基础市场与战场成员分开。查市场传 market 名称，查战场传 field 编码，二选一。只返回授权子集，可以传 selectors 进一步收窄。未覆盖对象见 missing_skus。不要以可见成员数推断全市场总量。没有战场归属的题仍在 questions 中。
- 列表可用 `read_products(snapshot, [a], sections=frozenset())` 只查身份，或选 materials、semantics。返回的 sections、covered、gaps 区分未展开、已读、未绑定、该款缺失和证据隐藏。默认隐藏证据。关掉 evidence 时原文、派生关系、题目和市场明细均不可见。
- 销量、价格、消费者评论、跨款改选判断与经营评价由其他模块承接。T2 不请求模型、不重做画像、不修改图谱。未绑定榜时仍可读产品。榜单另按 T3/T4 的原名次与范围解释。

## 验证与回退

执行 [GTM MCP 测试](README.md#模块及验证)。离线测试在合成事实图上覆盖同题多款、未入场、单侧缺图、无榜、授权、混版、原文核对与 T4 兼容。现场只读复核时独立检查当前入口和原生双向关系，比较本款问题、分组、候选因素的节点集合以及战场编码、角色和直接依据。回退可切回原版只读进程及原 ranked 清单，不迁移数据。
