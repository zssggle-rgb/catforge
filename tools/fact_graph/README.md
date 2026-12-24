# 品类事实图的配置与实数审阅

空调和冰箱各有一份 `configs/fact-graph/` 下的入口配置，分别指定品类、属性字段、数据表、卖点表的品类条件和图名。`common.json` 集中保存共用的数据映射与期次，`sku-fact-model.json` 定义节点的身份及关系的方向和生成条件。项目内同一品牌编码生成同一品牌 ID；子品牌按登记品牌和子品牌编码联合识别。属性表缺少品牌编码时，SKU 保留来源登记的品牌文字，留待核对映射。

卖点表为 `public.model_point_comparison`。每行记录一个型号在该资料期的厂家表达，按原槽位展开成为可核查的 SKU 卖点表。表内保留核心定位、差异化定位、厂家目标人群和各卖点栏目的原文及顺序。图中这些栏目各有类型。历史卖点来源单独配置，可见的旧记录保留自身日期。

接入新品类时，在运行任务的数据库角色下检查品类配置指向的属性表、周零售表和厂家卖点表均具备 `SELECT`。需要补授权时由表所有者对所用表授予读取权限，再由任务角色实查业务行。

同批次、同来源周零售记录按完整行计算。全列相同的行仅计一次销量及销额，均价按同一组有效行的总销额除以总销量。相同销量、相同机型周渠道不足以判重。时间或其他字段不同的行独立保留。不同批次与渠道互不去重。

有原生行号的表保留唯一行号和重复次数，同一行号对应不同内容时拒绝构图。冰箱、洗衣机等没有独立行号的周表用 `inputs.weekly_retail.row_identity=snapshot_content`，按完整来源行的 SHA-256 和出现次数取证。冻结文件及清单的输入行数保持原状，`weekly_excluded_duplicate_rows` 记录未重复计入的行数。含重复行的旧批次如需按新口径发布，应生成新批次并重新审阅。

原批次按 2026 年 10 月卖点表确定型号，空调 453 款、冰箱 479 款。属性、卖点和 26W47 周度零售组成供审阅的事实底表。两张价格监控表覆盖配置的 10 月和第 47 周采集窗口。零售采用周表。跨品类复用同一组程序，只替换品类入口配置。

对已经逐款核准来源的机型池，在部署使用的品类配置中填写 `sku_scope.manufacturer_rows`。键是本批 SKU 编码，值包含卖点表原行的 `row_id` 和 `period`，保留数据库返回的类型。取数和构图逐项核对这三列，缺行、重行或期次不一致会中止。未指定该项时按 `periods.manufacturer` 的单月名单双向核对。价控只需按本批 SKU 取数时，在部署配置显式填写 `category.price_labels=[]`。

```sh
cfg=configs/fact-graph/refrigerator.json
umask 077
python3 tools/fact_graph/release.py core --config "$cfg" --core source.jsonl
python3 tools/fact_graph/review.py build --config "$cfg" --input source.jsonl --out review
```

连接由配置引用的环境变量提供。厂家库、属性和零售库为 PostgreSQL。相同 DSN 在同一个只读事务取数；不同 DSN 先取卖点名单，再按实际型号读取相应源库。审阅包包含节点、关系、SKU 卖点表及记录摘要。确认之后，保留审阅时的 `source.jsonl` 和 `review/manifest.json`。

### 接入价控与生成正式图包

环境变量 `CATFORGE_PRICE_MYSQL_PROFILE` 指向私有 JSON，字段为 `host`、`port`、`user`、`database`、`charset`、`password_env`。口令从该环境变量读取，也可以指定受保护的 MySQL defaults 文件。程序通过 TLS 和只读事务抽取两张表，每个来源分别写入完成标记。

也可通过 `snapshot.root_env` 与 `snapshot.directory_template` 指定批次目录。省略命令行路径时，抽取、生成和发布从这个目录读写 `core.jsonl`、`prices.jsonl`、`review/manifest.json` 和 `graph/`。

```sh
python3 tools/fact_graph/release.py prices --config "$cfg" --core source.jsonl --prices prices.jsonl
python3 tools/fact_graph/release.py build --config "$cfg" --core source.jsonl \
  --review-manifest review/manifest.json --prices prices.jsonl --out graph
```

程序核对原始事实快照的摘要。价控关联需要型号编码命中本次名单，且两侧有值的型号名称、品牌相容。名单外、型号未知或存在冲突的观测保留状态与原始行号。一个价控行生成一个观测，网页价、到手价、零值和缺失值分别保存。图包清单按来源、节点、边和匹配结果分别计数。

### 写测试脑与回读

在目标脑所在的主机设置 `CATFORGE_BRAIN_TARGET_CONFIG` 指向建脑程序登记的目标 JSON，其中须包含 `expected_brain_id`。图名、节点路径与共享实体来自配置。适配器使用该目标安装的 Bun、GBrain 导入器及关系引擎，支持建脑程序创建的 PostgreSQL 直存实例。业务脚本只对测试脑的数据库执行核对查询；节点与边均通过 GBrain 写入。

```sh
python3 tools/fact_graph/publish.py publish --config "$cfg" --package graph
python3 tools/fact_graph/publish.py verify  --config "$cfg" --package graph
```

程序先核对目标实例、来源和团队身份，再以目标级文件锁登记批次、写入缺失页面及关系。每个节点对应一张可检索的原生页面。关系的原生类型由配置指定，关系上下文保存业务类型、中文名称及来源证据。程序逐页核对正文摘要、类型和身份，逐边核对方向、类型和证据，并重新以团队 OAuth 身份双向读取一个真实样例。成功回执给出入口页、数量及摘要。在脑目录的 `catforge-fact-releases/` 保留回执。

重复运行 `publish` 会重新核对并补齐缺项。已登记批次的内容如有变更，程序会报错；改正源事实后使用新批次版本重新审阅、生成和发布。迁移到新安装的 GBrain 时，用建脑程序登记并配置新目标，核对目标名称和实例 ID，再重放同一受保护的图包。图包、源快照和连接凭据存放在各自的私有目录，仓库只维护脚本与配置。
