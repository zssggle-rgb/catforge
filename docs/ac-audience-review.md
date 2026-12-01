# 空调目标客群候选提炼

## 已确认客群的当期归属与卖点关联

复算已定客群时使用以下两个命令。以同一期次测试脑的上一份清单作对照，保留原定义代码和客群名。客群词表只含厂家目标人群表述，逐类配置 `code`、`label`、`label_note`、`definition`、`patterns` 和可选的 `explicit_context`。

```sh
python3 scripts/ac_audience_slot3.py --source "$INPUT_CSV" --rules "$TARGET_RULES" \
  --baseline "$PREVIOUS_MANIFEST" --out "$DIR/memberships.json"
python3 scripts/export_ac_audience_graph.py --input "$DIR/memberships.json" --claims "$INPUT_CSV" \
  --support-rules "$PROMISE_RULES" --review-ref "$REVIEW_REFERENCE" --out "$DIR/graph"
```

第一步仅以本款 slot3 的标签、标题和说明确定归属。保留原句、命中片段、偏移和行 ID；同一 SKU 可以归入多类。单次展示按显式对象优先，再按原文字段、出现位置和稳定代码选取。第二步独立检查本款卖点，零项直接卖点的归属照常入图。原文完全未命中时，型号仍保留在批次，列入 `uncovered_skus`。

测试脑的 `audience_membership_snapshot` 月度页只连接客群定义、型号、slot3 证据、索引和对应的 `audience_claim_support` 页。后者保存有直接承诺的型号及其原文出处。按型号反查可分别筛选这两种记录。输出的《13类客群新旧对照》按集合计算新增与移出，《客群归属变动明细》保存逐款证据。以下章节保留用于复现早期候选提炼与历史批次。

下面两个命令依次生成可供审阅的本地 JSON。第一步逐款处理厂家目标人群槽位。第二步只消费已提取的原文片段，分类定义可在保留第一步结果的情况下修订和复算。

```sh
python3 scripts/ac_audience_review.py extract --source "$INPUT_CSV" \
  --lexicon "$LITERALS_JSON" --period 2026-10 --out "$DIR/evidence.json"
python3 scripts/ac_audience_review.py consolidate --extraction "$DIR/evidence.json" \
  --taxonomy "$CANDIDATES_JSON" --out "$DIR/review.json"
```

输入 CSV 包含型号编码、期次、原表行ID、品牌、型号和目标人群标签、标题、说明。按 SKU 留存各栏原文，重复文本只提取一次，缺失和多种文本有独立状态。每个片段同时保留语义角色、原词、起止偏移量和来源指针。其他卖点栏不参与提取。

逐款审阅时把对象、居住情境、仅被照顾或关注的对象和选购偏好分别记在原词表中。词表形如 `{"明示对象":["租户","长租户"],"选购关注":["电费"]}`。同角色重叠时由左到右优先取更长的字面片段。每批需核对语境、并列选项、歧义和漏词。

跨款归并时填写候选定义，例如 `[{"code":"R1","label":"租住人群","terms":{"明示对象":["租户","长租户"]}}]`。每类按 SKU 去重，输出各品牌型号数、各证据角色的型号数以及每款的原文依据。不同类允许重叠；同一款出现多个对象可表示并列受众。暂未归并的词可在输出中查看。原文、两版规则和两个阶段产物应一并留存，供复算时核对哈希。

本流程只生成待审候选。实际客户身份、购买意愿和市场份额均需各自的证据。分类定义及 SKU 对应关系由产品负责人审阅后，另行决定入图。

## 通用客群与 SKU 对应表

跨款审阅后可将一致的对象含义整理为稳定代码、标准名称、定义和排除条件。例如“租客”和“租户”在租住身份上等义，“长租家庭”还限定了家庭形态和租期，“关注房租”仅是一条关注线索。词典的两类入选表达分别放在 `terms.等义原词`、`terms.含更细限定`。相关词留作复核。可选的 `blocked_prefixes` 可保留相邻词义边界，例如阻止“大户型”在“中大户型”中直接命中。

```sh
python3 scripts/ac_audience_normalize.py --extraction "$DIR/evidence.json" \
  --dictionary "$AUDIENCE_DICTIONARY" --out "$DIR/sku-audiences.json"
```

程序对每个 SKU 的冻结原句回放词典，输出 SKU、客群代码、关系类型和每一处原文位置。每个型号对同一类只计一次。排除性语句中的匹配先留待复核。程序采用人工维护的表达词表，新说法仍需逐款提取、核对语境并补录。覆盖率、具体分类和词义等价都需分别验收。

## 按目标客群、适用场景、关注点分别复核

