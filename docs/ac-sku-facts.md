# 空调 SKU 事实快照

`scripts/export_ac_gbrain_facts.py` 将同一批空调 SKU 的三份 CSV 转成 GBrain 可以导入的 Markdown 来源页。执行位置应能读取该批授权的原始文件。脚本使用 Python 标准库。

| 输入 | 来源 | 用途 |
| --- | --- | --- |
| `--parameters` | `public.kt_dim` | 按型号编码保留本款参数、品牌登记和来源更新时间 |
| `--claims` | `public.model_point_comparison` 的空调样本 | 保存厂家陈述原文，以原表行 ID 和槽位追溯。目标人群槽位 `slot3` 留待跨款归纳和审批 |
| `--market` | `public.kt_online_monthly_fact` | 保存平台电商、专业电商的月度观测，并逐款核对销量和销额合计 |

三份输入须覆盖同一组型号。输入表头可参考 [合成测试样例](../scripts/tests/test_export_ac_gbrain_facts.py)。`--period` 指定交易月份，参数和卖点各自保留来源时间。26.10 样本采用 2026 年 10 月月表，26W47 周表另有时间粒度。

```sh
python3 scripts/export_ac_gbrain_facts.py \
  --parameters "$INPUT_DIR/parameters.csv" \
  --claims "$INPUT_DIR/claims.csv" \
  --market "$INPUT_DIR/market.csv" \
  --period 2026-10 --out "$STAGING_DIR"
```

专用暂存目录下的 `pages/` 包含 SKU、月度样本、参数记录、厂家陈述和渠道观测等来源页。`manifest.json` 保存输入与页面的 SHA-256、型号索引和预期引用。相同输入重跑应生成相同清单。导入测试脑后，可按清单逐页比对原生导出的正文，再核对图谱引用的起点和终点。

卖点与参数同属一款型号，便于后续核查厂家描述。目标客群和用户任务先逐款提炼，再跨款归纳。分类定义及其 SKU 归属经审核后，才进入测试脑。价值战场另行定义和验证。
