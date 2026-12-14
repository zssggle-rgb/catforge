# 图谱容量检查与回收操作

关联 [Issue #100](https://github.com/zssggle-rgb/catforge/issues/100) 和[长期方案](storage-lifecycle.md)。首次使用先在隔离副本验证。程序合并、现场更新、数据迁移、读写切换和退役分别验收。以下入口不负责迁移、切换数据库或清理公共卷。

## 入口与授权

沿用已安装的 `deploy/run-category`。站点登记不可变的部署文件、已允许的程序提交、任务单路径和部署文件 SHA-256。OpenClaw 只提交对应任务单并读取结果。GTM MCP 继续只读。先通过 `--version` 核对现场程序，再使用已登记参数。

```sh
deploy/run-category "$deployment" --request "$order" --await-pool-order "$deployment_sha256"
```

任务单严格只有三个键。每换一次部署内容需重新登记摘要。示例占位符需替换，文件路径使用站点的绝对规范路径。部署、清单、回执和租约保存在对应产物目录之外。读写账号都必须使用同一枚已有的普通锁文件。跨主机时先验证锁语义，不能拿到可靠的独占锁就暂停回收。

```json
{"action":"inspect_graph_storage","run_id":"weekly-01","deployment_sha256":"<部署原始字节 SHA-256>"}
```

### 第一步，盘点一个品类

```json
{
  "action": "inspect_graph_storage",
  "run_id": "weekly-01",
  "program": "<SOURCE_COMMIT>",
  "category_code": "FREEZER",
  "brain_id": "<已登记实例 UUID>",
  "target": {"path":"<固定目标配置>","sha256":"<文件 SHA-256>"},
  "lease": "<锁文件>",
  "graph": "freezer-purchase-competitors",
  "package_roots": ["<本轮 packages 目录>", "<上一轮 packages 目录>", "<更早的已登记 packages 目录>"]
}
```

从目标 `source` 的当前入口按版本键读取。每个根目录直接包含各图码目录。列出覆盖所有在用图的根目录，禁止把未核实的副本混入。只读盘点返回当前与前版数量、图包实际内容字节、数据库统计及 `catalog`。指定图码时额外查其前版的直接前驱，若已不存在则没有候选。没有指定图码只盘点保留版本。首次发布保留一版，找不到应有的前版或发现重复路径须先核对。该目录不含上游事实库、其他快照、未登记目录或系统卷。

`database_bytes` 含库内索引，`index_bytes` 用于拆分。共享实例的 `wal_bytes` 是整集群文件量，只计一次，读取需要已有权限。没有权限时返回 `null`，由运维账号另行计量。`wal_written` 是集群上次重置以来的累计写入量，不能与磁盘占用相加。普通删除后的页面可由 PostgreSQL 重用，实际释放量从卷复测。

### 第二步，预览单图回收

保留第一步的身份、目标和图码。将动作改成 `manage_graph_retention`，用上述 `catalog` 替换 `package_roots` 并加入下列字段。图包清单的 `manifest_sha256` 为排序、紧凑 JSON 的规范摘要，其他文件的 `sha256` 为原始字节摘要。`options` 使用获批图配置中的实际值。

```json
{
  "catalog": {"<批次键>":{"path":"<含 manifest.json 的图包目录>","manifest_sha256":"<规范摘要>"}},
  "options": {"graph_code":"freezer-purchase-competitors","graph_name":"FREEZER · SKU 选购竞品","link_source":"catforge-purchase-competitors"},
  "published": {"path":"<该图激活回执>","sha256":"<文件 SHA-256>"},
  "verified": {"path":"<独立回读回执>","sha256":"<文件 SHA-256>"},
  "fact_config": {"path":"<本品类 fact-config.json>","sha256":"<文件 SHA-256>"},
  "capacity": [{"path":"<工作目录所在卷>","peak_bytes":1073741824},{"path":"<数据库卷的可见挂载点>","peak_bytes":2147483648}]
}
```

容量示例只表示参数格式，峰值须按批次测算。相同文件系统的并发峰值会相加。剩余空间须满足总量的 15% 和 10 GiB 中的较大者。所有卷独立登记，不能用工作盘空间代表容器数据卷。低空间时仍能运行第一步。预览校验两个保留版本、退役版本、原生节点与关系、入口历史、跨图依赖、附属记录及外部链接。结果 `status=preview`，清单给出精确批次、文件、图包字节、节点数、边数与 `plan_sha256`。出现任一未知引用先保留。上游事实图、共用对象、历史入口审计及未登记材料都不在回收范围。

### 第三步，确认计划与恢复

必须先完成整批业务验收、前版回切演练，并停止所有仍指向候选的读写者。未采用共享租约的旧客户端须由现场确认退出。审批人将以下两个字段加入同一份预览部署，其他内容保持不变。重新登记部署摘要并交由 OpenClaw 执行。程序不会把预览自动升级为删除。

```json
{
  "plan_sha256":"<本轮预览中的计划摘要>",
  "approval":{"decision":"approved","reference":"<批准记录>","readers_drained":true}
}
```

持有发布锁和任务锁后重新计算，事务内锁定相关表，复查所有当前入口与所选图的节点和边。锁等待超出 3 秒或事务内语句超过 90 秒会失败。数据库提交后再回读保留版，最终只逐个移除该旧图包登记的五个文件及其空目录。每个图覆盖写入一份 `catforge-fact-releases/retention-<图码>.json`。中断时用同一获批部署和新任务单重试，程序核对数据库提交状态和剩余文件。遇到入口漂移、锁冲突、文件变化、非预期版本或凭据破损时停止，先复核原回执。成功以 `status=verified` 和复盘结果为准。

## 全池计算与明细

新 `review_model_pool` 部署可加入 `manage_storage: true`、`program`、`lease` 和 `capacity`。使用独立的非符号链接输出目录，不启用压缩。保留 `pool-storage.json` 及其对应的报告。重交同一部署会核对输入、上游复核链、机型池、缓存、以前的否决记录和运行摘要。完全一致时返回 `reused=true`，不再调用排名和模型。输入变化或之前计算未完成时禁止覆盖旧目录。使用新批次按受影响的整个品类重算，保留新老两方向及原先未入榜的机型。跨批次自动拼接部分排名尚未启用。

只有独立的 `decisions` 全池计算目录在选购发布且回读通过后可以申请明细回收。登记动作 `manage_pool_details`，提供相同的 `program`、`run_id`、`lease`，以及 `publication` 和 `acceptance` 两个文件对象，分别指向选购发布部署和总验收报告，均使用 `path`、`sha256`。预览返回的明细摘要对应 `pool-storage.json` 内逐文件清单。执行前按第三步登记批准，另需在 `approval` 中明确 `independent_pool: true`。如果品牌榜或其他消费者依赖这些 CSV，禁止设置这个值。

只处理登记品牌分片内的逐对候选核验和逐款竞品全榜。保留摘要、工作簿、复核包、缓存、反例、机型池、正式图及原始证据。回收前后分别重放选购关系、回读线上榜单。重试读取 `pool-retired.json`。未登记旧目录不会按文件名追溯删除。

## 隔离验收

- 在 GitHub Actions 的一次性 PG16 服务用两种角色检查双向串库、错误身份、事务失败保护和回收后对账。合成样本用 200 个节点预热 10 次后连续切换 100 次，另用 400、1,000 个节点复查边界。合成数据只有每节点一条边。CI 单独在周批次间模拟普通 VACUUM，禁用物理截断，分别比较全库与 pages、links 含索引的前后十次中位数。现场回收程序不会发起 VACUUM，需同步核对估算死行和自动维护时间。
- 文件测试覆盖 100 次版本切换及重交、旧包损坏、租约阻断、数据库已提交但只删除部分文件。MCP 在 1、10、30 线程下每档运行 1,000 次只读快照及权限检查。
- 以上只能验证程序行为。冰柜真实图副本、跨库恢复、全池逐对等价、完整周量价增长、发布高峰下的查询 P95/P99 和稳定容量，按[长期方案](storage-lifecycle.md)独立验收。未通过前维持旧实例和现有线上入口。