```sh
python3 scripts/audit_ac_dimensions.py --source "$INPUT_CSV" \
  --definitions "$AUDIENCE_DICTIONARY" --members "$DIR/sku-audiences.json" \
  --rules "$DIMENSION_RULES_JSON" --out "$DIR/independent-coverage.json"
```

此步读取同批 SKU 在目标人群、核心定位、差异化定位和其余商详栏位中的文字。三个维度分别以整批 SKU 为分母。对每款的每个维度，按目标人群栏明示、其他栏明示、原文推导、证据不足四档择一计数，保留每个命中标签的代表原句和字段。旧词典只有“使用方”和“人群或家庭特征”参与客群覆盖。产品主张单独出现时，可以按人工制定的规则生成待审关注点，确认厂家赋予目标用户某项关注需有目标描述支持。

本地规则是 JSON 数组。每条包含 `dimension`（客群、场景或关注点）、`label`、`pattern`（匹配证据短语的正则）和 `scope`。明示规则用 `target`、`claims` 或 `both` 选目标栏、其他栏或两者。推导规则用 `infer_target` 或 `infer_claims`，保留较低证据等级。例如从“为长辈定制的大字按键”可生成长者操作者候选；只写“大字按键”不足以指明受众。原文、当批规则和候选词典留在数据环境，通过输出的摘要校验版本。单款可关联多个标签，覆盖统计仅表示至少有一条符合规则的证据。

### 从选购取舍推导一个客群画像

在上述命令添加 `--profiles "$PROFILE_RULES_JSON"`，用独立的 `--out` 路径保留两版。程序在每个 SKU 的目标描述中寻找受益人、取舍或使用约束，再从本款另一条宣传文字中寻找与之配对的产品设计。两条文字均来自产品方。每类画像有稳定代码、面向人的名称、推导理由及一组可使用的证据对。例如：

```json
[{"code":"HOME_LAYOUT","label":"按居室布局选型的使用者","reason":"有安装约束并有相应的机身设计","pairs":[{"target":"希望节省占地","claim":"可挂墙安装"}]}]
```

每对中的两个条件必须同时命中。只写“卧室”、仅有产品卖点或两个条件分别出自不同型号，都不足以命中这个示例。各类画像可重叠，在每款的 `positioning_candidates` 中保留全部匹配。原缺客群的型号选择一个候选进入“原文推导”档，记录 `supplemented_with`、目标描述与对应卖点的原句、字段、偏移量。一个类别内部按配置的证据对顺序匹配；多类命中时先展示目标描述里先出现的线索，同位置依规则顺序。这个顺序用于展示，群体占比和实际购买动机仍需用户或交易数据验证。

## 单层通用客群

```sh
python3 scripts/ac_audience_segments.py --source "$INPUT_CSV" --rules "$SEGMENT_RULES_JSON" \
  --period "$PERIOD" --expect-skus "$BATCH_SIZE" --min-skus 10 --out "$DIR/segments.json"
```

单层分类直接读取整批 SKU 的目标描述及本款卖点，重新应用本批客群定义。规则沿用上一节的证据对格式。先按 SKU 去重，留下达到门槛的客群，再计算这些类的并集。命令在有遗漏时写出 `uncovered_skus` 并返回失败。每个归属保留两处原句及其来源。

`sku_count` 统计适用该客群的全部 SKU；`display_count` 每款只归一次，可加总核对总数。规则可用 `explicit_context: true` 标记明确适用对象，如原文点名企业采购并给出适用配置。单归属优先选择此类明确对象；同等情况下优先采用核心定位、差异化定位，再依商详槽位顺序；仍相同时按目标描述出现顺序择一。同一款符合的其他客群仍列在其 `memberships` 中。展示位置没有销量或购买意愿权重。

## 将已审阅的客群接入测试脑

```sh
python3 scripts/export_ac_audience_graph.py --input "$DIR/segments.json" --claims "$INPUT_CSV" \
  --out "$STAGING_DIR" --review-ref "$REVIEW_REFERENCE"
```

程序核对原文文件摘要、型号和原表行、全部命中短语、逐类数量和整批覆盖，再生成 Markdown 页和可核对的清单。`--review-ref` 记录已有的测试脑准入依据；省略时沿用输入的审阅状态。只发布清单内列出的页面。相同代码的客群沿用稳定定义页，月份归属分别保存。复跑应核对同址内容和版本，避免覆盖人工修订。

- 从客群出发，读取其定义页的反向引用，选择目标月份的归属页。该页指向适用 SKU 及其两条证据。
- 从 SKU 出发，读取型号页的反向引用，筛选该月的 `audience_membership_snapshot`，按 `segment_code` 获取客群。单次展示归属是适用关系上的属性。
- 月度索引列出每个客群的适用数、去重展示数及归属页。原文页保存目标人群栏，卖点和参数仍复用该测试脑已有的来源页。

