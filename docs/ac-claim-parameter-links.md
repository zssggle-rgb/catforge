# 空调卖点与本款参数关联

关联使用同一月份和型号的测试脑来源页。每个「型号 × 参数表字段」生成一页 `analysis/ac-claim-param-月份-型号-字段`，引用本款参数页、字段定义和涉及的卖点页。每个槽位在该字段下只计一条关联，各个原句分别保存证据编号、来源栏、起点、逐字引用、参数原值、角色与理由。原值为“否”时保留原值及来源待核说明。空值或短横线进入覆盖明细。没有适配参数的卖点仍可通过原有来源页查询。

对宣传原文中明确出现的循环风量、新风量、面板颜色、面板材料、面板覆层或工艺、风口造型，使用 `analysis/ac-claim-spec-月份-型号-规格`。每条引用指向已存在的本款卖点页，并记录实际参数值在原文中的位置。定性风量卖点可以引用同款其他槽位明示的风量。各标称工况保留在原句中。单条文案里的“柜机风量”能表达风量定位；数值取自明确写有数值和单位的本款证据。覆膜、面板基材和颜色各有独立字段。

## 生成与验收

在专用测试脑的只读导出中取 `default` 来源下同月的 `ac-facts`、`ac-params` 和 `ac-claim` 页。卖点槽位包括 1、2、4–13。导出格式为 JSON Lines，每行包含 `slug` 和 `body`（原生 compiled_truth 正文）。参数和卖点逐一和原始月度快照对齐。规则文件与脚本一并版本管理，输出到新目录。

```sh
python3 scripts/ac_claim_parameter_links.py --source facts.jsonl --period 2026-10 --expect-skus 453 --out batch
```

`relations.csv` 是带原句和原值的参数表关联明细，`disclosures.csv` 列出宣传规格的两端引文，`coverage.csv` 按型号列全所有来源。统计单位为「型号 × 槽位 × 字段」，同一条关系可以有多处引文。参数表合并分档属于同一来源，不能重复当作独立佐证。当前语义规则版本面向空调；“零关联”表示本次规则没有形成可追溯的映射。

核对 `manifest.json` 的目标都已存在，并确认同名关联页内容一致后，只向测试脑导入 `batch/pages`，通过原生链接提取解析引用。保留原有来源页的版本及内容指纹。原生查询示例：

- 从卖点页调用 `get_backlinks`，选择上述两种关联页。打开记录，按来源槽位读取理由和参数值。
- 从本款参数页或字段定义页调用 `get_backlinks`，选择 `ac-claim-param` 和目标型号、字段，再读取它的卖点引用。
- 从明确披露规格的卖点页也可以反查 `ac-claim-spec`。从该页逐条读取定性卖点和数值出处。

在测试脑只读执行 `scripts/ac_claim_parameter_readback.sql` 后，逐页比对数据库中的正文、两端引用、原始字段值及引文偏移。

```sh
python3 scripts/verify_ac_claim_parameter_links.py --batch batch --source facts.jsonl --period 2026-10 \
  --stored stored.jsonl --outgoing outgoing.tsv --incoming incoming.tsv
```

清单可重放。对已有页面的规则更新应先读回版本并核对差异；发生同址异文时，保留现场审查记录。
