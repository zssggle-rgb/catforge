# 发布通用场景

同一套程序读取品类已获批的[场景审阅包](../scene_groups/README.md)。输入为定义表、逐款场景归属、购买问题与卖点证据、全部 SKU 覆盖表和固定这些文件的清单。发布直接复用厂家引文、已确认的归属，以及已有的 SKU、通用客群和解析卖点页。运行期间无需模型。

| 从哪里查 | 能查到什么 |
|---|---|
| 品类 → 通用场景 | 定义、易混边界、原场景数、去重款数 |
| SKU → 本款解析场景 | 本款场景编号、含义、来源性质、厂家引文及未归类原因 |
| SKU → 通用场景 | 该款的全部获批归属及相应的解析场景编号 |
| 解析场景 → 通用场景 | 每一项归属的逐款明细。复合场景保留各自的适用范围 |
| 解析卖点 → 本款解析场景 | 直接回应的购买问题和选择标准、厂家原句、适用范围、对应的通用场景编码 |
| 本款解析场景 → 通用客群 | 对应场景、购买问题及卖点上的客群，注明直接依据或语境依据 |

按通用场景查某个客群或卖点时，沿同款解析场景展开，并按通用场景编码及购买问题、标准、卖点筛选。用作比较前提的卖点编号保留在证据中。仅有厂家定位、明细中没有对应客群的场景保留其原有归属。

## 品类和部署配置

品类画像配置中的 `scene_graph` 引用共用图名、编码和关系模板。`audience_graph`、`parsed_graph` 及品类事实配置继续指向已有图谱。部署时填写[绑定文件](bindings.example.json)，指定已确认审阅包的 `核对.json` SHA-256、发布版本、事实与两个上游归档目录，以及带预期实例 ID 的团队脑登记。相对路径从绑定文件所在目录解析。

```sh
python3 tools/scene_graph/scene_graph.py build --config "$PROFILE" --bindings "$BINDINGS"
python3 tools/scene_graph/scene_graph.py publish --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/scene_graph/scene_graph.py verify --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/scene_graph/scene_graph.py query --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE" --code "$CODE"
```

`build` 返回不可变归档目录。发布在目标写锁内核对解析图与客群图的当前版本，写入缺少的页和边，读回后切换当前入口。`verify` 从两个方向逐边检查端点及完整证据，再将脑中每款的场景、客群、卖点和零归属与获批 CSV 逐行核对。

查询可用 `--sku`、`--code` 或 `--audience`，也可用 `--sku` 配合 `--scene` 或 `--point`。只查 SKU 时包括未归类的原场景。需要更新时使用新审阅摘要、新 `edition`，将当前批次 ID 填入 `previous`。重建到另一个团队脑时先恢复对应事实、解析和客群图，再修改目标绑定并重放场景归档。业务数据与发布回执留在团队指定的数据目录。
