# 空调场景、用户任务和关注点候选

输入为单一月份奥维线上空调已选 SKU 的定位与卖点导出，含型号编码、品牌、原表行 ID、期次、型号及各槽位原文列。用标准库分两步执行，输入数据及逐款商业原文保留在授权目录。

```sh
python3 scripts/ac_demand_candidates.py collect --source "$source_csv" --period 2026-10 --out "$review_dir/逐款原文.json"
python3 scripts/ac_demand_candidates.py propose --statements "$review_dir/逐款原文.json" --rules scripts/data/ac_demand_candidates_v1.tsv --out "$review_dir"
```

第一步保留每款各槽位的分句及字段位置。逐款阅读这些片段、归纳同义需求后，编辑 TSV 中的分类定义及边界，再用第二步回查全批。每项任务须在同一段证据中出现指定场景和用户想达到的结果。关注点按目标人群原文明示的偏好提取。场景与任务的依据可以来自定位或卖点，来源角色分别保留。

输出包含各类定义、SKU 数和品牌数，完整逐款归属及可追溯原文。计数按类内不同 SKU 去重，字词偏移相对于原始字段的 Unicode 字符位置，右端不包含。分维度保留本轮未匹配型号。manifest.json 记录输入、规则和输出摘要，读取时可复核每个文件。每一轮候选保存在独立目录，提交产品审核后再另行处理入图。表中出现的品牌数用于观察复现范围，厂家表述不能直接推定消费者实际购买原因、销量或支付意愿。

场景业务表使用 19 类候选。关窗、梅雨返潮、花粉颗粒物分别统计，购机安装和滤网维护也可单独查询。每个原始场景细节映射到一个大类，每类内同一 SKU 只计一次。输出包含大类统计、逐款多重归属和原文位置。V3 沿用六类版本的两条补充识别规则，规则包内声明的版本会记录在 manifest 和证据文件中。六类历史结果可用 ac_scene_groups_v2.tsv 单独复算。

```sh
python3 scripts/compact_ac_scenes.py --statements "$review_dir/逐款原文.json" --rules scripts/data/ac_demand_candidates_v1.tsv --groups scripts/data/ac_scene_groups_v3.tsv --out "$review_dir/场景19类"
```

某维度的“本轮未匹配”表示该型号在指定输入、规则版本下没有得到该维度的候选归属。复核时区分原文明示但规则漏识、原文偏泛或只有场所/能力、原文字段缺失。保留原句与待核状态，避免把空结果解释成产品缺少某功能。
