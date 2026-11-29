# 空调品类卖点维度

2026 年 10 月奥维 A 的 453 款空调共享 19 个已确认的卖点大类和 30 个具体主题。型号可以跨类，同一条宣传也可以表达多个卖点。同类覆盖按型号去重，槽位代表一处商详出处。用户确认与测试脑验收见 [#29](https://github.com/zssggle-rgb/catforge/issues/29)。

## 从业务问题查证据

| 查询 | 在 `catforge-test/default` 的路径 |
|---|---|
| 某月有哪些卖点大类，各涉及多少款 | 读 `analysis/ac-claim-families-2026-10`。每个大类的月度页列出覆盖 SKU、商详品牌、原文槽位数及具体主题入口。 |
| 哪些款宣传远距送风，原话是什么 | 读 `analysis/ac-claim-family-2026-10-coverage`，选择“风量、距离与覆盖面积”的证据分卷。分卷按型号列出品牌、字段、原词、原句和来源链接。 |
| 这条原文涉及哪些卖点 | 对已有商详页调用 `get_backlinks`，选择当月的 `analysis/ac-claim-evidence-` 页。每个分卷只属于一个大类和一个主题，元数据中的 `family_code`、`topic_code` 给出答案。按相同办法反查 SKU，可看到该款涉及的所有类别。 |
| 哪些原文仍待判读 | 读 `analysis/ac-claim-pending-2026-10`。待判读作为状态保存，涉及的槽位不计入任何分类。 |

例如美的 AC00038063 的 slot4 讲“一机吹两厅”，可从送风覆盖的大类和该原文双向找到其关系。slot5 的省电承诺可回到能效大类。不同月份沿用稳定的大类和主题编码，当期归属页携带来源哈希、规则版本和审核出处。宣传原词可作为本次归类依据，效果、销量贡献及消费者购买理由分别需要实测、交易或消费者证据。

## 复算与发布

输入为获准使用的当期完整定位与卖点 CSV，包括型号、品牌、期次、原表行，以及 slot1、2、4–13 的标题、说明和标签。slot3 由目标客群维度维护。相同主题在同一槽位出现多次时，按标题、说明、补充标签取第一处肯定表述。不同主题分别保留依据。缺少匹配的非空槽位进入待判读清单。

```sh
python3 scripts/export_ac_claim_family_graph.py --source "$SOURCE_CSV" --out "$STAGE"
```

独立冻结的审核清单同时校验源文件、规则、逐项归属与证据摘要，以及去重统计。哈希或计数不同即终止。新批次应取得对应的审核清单，重新生成到单独目录。输出包括 `manifest.json` 和其中逐页列明的 Markdown。原始商详留在授权数据环境。

在独立测试脑校验 `sources/ac-batch-2026-10`、型号及原文槽位与本次输入一致，再把已核对的新增页写入该测试脑的规范目录。同名文件仅在内容相同时复用；有差异时应先审阅版本差异。核对清单并记下导入前的 UTC 时间，使用该脑的原生命令导入并解析引用。

```sh
"$TEST_BRAIN_CLI" import "$TEST_BRAIN_CANONICAL_ROOT" --source default --workers 1 --no-embed --json
"$TEST_BRAIN_CLI" extract links --source db --source-id default --type concept --since "$IMPORT_STARTED_AT" --workers 1 --json
"$TEST_BRAIN_CLI" extract links --source db --source-id default --type analysis --since "$IMPORT_STARTED_AT" --workers 1 --json
python3 scripts/verify_ac_claim_family_graph.py --graph "$STAGE" --receipt "$STAGE/receipt.json" \
  -- "$TEST_BRAIN_CLI" serve --source-guard --surface full
```

核验器从同一测试脑逐页读取正文、元数据和正向链接，再从每个被引用节点反查本批全部入边。它将实际集合与本地清单逐项比对，全部相符才生成回执。验收时同时检查待判读队列和一个多义槽位的反查。
