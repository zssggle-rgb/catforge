# 按清单生成单款画像

用现有 Codex CLI 的模型权限执行 `skills/catforge-sku-profile/SKILL.md`。每款使用同一份规则，模型先通读该型号的厂家材料并生成拆解。程序校验原文引文、栏目覆盖及关系，保存明细，再将这份明细交给模型生成产品定义画像、购买决策因素画像及跨款候选。程序只负责排队、引用和核验，语义判断由模型完成。

从仓库根目录运行。将 `DATA_ROOT` 设置为实际保存本批输入和工作成果的目录。

```sh
python3 tools/sku_profiles/batch.py --config configs/sku-profile/air-conditioner.json --data-root "$DATA_ROOT"
```

配置中的 inventory、research、previous_details 和 output 相对于数据目录，skill 相对于仓库。输入需要同一事实快照的产品清单和市场研究 JSON。若本款有先前审阅的拆解，配置其文件以校验旧关系。用 `--limit 1` 检查名单首款，其后去掉该选项继续。需要 Python 3.10+、支持文件锁的系统和已经登录的 Codex CLI。

单款试验可明确指定 SKU 和独立目录，例如 `--sku AC00032358 --compact --output outputs/sku-profile-trials/hisense-ac`。该次运行清单仅含所选 SKU。轻量模式把厂家原句按片段编号，让模型选择依据和关系；程序还原两份完整 JSON，继续使用同一份 skill 和关系校验。第二步读取已保存明细的精简表示。执行记录保存每次调用的实耗秒数和输入、回复的 UTF-8 字节数。相同目录会复用合格的产物，重新计时应指定新的目录。

本批按 SKU 编号升序串行。每个 SKU 目录保存 `卖点拆解.json`、`选购画像.json` 和 `执行记录.json`。文件夹顶层的 `运行清单.json` 固定范围、输入、skill、程序及模型；`逐款覆盖表.csv` 和 `运行汇总.json` 记录累计进度。阶段产物通过校验后才替换正式文件，模型返回错误会带校验反馈重试。重跑同一命令可继续未完成的阶段，成功项按内容摘要和关系重新核对。更换批次、模型或规则时使用新的输出目录。两张画像的状态为候选待审。
