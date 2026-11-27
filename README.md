# Jira NCP Live Monitor

Jira NCP Live Monitor 是一个面向 NOC 和值班人员的只读 Jira Service Management（JSM）实时监控面板。服务端定时轮询指定队列，把工单及变更写入 PostgreSQL，并通过 SSE 将新事件实时推送到浏览器。

当前版本：`V1.1.2`

## 1. 监控范围

默认监控目标：

- Jira Cloud ID：`8f6b9c53-7db0-4f7e-8b9a-fc7069669f32`
- Service Desk：`NCP - Service Desk`
- Service Desk ID：`68`
- 队列：`NCP ALL PENDING`
- Queue ID：`172`
- 默认轮询间隔：`20` 秒

项目可以识别：

- 新工单进入监控队列：`NEW`
- 工单离开监控队列：`REMOVED`
- 状态变化：`STATUS`
- 经办人变化：`ASSIGNEE`
- 优先级变化：`PRIORITY`
- 新增 JSM 内部或公开评论：`COMMENT`
- SLA 从未超时变为超时：`SLA_BREACHED`
- 当前队列中的工单列表

本项目只读取 Jira 数据，不会创建、修改或删除 Jira 工单。

## 2. 系统架构

```text
Jira Service Management
        |
        | REST API 定时轮询
        v
FastAPI Jira Poller
        |
        +--> PostgreSQL 持久化
        |
        +--> SSE 实时事件流
        |
        v
Web Dashboard
```

轮询器运行在后端服务中，不依赖浏览器保持打开。关闭浏览器后，只要 Docker 服务、网络和 Jira 凭据仍然有效，后端会继续监控并保存工单更新；重新打开页面后可以查看已保存的事件。

## 3. 部署前提

部署服务器需要：

- Docker Engine
- Docker Compose v2（使用 `docker compose` 命令）
- 能访问 `api.atlassian.com`
- 一个有权查看目标 JSM 服务台、队列和工单的 Atlassian 账号
- 服务器端口 `8080` 可供需要访问面板的客户端连接，或由反向代理转发

建议生产环境使用专用的只读服务账号。用于创建 Token 的账号必须是目标 Service Desk 的 Agent，并具有查看目标项目、队列、工单及评论的权限。API Token 的作用域不会赋予账号原本没有的 Jira 权限。

## 4. 获取 Jira API Token

Atlassian 官方名称是 **API Token**，有时也会被称为 Jira API Key。本项目使用 Atlassian 账号邮箱和 API Token 进行 HTTP Basic Authentication，不使用账号登录密码。

### 4.1 创建带作用域的 Token

