# 品类通用卖点入图程序

使用已确认的厂家原文归类结果生成品类通用卖点。每条归属保留本款 SKU、来源表行、栏目、字段、原句、位置和判据。SKU 对某个通用卖点的多条来源合并为一条关系。正反例、定义和去重数量保存在通用卖点页。原文栏没有明确购买利益时仍可查询原文和复核状态。

## 输入和部署配置

品类画像配置的 `common_claim_graph` 引用公共命名模板，`category_research_config` 提供项目、品类和事实配置。可选 `common_claim_knowledge` 指向本品类的行业映射，每条明确引用已有行业节点的类型、名称和适用范围。接新品类时沿用程序，配置该品类的输入与映射。

发布绑定示例见 [bindings.example.json](bindings.example.json)。相对路径从绑定文件所在目录解析。把上游审阅结果的 `核对.json` 文件 SHA-256 填入 `approved_review_sha256`，以固定此次获批的输入。该文件记录候选表、逐栏核对、原文关联及粗组去向的摘要。程序重新对照事实包，检查逐栏范围、归属、原句位置和去重数。`edition` 指定新版本，更新时在 `previous` 填当前版本的批次标识，并保留前版归档。新包记录定义编码及原文归属的增删数。

目标部署登记 `target` 固定团队脑实例 ID。脑名和来源沿用品类事实配置，可通过 `expected_target_name` 和 `source_id` 指定新部署。行业映射使用 `industry_package` 中的准确版本；同栏回查可配置 `parsed_package`，查询时核对其当前入口和事实快照。

```sh
python3 tools/common_claim_graph/common.py build --config "$PROFILE_CONFIG" --bindings "$BINDINGS"
python3 tools/common_claim_graph/common.py publish --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/common_claim_graph/common.py verify --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/common_claim_graph/common.py query --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE" --code "$CLAIM_CODE"
python3 tools/common_claim_graph/common.py query --config "$PROFILE_CONFIG" --bindings "$BINDINGS" --package "$PACKAGE" --sku "$SKU" --original "$ORIGINAL_ID"
```

查询可以只指定 SKU，或组合 SKU 和通用卖点编码。结果按厂家原文栏分别列出归属及精确引文、同栏解析项及各自的本款属性。一个原文栏含多项承诺时，同栏解析列表只表示共同出处。每个参数随原解析项返回。客群、场景、任务等后续维度可以继续引用同款解析项及其已有证据。

首次发布先核对外部事实页及行业页，再写版本化节点和边，通过读回后切换当前入口。独立 verify 逐边对照起点、终点、关系和证据。重复发布只补齐缺项。迁移时先恢复事实图、引用的行业图，再用归档包重放本图；若要展开同栏解析，再恢复对应版解析图。归档与真实业务数据保存在获准的项目数据目录。
