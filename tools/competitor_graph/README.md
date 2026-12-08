# SKU 竞品榜入图

承接品牌竞品认定程序输出。每个本品 SKU 直接指向在其购买问题上争同一单的竞品 SKU。一条有向关系保留源榜整行，含双方型号、购买问题、卖点证据、原榜名次、综合分、共同战场和价格处理。反查可看到哪些本品将该 SKU 纳入比较。

## 入选规则

先按完整认定榜逐款清点不同的外牌竞品，至少 3 个，若计算配置要求更高则采用更高门槛。建包同时对照事实快照核验该品牌全部本品。独立发布会重新读三份源榜，核验摘要、重复项及逐款实际数量；上游报告覆盖不足或实际认定数不足时停止发布。

取源榜「认定」且原名次 ≤ 配置的 `top_n`。并列全部保留。例如第 8 名有 6 款并列，取前 10 名时，这 6 款全部入图，下一名是第 14 名。原榜不足 N 个时按实际数写。SKU 编码只用于并列组内的稳定展示。入图程序沿用源榜的争单判断和分数。向反方向查询得到的是入选了谁的榜，同一对型号两边的排名可不同。

## 运行

品类配置中的 `competitor_graph` 指向通用配置，部署绑定参见同目录的 `bindings.example.json`。每品牌独立维护当前版本；切换版本时填写前一包的批次键 `previous`。相对输入路径从绑定文件目录解析。

```sh
python3 tools/competitor_graph/competitor_graph.py build --config "$profile" --bindings "$binding"
python3 tools/competitor_graph/competitor_graph.py publish --config "$profile" --bindings "$binding" --package "$package"
python3 tools/competitor_graph/competitor_graph.py verify --config "$profile" --bindings "$binding" --package "$package"
python3 tools/competitor_graph/competitor_graph.py query --config "$profile" --bindings "$binding" --package "$package" --sku "$sku"
python3 tools/competitor_graph/competitor_graph.py query --config "$profile" --bindings "$binding" --package "$package" --sku "$sku" --reverse
```

三份源文件为 `运行摘要.json`、`本品汇总.csv`、`逐款竞品全榜.csv`。对每份文件原始字节计算 SHA-256，再对按文件名排序的紧凑 UTF-8 JSON 字典（文件名 → 摘要，保留中文字面）计算 SHA-256，填入 `approved_review_sha256`。该指纹固定入图来源，图中保留认定程序的业务审阅状态。首次建包同时校验事实快照及端点的型号、品牌。

发布前核对登记的脑身份。发布时按版本标签保存关系，核验每对竞品的正反向查询与原榜逐行一致，随后切换当前入口。相同包再次发布会复用已有关系。在新部署中恢复事实图后，使用保存的三份原榜、版本包和指向新测试脑的绑定即可重放发布。