1. 使用准备运行监控的 Atlassian 账号登录 [Atlassian API Token 管理页面](https://id.atlassian.com/manage-profile/security/api-tokens)。
2. 如页面要求，使用邮件验证码完成身份验证。
3. 选择 **Create API token with scopes**（创建带作用域的 API Token）。
4. 输入便于识别的名称，例如 `jira-ncp-live-monitor`。
5. 设置有效期。Atlassian 当前允许设置 `1–365` 天，建议根据公司的凭据轮换策略选择，并提前安排更新。
6. 选择产品 **Jira**。
7. 添加以下经过本项目验证的只读 Classic scopes：

   - `read:jira-work`
   - `read:jira-user`
   - `read:servicedesk-request`

8. 检查权限列表，确认没有授予 write、delete 或 admin 类作用域，然后创建 Token。
9. 立即复制 Token 并保存到密码管理器。Token 只会完整显示一次，离开页面后无法再次查看。

> 如果组织的身份验证策略禁止用户创建或使用 API Token，需要联系 Atlassian 组织管理员。管理员也可以创建专用 Service Account，再为该账号创建带作用域的 Token。

带作用域的 Token 必须通过下面的 Atlassian API 网关调用 Jira，本项目已经按此方式实现：

```text
https://api.atlassian.com/ex/jira/{cloudId}
```

官方说明：

- [管理 Atlassian API Token](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/)
- [Jira Cloud REST API 认证与基础路径](https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro)

### 4.2 Token 安全要求

- 不要把 Token 写进 `README.md`、脚本、镜像或 Git 仓库。
- 不要在聊天、工单或日志中粘贴 Token。
- 不要为本监控授予写入、删除或管理员权限。
- Token 泄露时应立即在 Atlassian Token 管理页面撤销并重新创建。
- Token 到期后，更新 `.env` 中的 `JIRA_TOKEN`，再重启应用容器。

## 5. 获取 Jira Cloud ID

在浏览器中打开以下地址，把域名替换为自己的 Jira Cloud 站点：

```text
https://<your-site>.atlassian.net/_edge/tenant_info
```

例如：

```text
https://ytlaicloud.atlassian.net/_edge/tenant_info
```

页面会返回类似内容：

```json
{"cloudId":"8f6b9c53-7db0-4f7e-8b9a-fc7069669f32"}
```

将 `cloudId` 的值填写到 `.env` 的 `JIRA_CLOUD_ID`。Cloud ID 与 Organization ID 不是同一个标识。

官方说明：[查找 Atlassian Cloud ID](https://support.atlassian.com/jira/kb/retrieve-my-atlassian-sites-cloud-id/)

## 6. 配置项目

进入项目目录并复制环境变量模板：

```bash
cd jira-ncp-live-monitor-v1.1.2
cp .env.example .env
```

编辑 `.env`：

```bash
vi .env
```

完整配置示例：

```dotenv
# Jira
JIRA_EMAIL=your-account@example.com
JIRA_TOKEN=REPLACE_WITH_YOUR_API_TOKEN
JIRA_CLOUD_ID=REPLACE_WITH_YOUR_CLOUD_ID
JIRA_SITE_URL=https://your-site.atlassian.net

# 监控队列
JIRA_SERVICE_DESK_ID=68
JIRA_QUEUE_ID=172
JIRA_MONITOR_NAME=NCP ALL PENDING

# 轮询设置
POLL_INTERVAL=20
JIRA_TIMEOUT=30

# PostgreSQL
POSTGRES_DB=jira_monitor
POSTGRES_USER=jira_monitor
POSTGRES_PASSWORD=REPLACE_WITH_A_STRONG_PASSWORD
DATABASE_URL=postgresql+asyncpg://jira_monitor:REPLACE_WITH_THE_SAME_PASSWORD@db:5432/jira_monitor

# 应用
APP_PORT=8080
EVENT_RETENTION_DAYS=90
```

注意：

- `JIRA_EMAIL` 必须是创建 API Token 的 Atlassian 账号邮箱。
- `POSTGRES_PASSWORD` 与 `DATABASE_URL` 中的密码必须完全一致。
- 如果数据库密码包含 `@`、`:`、`/`、`#` 等保留字符，需要在 `DATABASE_URL` 中进行 URL 编码。
- `.env` 已被 `.gitignore` 忽略，不要取消该规则。

## 7. 启动服务

构建并在后台启动：

```bash
docker compose up -d --build
```

查看容器状态：

```bash
docker compose ps
```

正常情况下，数据库容器应为 `healthy`，应用容器应为 `running`。

查看应用日志：

```bash
docker compose logs -f app
```

退出日志跟踪请按 `Ctrl+C`，不会停止容器。

### 7.1 升级现有部署

从较早版本升级时，保留现有 PostgreSQL 数据卷，重新构建应用容器即可：

```bash
git pull
docker compose up -d --build app
docker compose logs --tail=100 app
```

应用会在 Jira 轮询器启动前执行幂等数据库升级。旧版的 `issues.sla_remaining_ms INTEGER` 会自动转换为 `BIGINT`，以支持 SLA 超时超过约 24.9 天时产生的负毫秒数；已经是 `BIGINT` 的数据库不会重复修改。

可以在升级后确认字段类型：

```bash
docker compose exec db sh -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\d+ issues"'
```

结果中的 `sla_remaining_ms` 类型应为 `bigint`。升级时不要运行 `docker compose down -v`，该命令会删除 PostgreSQL 数据卷和历史监控数据。

### 7.2 GitHub 容器镜像

推送到 `main` 后，GitHub Actions 会使用 `backend/Dockerfile` 构建 Linux amd64 应用镜像，并推送到 GitHub Container Registry（GHCR）。也可以在仓库的 **Actions → Publish container image → Run workflow** 中选择 `main` 手动运行。发布使用 GitHub 自动提供的 `GITHUB_TOKEN`，Jira 和飞书凭据仍由部署服务器的 `.env` 提供。

构建成功后，可在仓库的 **Packages** 中查看镜像。`latest` 指向最近发布的构建，`sha-<完整提交 SHA>` 可用于选择指定构建。

```bash
docker pull ghcr.io/hlqs-git/jira-live-monitor:latest
```

如果镜像包为私有，拉取前使用有包读取权限的 GitHub 账号和带 `read:packages` 权限的 personal access token（classic）登录 `ghcr.io`。镜像运行时仍需要 PostgreSQL 和第 6 节的运行时配置。

## 8. 验证部署

### 8.1 验证 Jira Token 和队列权限

可以在安全终端中执行下面的命令。`curl` 会提示输入密码，此处应输入 API Token；这种方式不会把 Token 直接写入命令历史。

```bash
curl --user "your-account@example.com" \
  --header "Accept: application/json" \
  "https://api.atlassian.com/ex/jira/YOUR_CLOUD_ID/rest/servicedeskapi/servicedesk/68/queue/172/issue?limit=1"
```

成功时返回 HTTP `200` 和 JSON 队列数据。如果账号无权查看队列，可能返回 `403`；邮箱、Token 或 Cloud ID 错误通常会返回 `401` 或认证失败信息。

### 8.2 验证监控服务

浏览器访问：

```text
http://SERVER_IP:8080
```

当前部署示例：

```text
http://192.168.12.149:8080/
```

也可以检查以下接口：

| 地址 | 用途 |
| --- | --- |
| `http://SERVER_IP:8080/api/health` | 轮询状态、最后成功时间和错误信息 |
| `http://SERVER_IP:8080/api/issues` | 当前队列工单 |
| `http://SERVER_IP:8080/api/events` | 最近的工单变更事件 |

`/api/health` 中重点关注：

- `ok`：最近是否至少成功轮询过一次
- `initialized`：是否已建立初始基线
- `last_poll_at`：最后一次轮询时间
- `last_success_at`：最后一次成功轮询时间
- `last_error`：最近一次轮询错误

## 9. 首次运行行为

第一次成功轮询只用于建立基线：

- 当前队列中的存量工单会保存到数据库。
- 存量工单不会全部生成 `NEW` 事件，避免首次启动时产生大量误报。

基线建立后：

- 新工单出现在 Queue `172`：生成 `NEW`
- 已存在的工单离开队列：生成 `REMOVED`
- 出现新的 changelog ID：生成相应的状态、经办人或优先级变化事件
- 出现新的 comment ID：生成 `COMMENT`
- SLA 从 `breached=false` 变为 `breached=true`：生成 `SLA_BREACHED`

## 10. 实时提醒和未读状态

V1.1 增加了以下提醒功能：

- 未读变更数量
- 新 SSE 事件约 3 秒闪烁提示
- Current Queue 中的单工单未读数量
- **Mark all as read**（全部标为已读）
- 浏览器标题未读数量，例如 `(3) Jira NCP Live Monitor`
- 工单 Key 直达 Jira 页面
- 区分内部评论与客户/公开回复
- 可选声音提醒
- 可选桌面通知
- 对 `NEW`、`COMMENT`、`STATUS` 和 `SLA_BREACHED` 事件发出声音或桌面提醒

已读位置和提醒开关保存在浏览器 `localStorage` 中，因此不同电脑或浏览器有各自独立的已读状态，不会修改 Jira 数据。

### 10.1 桌面通知限制

浏览器桌面通知要求页面处于安全上下文：

- `https://...`：支持，前提是证书受客户端信任。
- `http://localhost:8080`：浏览器通常作为本机开发例外处理。
- `http://192.168.12.149:8080`：不是安全上下文，Chrome/Edge 不会提供 Notification API，因此按钮会一直显示 `Desktop Notify: OFF`。

需要桌面通知时，请使用受信任证书和 HTTPS 反向代理，例如：

```text
浏览器
  | HTTPS
  v
Nginx / Caddy / 内部反向代理
  | HTTP
  v
192.168.12.149:8080
```

配置 HTTPS 后，还需要在浏览器的网站权限以及 Windows“设置 → 系统 → 通知”中允许通知。

当前版本使用普通网页通知而不是 Service Worker Push：

- 页面打开时，可以通过 SSE 收到实时通知。
- 浏览器关闭后，后端仍会继续轮询并保存事件。
- 浏览器完全关闭时不会弹出桌面通知；重新打开页面后可查看数据库中已保存的更新。

## 11. 日常运维

查看状态：

```bash
docker compose ps
```

查看最近 200 行应用日志：

```bash
docker compose logs --tail=200 app
```

重启应用：

```bash
docker compose restart app
```

修改 `.env` 后重新创建容器：

```bash
docker compose up -d --force-recreate app
```

停止并移除容器和网络，但保留 PostgreSQL 数据卷：

```bash
docker compose down
```

停止服务并删除 PostgreSQL 数据卷：

```bash
docker compose down -v
```

> `docker compose down -v` 会永久删除监控数据库和历史事件，请确认不再需要数据后再执行。

## 12. 多队列支持

当前版本通过 `.env` 监控一个队列：

```dotenv
JIRA_SERVICE_DESK_ID=68
JIRA_QUEUE_ID=172
JIRA_MONITOR_NAME=NCP ALL PENDING
```

未来版本可以改为 YAML 或数据库中的监控列表，例如：

```yaml
monitors:
  - name: NCP ALL PENDING
    service_desk_id: 68
    queue_id: 172
  - name: DGX Pending
    service_desk_id: 35
    queue_id: 123
```

数据库表已经包含 `monitor_name` 字段，为后续多队列支持预留了结构。

## 13. 安全建议

- 应用只从环境变量读取 Jira API Token，HTTP API 不会返回 Token。
- 生产环境优先使用专用只读服务账号，不要使用高权限个人管理员账号。
- 定期轮换 Token，并记录到期日期。
- 不要向公网直接暴露 `8080` 端口。
- 超出可信管理网络时，应放在内部 HTTPS 反向代理、SSO、VPN 或访问控制之后。
- 定期备份 PostgreSQL 数据卷或数据库。
- 变更 Token 后检查 `/api/health` 的 `last_success_at` 是否继续更新。

## 14. 常见问题

### `/api/health` 返回 `ok: false`

先查看：

```bash
docker compose logs --tail=200 app
```

再检查 `last_error`。常见原因包括 Jira Token 无效、Token 已过期、Cloud ID 错误、网络无法访问 Atlassian 或数据库未就绪。

### Jira API 返回 `401 Unauthorized`

检查：

- `JIRA_EMAIL` 是否为创建 Token 的账号邮箱
- `JIRA_TOKEN` 是否复制完整、已经过期或被撤销
- `JIRA_CLOUD_ID` 是否属于正确的 Jira 站点
- 带作用域 Token 是否通过 `api.atlassian.com/ex/jira/{cloudId}` 调用

### Jira API 返回 `403 Forbidden`

检查 Token 是否具有所需只读作用域，以及账号是否为目标 Service Desk 的 Agent、是否有 Browse Projects 和查看目标队列的权限。

### 页面正常但队列为空

检查：

- `JIRA_SERVICE_DESK_ID` 和 `JIRA_QUEUE_ID` 是否正确
- 创建 Token 的账号在 Jira 网页中能否看到相同队列
- 队列当前是否确实有工单
- 队列配置是否返回面板需要显示的字段

### 桌面通知按钮无法打开

如果使用 `http://<局域网IP>:8080` 访问，这是浏览器安全限制。请配置受信任的 HTTPS 入口，再在浏览器的网站设置中允许通知。

### 关闭浏览器后是否继续监控

会。轮询运行在后端容器中，与浏览器无关。但浏览器完全关闭期间不会出现桌面弹窗或声音，事件会保存在 PostgreSQL 中，重新打开页面后可查看。


## 飞书机器人通知

系统可将 `NEW`、`REMOVED`、`STATUS`、`ASSIGNEE`、`PRIORITY`、`COMMENT` 和 `SLA_BREACHED` 七类事件发送到一个飞书群。

1. 在目标飞书群的机器人设置中添加“自定义机器人”。
2. 在安全设置中启用“签名校验”，复制 Webhook 地址和签名密钥。
3. 在服务器未纳入 Git 的 `.env` 中配置：

```dotenv
FEISHU_ENABLED=true
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/YOUR_WEBHOOK_ID
FEISHU_SECRET=YOUR_SIGNING_SECRET
FEISHU_TIMEOUT=10
FEISHU_MAX_RETRIES=3
FEISHU_QUEUE_SIZE=1000
```

4. 运行 `docker compose up -d --force-recreate app` 重新创建应用容器。
5. 创建或更新一张测试工单，确认群内卡片内容及“打开 Jira 工单”按钮正确。

通知通过进程内有界队列异步发送，不会阻塞 Jira 轮询。临时网络错误、HTTP `429`、HTTP `5xx` 和飞书限流会按短间隔重试；队列已满时会丢弃新通知并记录警告。应用关闭时最多等待 10 秒排空队列，进程崩溃或重启时尚未发送的内存任务不会保留。

启用通知但缺少 Webhook 或签名密钥时，应用会在启动阶段报告配置错误。排查时运行 `docker compose logs --tail=200 app`。

不要把真实 Webhook、签名密钥或通知载荷粘贴到 Git、工单、聊天、日志或截图中。

## 15. 版本记录

### V1.1.2

- 修复 Live Changes 中 `NEW` 徽标与事件类型标签重叠的问题。
- 将 `NEW` 和事件类型放入同一个 Flex 徽标容器。

### V1.1.1

- Jira 轮询器和数据库逻辑保持不变。
- 未读事件在刷新页面后继续保留，直到点击 **Mark all as read**。
- 新 SSE 事件约闪烁 3 秒。
- 页面显示最后确认已读的时间。
- 更突出地显示客户/公开回复。
- 为静态资源增加版本标识，降低升级后浏览器缓存旧文件的风险。

### V1.1

- 增加未读计数、单工单变更徽标和浏览器标题计数。
- 增加桌面通知与声音提醒开关。
- 增加工单链接以及内部评论/公开回复区分。

## 16. 相关官方文档

- [管理 Atlassian API Token](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/)
- [查找 Atlassian Cloud ID](https://support.atlassian.com/jira/kb/retrieve-my-atlassian-sites-cloud-id/)
- [Jira Cloud Platform REST API](https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro)
- [Jira Service Management Cloud REST API](https://developer.atlassian.com/cloud/jira/service-desk/rest/intro/)