在目标测试脑导入清单后，用同一测试脑的原生 CLI，从数据库解析到已有型号页和卖点页的引用。`IMPORT_STARTED_AT` 取本次导入开始前的 UTC 时间，`SOURCE_ID` 取本次导入使用的来源。

```sh
"$TEST_BRAIN_CLI" extract links --source db --source-id "$SOURCE_ID" --type analysis --since "$IMPORT_STARTED_AT" --json
"$TEST_BRAIN_CLI" extract links --source db --source-id "$SOURCE_ID" --type source --since "$IMPORT_STARTED_AT" --json
```

通过原生 `get_links`、`get_backlinks` 分别将客群到型号、型号到客群的集合与清单比对。业务关系由月度归属页及其逐款记录表明，底层使用 Markdown 引用。每条归属记录引用两处来源，即本款的 slot3 原句和本款的相关卖点。标准客群由稳定的 `segment_code` 标识，同一原句可分别支撑多条归属。

### 复核同款的全部卖点

对已确认的客群与型号关系，在导出命令中传入 `--support-rules "$PROMISE_RULES"`。本批归属文件、奥维原表及规则保存在私有数据目录中。省略该参数可复现历史单条证据快照。

规则文件以已确认的客群代码为键，每类包含若干独立承诺。例如 `{"code":"night_lights","label":"夜间减少灯光干扰","target":"睡眠|入睡","claim":"自动熄屏|光感不扰眠","specific":"光感不扰眠"}`。程序先在 slot3 找对应诉求，再在本款其他槽位的肯定表述中逐项核对。可用 `exclude`、`exclude_title` 排除相似词义或其他对象，用 `basis` 要求至少一处有具体支撑，用 `fallback` 标示只在没有更明确承诺时采用的概括。每项承诺保留一处主要出处和所有命中的其他槽位。主要出处排序依次参考具体依据、细化表述、标题主题、定量信息、商详和原文次序。

卖点支持不足的归属仍可按厂家的受众定位查询，状态标记为“待核实卖点支撑”。输出包括 `support.json`（含原句与偏移量）、逐款 CSV、分类统计及可导入测试脑的页面。更新旧月份时先核对原页面摘要，按清单发布变更页，并核验客群反查 SKU 和卖点反查客群。单个 SKU 的承诺数、证据出处数及销量分别统计。

同时传入 `--segment-rules "$REVIEWED_SEGMENT_RULES"` 可复查全部型号与全部已定客群的组合，规则摘要须与原批次相符。已确认名单以外、同时符合厂家人群线索和本款卖点的组合会生成独立的候选清单，供审核后决定是否改变归属。

### 客群关联页共用当期品类卖点名称

卖点维度建入测试脑后，导出使用 `--claim-graph "$APPROVED_CLAIM_GRAPH_DIR" --claim-alignment "$AUDIENCE_POLICY" --support-rules "$SUPPORT_RULES"`。图谱目录是卖点维度发布的 `manifest.json` 和 `pages/`。程序校验批次、逐页摘要和关系数，按 SKU 与原文 evidence_id 读取该槽位全部已归类主题和稳定节点。客群页保留指向原文和主题定义的引用。

“图谱已有名称”记录来源的完整归类。“客群支撑待核对”仅表示现有规则未确认其中哪个主题回应原承诺。即使客群引用词义不符，也完整保留该槽位在卖点图谱的名称。产品页、客群页和复核表都可以据此追溯同一个卖点定义。

#### 复现建图前的候选词表快照

对已有 slot3 归属批次，在上述导出命令同时指定 `--support-rules`、`--claim-catalog`（品类归并词表 TSV）、`--claim-relations`（本款槽位与品类卖点对应 CSV）及 `--claim-alignment`（客群承诺与具体卖点的对应规则 JSON）。保留基础快照，用新的输出目录生成本版。仅将清单中有变化的客群卖点页同步到测试脑。

规则中的 `promises` 按客群和承诺代码列出可以直接回应诉求的具体卖点，可为每个卖点指定当前原句必须含有的表达式。`quote_supplements` 记录同一槽位尚无品类关系、但原句明确说到该具体卖点的表达式。`reject_quote` 按客群和承诺代码排除歧义原句。大类名称从词表读取，逐条核对期次、来源摘要、SKU 及槽位。主要出处和补充出处各自对齐。超出词表的表述保留原句，列为待核对；词义不符的引用单列。客群归属仍可独立查询。
