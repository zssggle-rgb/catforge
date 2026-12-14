# GTM MCP 独立服务发布

该服务与样例工作台、图谱发布程序分别安装。当前单个进程绑定一个品类、一个服务身份和一份只读授权清单。客户端只能进一步缩小范围。服务始终只监听 127.0.0.1。跨机接入可使用受控的本地端口转发，凭据通过已有的私密通道管理，不写入 Git、命令参数或回执。

## 首次安装

适用于使用 systemd、GNU 工具和 CatForge 图谱发布目录的 Linux 主机。安装包只取 CI 验证过的冻结提交。提交中的测试包括临时回环端口、独立 Python 进程、官方 SDK 的完整握手与真实请求。

1. 创建专用系统用户和组 `catforge-gtm-mcp`，禁止交互登录，无图谱或 Docker 权限。在 `/srv/catforge-gtm-mcp` 下准备 `runtime/py`、`releases` 和 `bundles`。基础目录及后两者允许图谱发布用户穿越，禁止写入。运行环境按本项目 `pyproject.toml` 安装依赖，并用 pip check 核验。发布后代码和运行时由 root 持有，服务用户无写权限。
2. 从 `git archive "$SHA":apps/gtm-mcp src ops pyproject.toml` 解包到 `releases/$SHA`，把完整提交写入同目录的 `SOURCE_COMMIT`。不将其他项目、代码仓库或密钥打包。
3. 在 `/etc/catforge-gtm-mcp` 中准备以下三个文件。该目录由 root 持有，图谱发布用户组可穿越，服务账号不可读。使用 `systemd-analyze verify` 检查服务单元。将 `catforge-gtm-mcp.service` 安装在 `/etc/systemd/system/`，运行 `systemctl daemon-reload`。
4. 按下一节发布。成功后执行 `systemctl enable catforge-gtm-mcp`。由管理员用 `systemctl show catforge-gtm-mcp -p ActiveState -p MainPID` 和 `ss -lnt 'sport = :8765'` 确认独立服务及回环地址。

| 文件 | 内容及权限 |
| --- | --- |
| token | 高熵独立凭据，root 0600，systemd 通过 LoadCredential 传入，客户端和服务端不输出原值 |
| probe-model | 已授权的一个完整竞品型号，用于发布探测，root 0600 |
| source.json | 由管理员固定以下字段，root 持有，图谱发布者只读，0640 |

```json
{
  "index": "<已发布选购图的 acceptance-report.json 绝对路径>",
  "brain": "<该品类的图谱目标配置目录>",
  "category": "REFRIGERATOR",
  "project": "catforge",
  "instance": "<明确登记的实例 ID>",
  "source": "default",
  "scope_sha256": "<获准 excel-scope.json 的原始字节 SHA-256>",
  "board_receipts": [],
  "evidence": true
}
```

`board_receipts` 可列出同实例、同批次、同算法的各品牌正式核验回执绝对路径。空数组仍可提供选购关系。按已核准名单中的 anchors 与 candidates 固定我品和竞品。责任范围变化须核实新名单并更新摘要。配置、结果及实际型号留在授权环境。

## 同步、验证与回退

T7 与 T8 直接复用事实图中已授权型号的周成交。发布计划可在 `knowledge` 中按域列出 `package` 目录与 `verify` 回执路径，`field_dictionary` 指定配套字典。清单中的每个语义包都须匹配选购图上游的同版本入口。未绑定时返回证据缺口。只传一份旧事实图不会自动补齐半年数据。

可选的 `observations` 文件及 `observations_sha256` 由发布方在可信计划中一起绑定。补充包包含同一 ProductScope、各来源 `windows` 的 start 和 end，以及可选的 weekly、revisions、reviews、selections。周窗口按 ISO 周一判定，跨年时纳入真实周一。周记录以型号、渠道、周唯一，不能重复包含事实图已载周。其余窗口按厂家资料日期、原评或决策日期判定。字段定义可用 `Observations.model_json_schema()` 查看。只接收已获准、有引文依据的脱敏资料。每个取舍事件只收一条经核的双款比较，选择引文应只指向被选型号，同时同权益报价须有可核依据。服务不采集原评，不推断缺失的购买事件。

```sh
base=/srv/catforge-gtm-mcp
"$base/releases/$SHA/ops/activate" "$SHA"
```

每次图谱版本、授权或代码变化后执行一次。以图谱发布账号运行导出，读发布索引、图版本入口及上游指针，复制必要的事实和关系文件，再次核对入口。这个同步是显式发布步骤，服务不轮询远端。新批次切换后应同步更新 source.json 指向的新索引和正式回执。未同步前服务只能返回上一次加载的版本。

发布过程加锁、使用独立目录并先以只读账号加载与核验。出错时不切换入口。通过后原子替换 active 链接、重启独立进程并实际执行 SDK 探测。探测失败切回上一个活动版本，首次安装失败则停止服务。旧目录保留用于回退。回退前核对该版本授权仍然有效，再运行 `"$base/active/app/ops/activate" rollback`。如须立即撤销访问，停止服务、撤销客户端授权并轮换凭据，不能依赖数据回退。

## 客户端接入

官方 Python MCP SDK 使用 Streamable HTTP，连接 `http://127.0.0.1:8765/mcp/gtm`。使用已获授权的客户端凭据，可通过 `CATFORGE_GTM_TOKEN` 或 systemd 的 `gtm-token` 凭据注入。命令只向标准输出写 JSON，写文件时先设 `umask 077`。

```sh
python3 ops/client.py "$FULL_MODEL" --verify
python3 ops/client.py "$SKU" --lookup sku --view both
python3 ops/client.py "$COMPETITOR_MODEL" --report
python3 ops/client.py --own "$OWN_MODEL" --report
python3 ops/client.py --own "$OWN_MODEL" "$COMPETITOR_MODEL" --channel "$CHANNEL" --report
```

默认调用检查工具发现和结构化结果。用 `--report` 直接查看中文简报和问题答案。`--verify` 还核对未认证与错误凭据拒绝、型号和编码一致、版本锁定、越权、未知型号和命中后的单款收窄。客户程序可直接读取 `structuredContent`。选购方向、覆盖和原榜含义见[接口说明](../README.md)。完整 SDK 结果包含授权数据，不上传公开 CI 或 GitHub。
