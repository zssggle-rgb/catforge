# CatForge 团队脑

在选定的 Linux 脑主机上运行，使用 Python 3.11+ 标准库、可用的 Docker、该用户的 systemd manager，以及已安装的 GBrain 和带 pgvector 的 PostgreSQL 16 镜像。用户服务需在 SSH 登出后保持运行。示例配置在 `configs/brain/team-test.json`。每个目标占一个数据库容器、具名数据卷、GBrain 工作目录、团队 OAuth 写入身份和两个回环端口。安装程序、数据库初始化和团队读写可分别验证。

1. 复制示例为环境私有配置。填写目标名、状态目录、来源、两个空闲端口，指定主机上的 GBrain 可执行文件及本机已有的数据库镜像。示例也支持通过 `CATFORGE_GBRAIN_BIN`、`CATFORGE_POSTGRES_IMAGE` 提供后二者。建议用镜像 digest 或本地 image ID。数据库凭据由程序在目标上生成。
2. 在目标主机上运行以下命令，将路径替换成该主机的环境配置路径。

   ```sh
   python3 tools/team_brain/brain.py plan --config /path/to/target.json
   python3 tools/team_brain/brain.py ensure --config /path/to/target.json
   python3 tools/team_brain/brain.py ensure --config /path/to/target.json
   python3 tools/team_brain/brain.py verify --config /path/to/target.json
   ```

3. 两次 ensure 的 `brain_id` 相同，第二次返回 `reuse`。建立后可将此 ID 填入配置的可选字段 `expected_brain_id`，防止在其他主机或空登记目录误建同名脑。verify 通过一次 OAuth 连接写入一页带 UUID 的验收记录，再通过新取得的 OAuth 令牌读回。每次连接都比对身份、来源和 GBrain 实例，回读校验页面全文摘要。再次 verify 也会检查上一张验收页。
4. `state_root/name/target.json` 保存目标登记，`verify-<UUID>.json` 保存各次回执。发布客户端从该目录的私有 `team-writer.json` 获取源绑定的 OAuth 配置。客户端在主机本地使用回环地址；跨机访问通过获准的 SSH 隧道或独立配置的安全入口。真实凭据文件只交付给获准的运行身份。数据库端口和 MCP 服务均绑定回环。

同名但归属不符、已登记的存储丢失或实例 ID 改变会产生错误。中断后用原配置再次 ensure。迁移到新实例时使用新目标名与新的空闲端口，分别留存两个目标的回执，之后由 CatForge 发布器重放资产包。建脑阶段只写技术验收页，SKU 数据源由建图程序单独配置。

## 外部共享集群

上述独立容器仍为默认模式。使用已预置的 PostgreSQL 16 集群时，在独立目标配置中指定 `shared_cluster` 为集群登记 UUID，`postgres_port` 为本机回环接口的集群端口。可省略 `postgres_image`。程序使用本机 `psql`，不会创建或重启公共服务，不能用它接管已有脑。每个脑独立分配 `mcp_port`、工作目录、GBrain 身份、来源与授权。

管理员预先按目标名建独立库和同名登录角色。例如 `freezer-test` 对应 `cf_freezer_test`，映射为前缀 `cf_` 加上目标名，连字符改为下划线。数据库备注须为 `catforge:<集群 UUID>:<原目标名>`。预装 vector。撤销公共 CONNECT，只让该角色访问其自有业务库。角色需拥有对应数据库，不允许是超级用户、另有角色成员身份、创建角色或库、复制或绕过行级策略。程序在预检时检查与其他 `cf_` 库的双向访问。密码文件位于 `state_root/cluster-credentials/<原目标名>`，由运行身份持有，权限 0600，不使用符号链接。凭据不得出现在任务单或回执中。

空库可用独立目标名和工作目录执行上面的 plan、ensure、verify 流程。已迁移的旧数据库需要独立迁移登记与身份核实。禁止直接修改原目标登记来复用旧授权。现场试点先在隔离环境验证旧库恢复，再按[设计中的切换条件](../../docs/category-brain/storage-lifecycle.md)单品类验收。

单元测试在 `tools/team_brain` 目录执行 `python3 -m unittest -v test_brain`。GitHub Actions 的一次性 PostgreSQL 服务另测权限隔离、回收事务和连续回放。GBrain 原生安装、OAuth 写入与回切仍需隔离副本验收。
