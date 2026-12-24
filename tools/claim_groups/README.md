# SKU 解析卖点粗分组

从现有解析卖点批次读取名称和含义，逐款验证清单、原 JSON 和执行回执。用本地 ONNX 嵌入模型的 CLS 向量和余弦相似度比较条目。第一次遇到某个文本时进行编码，之后按模型与分词器摘要、编码设置和文本复用 SQLite 缓存。

在项目测试环境安装本目录的 requirements.txt。将配置指定版本的模型和分词器放到模型目录，运行时校对 SHA-256。品类画像配置的 `claim_grouping` 指向共用算法配置，本地部署绑定示例如下，路径相对于绑定文件。

```json
{
  "parsed_bindings": "parsed/bindings.json",
  "model_dir": "models/bge-small-zh",
  "cache": "cache/claims.sqlite3",
  "output": "group-releases"
}
```

```sh
OPENBLAS_NUM_THREADS=1 python tools/claim_groups/group.py --config "$PROFILE_CONFIG" --bindings "$GROUP_BINDINGS"
```

测速可增加 `--probe 256`，测过的文本同样可复用。完整扫描按 SKU 编号和单款卖点的原顺序进行。达到阈值就归入最近组，否则新建粗组。扫完后以所有组的中心重新比较一次，计算实际成员的代表条目、相似度及最近备选组。单成员、缺少跨款对照、组内相似度不足或备选组过近会标记待复核。组号属于当前版本，换阈值、输入或模型会形成新结果。

`粗组.csv` 的代表卖点是成员原有名称。`卖点归属.csv` 保存每条的 SKU、卖点编号、原 JSON 摘要、所属组、备选组和对比成员。`manifest.json` 保存模型、阈值和版本信息。粗组数量随数据变化，下游复核后再命名品类通用卖点。

比较厂家原文时，在分组绑定文件设置 `"source_kind": "original"`。程序从同一批次的 `source_slots` 取 `kind=selling_point` 的栏目，每个 SKU 的一个槽位算一条，用原文标题和说明编码。同槽位完全相同的标题和说明只编码一次，跨型号的相同文案仍分别保留出处。逐条表包含原表证据 ID 和槽位。原文组以 R 开头，解析组以 G 开头。默认输入仍是 `parsed`。比较两次分组时应固定模型、阈值和 SKU 范围，抽查不同厂家的同义原文能否相遇，同时检查大组内部是否混入了不同利益。
