# 发布通用购买关注点

使用已有 SKU 关注点审阅包中的六张表。业务确认后，将其 `核对.json` 文件的 SHA-256 写入部署绑定的 `approved_review_sha256`。品类配置的 `criterion_graph` 指定图谱名、编码、关系来源。输入、归档目录及已登记的目标脑由 [bindings.example.json](bindings.example.json) 配置。

```sh
python3 tools/criterion_graph/criterion_graph.py build --config "$PROFILE" --bindings "$BINDINGS"
python3 tools/criterion_graph/criterion_graph.py publish --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/criterion_graph/criterion_graph.py verify --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE"
python3 tools/criterion_graph/criterion_graph.py query --config "$PROFILE" --bindings "$BINDINGS" --package "$PACKAGE" --sku "$SKU" --code "$CODE"
```

- 一款产品每次提出的选择标准各建一页。它的身份是 SKU、购买问题编号、原关注点编号和题内序号。复合标准的各个通用关注点分别保留自己的直接卖点、适用范围、原文及未采用理由。
- 品类关联通用关注点。SKU 同时可查通用关注点和本款标准。标准关联已有本款任务、场景，并按同款已核路径连接通用任务、客群和场景。保留解析客群编号，直接客群和语境客群依据各自可查。
- 直接回应、未采用的原卖点、比较前提使用独立关系。比较前提指向原目标任务。每条待核路径保留理由。缺直接卖点、缺本归属支撑和未纳入某个通用项，都保留相应逐款明细。
- `query` 可按通用关注点 `--code`、`--sku`、`--task`、`--audience`、`--scene` 或本款 `--sku ... --point ...` 反查。卖点可追加 `--role 比较前提` 等角色；按 SKU 可继续限定 `--question`、`--criterion`、`--sequence`。同一条标准有多个归属时，组合过滤只返回匹配归属的依据。`matches` 保留反查命中的边。
- `verify` 从测试脑读取节点及两个方向的边，按六张审定表逐一核对身份、内容、上下游端点和证据，输出每个 SKU 的结果。归档与上游批次固定，换数据或审定标准时按新 `edition` 建包并将当前批次填入 `previous`。幂等发布和当前版本切换复用已有程序。
- 换脑先恢复相同的事实、解析卖点、客群、场景和任务归档，再按新目标绑定重放关注点包。发布及核验均无需调用 LLM。
