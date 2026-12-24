# 发布品类通用客群

发布输入是业务已确认的[通用客群审阅包](../audience_groups/README.md)。程序沿用事实图的 SKU、厂家目标客群原文页和同批解析卖点页。每个品类只新增一组版本化客群页及相应关系。

| 起点 | 关系 | 依据 |
|---|---|---|
| 品类 | 有通用客群 | 审定的客群编码、名称、定义和边界 |
| SKU | 面向目标客群 | 本款解析客群编号和厂家定位原文页 |
| 厂家目标客群原文 | 厂家原文定位客群 | 同款、同一表行和栏目的完整原句 |
| SKU 的解析卖点 | 直接支撑客群购买理由 | 获批路径的购买问题、选择标准、直接回应的卖点、厂家引文及适用条件 |

前三类业务对象都可以反查客群。仅有厂家定位的 SKU 保留定位和原文关系，直接卖点列表为空。同一卖点对同一客群回应多个购买问题时，一条图关系保存全部证据路径。人数和成交效果不能从这些关系推断。

## 配置与更新

品类画像配置通过 `audience_graph` 引用共用的图名、编码和关系来源模板，通过 `parsed_graph` 和 `category_research_config` 引用已有图配置。执行绑定的字段见 [示例](bindings.example.json)。路径相对于绑定文件。`target` 指向带预期实例 ID 的团队脑登记，来源与目标名沿用事实图配置，也可在部署绑定中指定。

`approved_review_sha256` 是确认时审阅包内 `核对.json` 文件的 SHA-256。该清单固定各交付文件。程序同时核对事实快照、逐款解析文件摘要、每个客群的去重款数和每个解析卖点的厂家引文，再复用原有节点。执行时无模型调用。

```sh
python3 tools/audience_graph/audience_graph.py publish --config "$PROFILE" --bindings "$BINDINGS"
python3 tools/audience_graph/audience_graph.py verify --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/audience_graph/audience_graph.py query --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE" --code "$CODE"
python3 tools/audience_graph/audience_graph.py query --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE" --sku "$SKU"
```

`query --sku` 可附加 `--point`（本款解析卖点编号）或 `--original`（原表证据编号），也可附加 `--code` 限定一个客群。输出包含实际读回的本款型号、客群定义、厂家定位原句、支撑路径、页面地址。所有查询读取指定目标脑的当前版本。

先预览可用 `build`。首次 `publish` 确认目标脑中的解析图仍是批准的版本，核验引用页，写入并读回后切换当前入口。`verify` 从起点和终点分别回读全部关系，核对两端身份及完整证据。同版发布只补缺项。更新时提供新的获批审阅包和 `edition`，将当前批次标识填入 `previous`。迁移团队脑时先恢复相同事实图、解析图，修改目标绑定，用归档包执行 `publish --package` 并核验。
