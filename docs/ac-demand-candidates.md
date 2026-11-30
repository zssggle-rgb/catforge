# 空调场景、用户任务和关注点候选

输入为单一月份奥维线上空调已选 SKU 的定位与卖点导出，含型号编码、品牌、原表行 ID、期次、型号及各槽位原文列。用标准库分两步执行，输入数据及逐款商业原文保留在授权目录。

```sh
python3 scripts/ac_demand_candidates.py collect --source "$source_csv" --period 2026-10 --out "$review_dir/逐款原文.json"
python3 scripts/ac_demand_candidates.py propose --statements "$review_dir/逐款原文.json" --rules scripts/data/ac_demand_candidates_v1.tsv --out "$review_dir"
```

第一步保留每款各槽位的分句及字段位置。逐款阅读这些片段、归纳同义需求后，编辑 TSV 中的分类定义及边界，再用第二步回查全批。每项任务须在同一段证据中出现指定场景和用户想达到的结果。关注点按目标人群原文明示的偏好提取。场景与任务的依据可以来自定位或卖点，来源角色分别保留。

输出包含各类定义、SKU 数和品牌数，完整逐款归属及可追溯原文。计数按类内不同 SKU 去重，字词偏移相对于原始字段的 Unicode 字符位置，右端不包含。分维度保留本轮未匹配型号。manifest.json 记录输入、规则和输出摘要，读取时可复核每个文件。每一轮候选保存在独立目录，提交产品审核后再另行处理入图。表中出现的品牌数用于观察复现范围，厂家表述不能直接推定消费者实际购买原因、销量或支付意愿。

当前场景业务表使用 15 类候选。相对 19 类版，合并房间与布局、酷暑与严寒、养宠或有花粉粉尘、开关机与人员出入这四组。每类内同一 SKU 只计一次，并保留具体情形及来源句。只写养宠的 SKU 仍须另有证据才能归入净化或过敏相关任务。历史六类、十九类规则可分别按 v2、v3 文件复算。

```sh
python3 scripts/compact_ac_scenes.py --statements "$review_dir/逐款原文.json" --rules scripts/data/ac_demand_candidates_v1.tsv --groups scripts/data/ac_scene_groups_v4.tsv --out "$review_dir/场景15类"
python3 scripts/complete_ac_demand.py --statements "$review_dir/逐款原文.json" --rules scripts/data/ac_demand_candidates_v1.tsv --extra scripts/data/ac_demand_additions_v2.tsv --scenes "$review_dir/场景15类" --out "$review_dir/三维全量复核版"
python3 scripts/group_ac_demand.py --source "$review_dir/三维全量复核版" --groups scripts/data/ac_demand_groups_v1.tsv --out "$review_dir/任务与关注点15类"
```

某维度的“本轮未匹配”表示该型号在指定输入、规则版本下没有得到该维度的候选归属。复核时区分原文明示但规则漏识、原文偏泛或只有场所/能力、原文字段缺失。保留原句与待核状态，避免把空结果解释成产品缺少某功能。

全量版沿用前期有依据的候选关系，对所有 SKU 应用同一套补充规则。可直接支持的任务使用厂家同段情境与结果，直接定位关注点只取目标人群栏。联合推导须同时命中本款目标人群栏及本款另一个卖点槽位的相关表述，保存两组逐字引句、理由、原表行及字段位置。按 SKU 和分类分别计数，某 SKU 在同一维度有任一直接支持时计入“有直接支持”，其余只有联合推导的单列。当后续批次没有足够依据时保留“无依据待核”。逐款三维归属、原零归属复核明细、各分类计数及完整证据明细均可独立查询。全部输出为厂家定位候选。

审核展示版将用户任务和关注点分别归并至 15 类。每条原细项按稳定编码映射到本维度的一个大类。同款在同一大类的多个细项取并集，每款每类只计一次。有直接支持和仅推导的数量可相加得到本类 SKU 数。查询具体任务、细项证据强弱和原文时，使用带有大类及原细项编码的 JSONL。输出同时校验输入摘要、逐款归属和维度覆盖数。

当前用于产品审核的是具体诉求版。通用节能倾向、没有展开的持有成本和泛化的家庭省电任务作为背景保存在历史底表。进入“指定时长的耗电量或电费”，需要目标栏明确给出用电周期和费用取向，或目标栏表明在意用电成本、同款卖点同时给出时间与绝对用电量或电费金额。保修节省金额、能效等级和孤立的百分比不足以支持这一类。这里的联合证据标为推导，测算保留厂家口径。用电任务可分别查询账单核算和长开、离房或断网省电；其他维度按同款的新证据重算。审核可逆，未对没有具体证据的后续批次设置强制填充。

```sh
python3 scripts/complete_ac_demand.py --statements "$review_dir/逐款原文.json" --rules scripts/data/ac_demand_candidates_v1.tsv --extra scripts/data/ac_demand_additions_v2.tsv --scenes "$review_dir/场景15类" --criteria scripts/data/ac_decision_criteria_v1.tsv --background scripts/data/ac_demand_background_v1.txt --out "$review_dir/具体诉求复核版"
python3 scripts/group_ac_demand.py --source "$review_dir/具体诉求复核版" --groups scripts/data/ac_decision_groups_v2.tsv --out "$review_dir/具体诉求归并15类"
```

## 审核后写入 CatForge 测试脑

2026-10 的审核范围为这批 453 款的 15 项任务、15 类场景和 15 项关注点。每个分类只建一个共享概念。每月每个分类列出对应型号；每月每款有一页归属明细，按维度和分类保留细项、证据强弱、推导理由、厂家原句、字段位置和原表槽位链接。型号和原文沿用测试脑现有来源页。一个型号可以在每个维度有多个归属。组合查询时，可回到具体原句检查两个归属的关系。

在分析工作区生成页面，用新的输出目录，并使用该批次已经审核的清单。

```sh
python3 scripts/export_ac_demand_graph.py --scenes "$review_dir/场景15类" \
  --demand "$review_dir/具体诉求归并15类" --approval scripts/data/ac_demand_graph_2026-10.json --out "$stage"
```

将生成目录、审核清单、发布与读回脚本传到测试脑主机的私有临时目录。在该机执行以下命令。CLI 与规范目录取自测试脑已配置的接入和 `sources list --json`。发布器核验来源批次、审核摘要、目标文件冲突及外部引用；按清单导入页面并解析关系。重复执行复用内容相同的页面。完整读回正文、正向链接及反向引用后才生成回执；每次运行指定独立回执路径。

```sh
python3 publish_ac_demand_graph.py --graph "$stage" --approval ac_demand_graph_2026-10.json \
  --canonical-root "$test_brain_root" --cli "$test_brain_cli" --receipt "$receipt_path"
```

通过 `get_page analysis/ac-demand-2026-10` 按类别查看型号；通过 `get_page analysis/ac-demand-profile-2026-10-ac00036896` 查看美的该款的三维归属及原文。对 `sources/ac-sku-ac00036896` 使用 `get_backlinks`，可连同已有客群、卖点和新加入的月度分类一起检索。分类、型号列表及逐款证据均限定为厂家定位。审批及入图验证记录见 [Issue #25](https://github.com/zssggle-rgb/catforge/issues/25)。
