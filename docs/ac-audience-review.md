# 空调目标客群候选提炼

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
