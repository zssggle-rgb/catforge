# 发布品类价值战场

本程序读取业务确认的基础市场、战场目录、成员和逐题审阅明细，以及同批事实、SKU 画像和已经发布的维度图谱。可在没有 LLM 的环境重放。

## 配置与运行

品类配置的 `market_battlefields` 指向细分市场规则，`battlefield_graph` 指向图名、图编码与关系来源配置。复制 `bindings.example.json`，填写获批《核对.json》的 SHA-256、版次、输入包、市场报告、输出目录及登记的目标脑配置。绑定中的相对路径以绑定文件所在目录为准。其他品类复用同一入口。

```sh
python3 tools/battlefield_graph/battlefield_graph.py build --config "$PROFILE" --bindings "$BINDINGS"
# PACKAGE 取 build 回执里的 package
python3 tools/battlefield_graph/battlefield_graph.py publish --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/battlefield_graph/battlefield_graph.py verify --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/battlefield_graph/battlefield_graph.py query --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE" --sku "$SKU" --code "$FIELD"
```

单独给 `--sku` 可查一款所属的多个战场，单独给 `--code` 可查该场成员。查询返回最强角色、原购买问题和支撑该次入场的具体标准、卖点、厂家引文及比较前提。

## 关系与证据

| 从哪里查 | 能查到什么 |
| --- | --- |
| 品类 → 基础市场 → 价值战场 | 规格口径、实际型号的属性、战场优先问题与成员规模。图谱入口引用行业图中本次市场报告实际采用的研究记录。 |
| SKU ↔ 战场 | 每款每场一条归属，保留最强角色与所有入场理由。战场之间可查共同成员。 |
| 战场 → 购买问题 → 本款选择标准、直接卖点 | 战场关系保留 SKU、角色、题号、题内序号、关注点与卖点编号。比较前提和条件待核分开存储。全部已扫描问题和缺口均可从 SKU 查到。 |
| 购买问题 → 客群、场景、任务及回应产品分组 | 仅沿本题的本款编号连接。复用已有通用客群、本款场景、任务和选择标准页，后者可继续查通用场景、任务和关注点。 |
| SKU → 价值主张、配套卖点分组 → 解析卖点 | 解析卖点沿已有关系查厂家原文及有据可查的本款属性。候选价值驱动因素保留原验证状态，可回到购买问题、产品分组及直接、前提卖点。 |
| 同渠道可比记录 → 两款 SKU、共同战场、各自当期价格事实 | 保留期别、渠道、实际价格和价格关系。缺价格仍可归入战场。竞品排名由后续程序计算。 |

同一版次和确认摘要可以重复发布。更新输入时重新生成并确认审阅包，用新 `edition` 和当前 `previous` 批次发布。更换目标脑时，先恢复事实、行业、解析卖点、客群、场景、任务、关注点对应的同版包，再向登记的新目标重放本包。程序校验目标脑身份、上游当前版本和引用页摘要，成功后更新当前版本入口。

`verify` 对照获批明细读回成员、战场定义、全部购买问题及依据，再按两种方向逐边核对端点和证据。运行回执与发布包留在部署目录。
