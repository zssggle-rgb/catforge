# 按清单生成单款画像

空调配置固定了首轮海信样例使用的 `skills/catforge-sku-profile/SKILL.md` 的 SHA-256。程序读入整款厂家材料、参数和行业知识，按这份原文调用模型一次，回填引文、逐栏核对并保存 `五维分析.json`。该文件包含卖点、客群、任务、关注点、场景及其关系。厂家原文和已审阅样例保存在各自的输入目录。

从仓库根目录运行。将 `DATA_ROOT` 设置为实际保存本批输入和工作成果的目录。

```sh
python3 tools/sku_profiles/batch.py --config configs/sku-profile/air-conditioner.json --data-root "$DATA_ROOT" --sku AC00032358 --output outputs/sku-profile-trials/hisense
```

配置中的 inventory、research、previous_details 和 output 相对于数据目录，skill 相对于仓库。输入需要同一事实快照的产品清单和市场研究 JSON。若本款有先前审阅的拆解，配置其文件以校验旧关系。用 `--limit 1` 检查名单首款，其后去掉该选项继续。需要 Python 3.10+、支持文件锁的系统和已经登录的 Codex CLI。

单款试验只处理所选 SKU。模型输出中的片段编号回填为精确原文，程序保留原表行、参数和栏目。执行记录保存每次调用的实耗秒数以及输入和回复字节数。相同目录会复用已有产物，重新计时应指定新的目录。可通过 `--service-tier` 显式选择获准的模型服务档位。对照时按业务含义核对各维条目和关联，复跑结果属于待审候选。

文件夹顶层的 `运行清单.json` 固定范围、输入、skill、程序及模型，`逐款覆盖表.csv` 和 `运行汇总.json` 记录进度。更换批次、模型或规则时使用新的输出目录。早前批次中的 `卖点拆解.json` 和 `选购画像.json` 属于后续实验版本的产物。
