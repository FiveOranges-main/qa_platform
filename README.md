# QA Platform

一个 **profile 驱动的问答测试平台**：把“问答采集 → 判定 → 报告”和“取数 → 核验 → 拓展用例”整合到同一条流水线里。

设计依据见 [`DESIGN.md`](./DESIGN.md)。本 README 说明如何使用。

---

## 1. 平台能力

- **profile 驱动**：判定模式、维度、阈值、报告展示字段全部来自 profile。
- **版本冻结**：任务创建时写入 `profile_sha256`，老任务按当时口径复现。
- **两种判定模式**：
  - `binary`：通过 / 不通过 / 未采集
  - `score`：五维评分、扣分归因、扣分分布
- **任务化执行**：SQLite 持久化任务状态，后台队列执行，SSE/状态事件落盘。
- **人工闸门**：过滤字段未确认、拓展用例待审核时任务停在 `WAIT_CONFIRM`。
- **断点续跑**：只补 `progress.json` 中无答案的题。
- **人工判读**：关闭自动判读后进入 `WAIT_REVIEW`，逐题录入判定/分数，全部完成后自动生成报告。
- **模型判读**：可选，固定 system prompt + JSON schema + `temperature=0`。
- **取数拓展**：模板 × `data.json` 数据行生成用例，字段值可溯源。
- **报告中心**：已发布报告快照、拓展 diff、跨轮次基线、失败题稳定性分析、事件存证。

---

## 2. 环境准备

### Python

代码使用 Python 标准库实现，推荐 Python 3.10+，当前验证环境为 Python 3.12。

依赖通过 `requirements.txt` 安装：

```powershell
python -m pip install -r requirements.txt
```

包含：

```text
pytest             开发测试
psycopg[binary]    PostgreSQL 后端驱动
```

默认本地启动仍使用 SQLite；Docker Compose 部署使用 PostgreSQL。不依赖 `pyyaml`、`flask`、`fastapi`、`requests`。

### 内置适配器

平台默认使用仓库内置适配器，不依赖本机 WorkBuddy skill：

```text
scripts/adapters/collector/collect.py          # 浏览器 cURL / HTTP/SSE 采集
scripts/adapters/collector/personal_agent.py   # 正式 Agent API 采集
scripts/adapters/source/                       # 取数与核验
scripts/adapters/report/rules.py         # 报告评分规则
```

可在 `GET /api/health` 中检查适配器是否齐全。

旧的本地 skill 只作为兼容项保留。只有显式开启时才使用：

```json
{
  "runtime": {
    "use_builtin_adapters": true,
    "allow_local_skills": true
  }
}
```

或设置对应 skill 目录：

```powershell
$env:QA_SKILLS_HOME = "你的 skills 根目录"
```

### 取数适配器配置

仓库提供脱敏模板：

```text
config/adapters/k3cloud.example.json
config/adapters/ontoqa.example.json
```

真实配置复制到同名不带 `.example` 的文件后填写：

```powershell
Copy-Item config/adapters/k3cloud.example.json config/adapters/k3cloud.json
```

真实 `config/adapters/*.json` 已加入 `.gitignore`，不会进入 Git。

### 配置

可选复制示例配置：

```powershell
Copy-Item config/platform.example.json config/platform.json
```

配置优先级由 `scripts/platform_config.py` 决定；凭证不写进配置文件。

---

## 3. 凭证

业务 Cookie 推荐直接粘贴 cURL，由平台自动解析；Cookie / CSRF 保存到本机 `runs/.credentials.json`（已加入 `.gitignore`），服务重启后自动恢复；任务 `curl.txt` 始终脱敏，Cookie 不写 SQLite、不写日志。

也可以通过环境变量提供 Cookie，作为兼容方式。

| 变量 | 用途 |
|---|---|
| `QA_COOKIE` | 被测问答站 Cookie |
| `K3_COOKIE` | 取数站 Cookie |
| `QA_MODEL_PROVIDER` | 模型协议：`openai`（默认）/ `azure` / `generic` |
| `QA_MODEL_API_URL` | 模型地址；支持基础地址（自动补 `/chat/completions`）或完整地址 |
| `QA_MODEL_API_KEY` | 模型 API Key |
| `QA_MODEL_NAME` | 模型名，默认 `deepseek-v4.1-flash` |
| `QA_ADMIN_USER` | 首次启动时创建的管理员用户名（可选） |
| `QA_ADMIN_PASSWORD` | 首次启动时创建的管理员密码（至少 8 位，可选） |

忘记本地用户密码时，可在服务所在机器执行：

```powershell
python scripts/manage_users.py list
python scripts/manage_users.py reset <用户名>
```

命令会交互式要求输入新密码；密码只在本地写入 `config/users.json`，不会进入 Git。

其他变量：

| 变量 | 用途 |
|---|---|
| `QA_MODEL_VERSION` | 模型版本，可选 |
| `QA_ASSISTANT_REF` | 被测助手标识，可选；也可从 cURL 解析 |
| `QA_SERVER_HOST` | 服务监听地址，默认 `127.0.0.1` |
| `QA_SERVER_PORT` | 服务端口，默认 `8765` |
| `QA_DATABASE_BACKEND` | 数据库后端：`sqlite`（默认）或 `postgres` |
| `QA_DATABASE_URL` | PostgreSQL 连接串，使用 postgres 后端时必填 |
| `FRONT_BIND_HOST` | Compose gateway 对外绑定地址，默认 `127.0.0.1` |
| `GATEWAY_PORT` | Compose gateway 对外端口，默认 `8765` |
| `POSTGRES_DB` | Compose PostgreSQL 数据库名 |
| `POSTGRES_USER` | Compose PostgreSQL 用户名 |
| `POSTGRES_PASSWORD` | Compose PostgreSQL 密码 |
| `QA_API_TOKEN` | 兼容旧脚本的服务端 API Token；界面不再提供输入框，日常使用用户账号登录 |
| `QA_ALLOWED_ORIGINS` | CORS 白名单，逗号分隔；为空表示只允许同源 |
| `QA_LOCK_TTL_SECONDS` | 账号锁租约秒数，默认 `300` |

设置示例：

```powershell
$env:QA_COOKIE = "..."
$env:K3_COOKIE = "..."
$env:QA_MODEL_API_URL = "..."
$env:QA_MODEL_API_KEY = "..."
$env:QA_MODEL_NAME = "..."
$env:QA_API_TOKEN = "..."
```

### 推荐方式：直接粘贴 cURL

在“新建任务”页面直接粘贴浏览器复制的 cURL：

```text
被测 web cURL  → 自动解析 QA_COOKIE / QA_CSRF / assistantRef
取数 web cURL  → 自动解析 K3_COOKIE / K3_CSRF
```

被测 web cURL 必须包含两条命令：

```text
POST .../sessions           创建会话
POST .../sessions/{id}/messages   发消息
```

可以一次复制两条，空行或相邻粘贴都能识别。如果只有 `stream` 请求，任务会在创建前被拦截，避免采集阶段才报 `exit=1`。

平台会：

1. 从 `-b` / `-H 'Cookie: ...'` 中提取 Cookie
2. 从 `X-Csrf-Token` / `X-Xsrf-Token` 等头中提取 CSRF
3. 生成脱敏后的 cURL 文件写入 `runs/<task_id>/curl.txt`
4. 原始 Cookie 保存到本机凭证文件，服务重启后自动恢复
5. 子进程运行时通过环境变量注入 Cookie

对应 API：

```text
POST /api/credentials/import
GET  /api/credentials
POST /api/credentials/clear
```

也可在创建任务时直接传：

```json
{
  "target": {"curl_text": "完整 cURL，含 Cookie", "cookie_env": "QA_COOKIE"}
}
```

`curl_text` 不会被保存；落盘的是脱敏后的 `curl.txt`。

---

## 4. 启动 Web 平台

```powershell
# 仅运行平台时不需要安装依赖
python scripts/server.py

# 运行自动化测试时先安装开发依赖
python -m pip install -r requirements.txt
python -m pytest -q
```

浏览器打开：

```text
http://127.0.0.1:8765/
```

Windows 也可使用：

```powershell
.\start.bat
```

页面包含五个视图：

| 视图 | 作用 |
|---|---|
| 总览 | 任务数、通过率、最近任务 |
| 任务中心 | 任务状态、批量操作、重跑、详情抽屉、用例结果 |
| 报告中心 | 已发布报告快照的浏览和下载入口 |
| 判卷标准 | 查看/编辑/删除判卷标准，保存为新版本 |
| 新建任务 | 创建 run_only / expand_and_run 任务 |

### 4.1 Docker Compose 部署

仓库提供：

```text
Dockerfile.web
Dockerfile.api
docker-compose.yml
docker-entrypoint.sh
nginx.conf
scripts/deploy.sh
.dockerignore
.env.example
```

Compose 包含四个主要服务：

```text
web       静态前端镜像，只暴露内网 80
api       后端 Web + API + worker，只暴露内网 8765
postgres  PostgreSQL 数据库，不对外暴露端口
gateway   nginx 网关，唯一对外入口，通过 nginx.conf 串联 web/api
```

`nginx.conf` 路由：

```text
/         → web:80
/api/     → api:8765
/tasks    → api:8765
/reports/ → api:8765
```

部署步骤：

```bash
cp .env.example .env
# 编辑 .env，填写 PostgreSQL 密码、模型 API、管理员初始密码等信息

docker compose up -d
```

如果使用本地构建镜像，可：

```bash
docker compose build web api
docker compose up -d
```

查看状态与日志：

```bash
docker compose ps
docker compose logs -f api
docker compose logs -f gateway
docker compose logs -f postgres
```

健康检查：

```bash
curl http://127.0.0.1:${GATEWAY_PORT:-8765}/api/health
```

数据持久化目录：

```text
./data/runs       → /app/runs
./data/profiles   → /app/profiles
./data/config     → /app/config
./data/postgres   → PostgreSQL 数据目录
```

首次启动时，PostgreSQL 自动建表；api 容器自动补齐默认配置和判卷标准。已有文件不会被覆盖。

默认只绑定本机：

```text
127.0.0.1:8765
```

如需局域网直接访问，可在 `.env` 中设置：

```bash
FRONT_BIND_HOST=0.0.0.0
```

如果同机部署网关，保持 `127.0.0.1`，由外层网关转发到 gateway 端口。

如已有旧 SQLite 数据，可先执行迁移：

```bash
docker compose --profile migrate run --rm migrate
```

云效部署时，`docker-compose.yml` 中 web/api 的镜像行带有：

```text
# managed by deploy.sh
```

云效部署脚本示例：

```bash
WEB_IMAGE="harbor.wnpoint.com/qa-platform/qa-platform-web:dev-${CI_COMMIT_ID}"
API_IMAGE="harbor.wnpoint.com/qa-platform/qa-platform-api:dev-${CI_COMMIT_ID}"

bash ${DEPLOY_DIR:-/data/qa_platform}/scripts/deploy.sh "$WEB_IMAGE" "$API_IMAGE"
```

脚本只从 `.env` 读取 `GATEWAY_PORT` / `FRONT_HOST_PORT`，不会整份加载 `.env`。
云效 Secret 优先，不会被 `.env` 中的占位符覆盖。

脚本会完成：

```text
项目级 Harbor 登录（独立 DOCKER_CONFIG）
拉取 web/api 镜像
更新 compose 中受管 image 行
全部重建服务（含 gateway）
通过 gateway /api/health 检查
失败时回滚到上一组镜像
```

容器重建不会丢失挂载目录中的数据。

当前 Docker 部署形态是单实例 api worker + PostgreSQL，不适合直接开多个 worker 副本。

---

## 4.1 开放测试接口（plan_id）

平台支持外部平台通过内置测试计划触发测试。外部平台不上传用例或测试计划，只传 `plan_id`。

```text
GET  /api/openapi/test-plans                    获取已启用测试计划
POST /api/openapi/test-plans/{plan_id}/run      触发测试，返回 run_id
GET  /api/openapi/test-runs/{run_id}            查询运行状态与 HTML 报告链接
```

请求触发示例：

```json
{"request_id": "external-001"}
```

返回示例：

```json
{
  "run_id": "run_xxx",
  "plan_id": "smoke-agent-a",
  "plan_version": 1,
  "state": "CREATED",
  "case_count": 4,
  "report_url": "/tasks/run_xxx/report"
}
```

开放测试固定使用正式 Agent API，不提供浏览器 cURL 模式。

### 4.1.1 Agent 与测试资产

Agent 不在前端手工配置，平台实时调用：

```text
GET /api/v1/app/assistants
```

获取当前用户有权访问的 Agent。拉取失败时页面直接报错，不缓存、不回退。

正式 API 接入参数放在本地配置：

```text
config/platform.json 的 openapi 段
.env / 部署环境变量
```

包括：

```text
QA_OPENAPI_BASE_URL
QA_OPENAPI_PRINCIPAL_REF
QA_OPENAPI_IDENTITY_ISSUER（可选）
QA_OPENAPI_IDENTITY_SUBJECT（可选）
PA_CLIENT_ID
PA_CLIENT_SECRET
PA_SUBJECT_TOKEN
```

前端只配置两类业务资产：

```text
1. 按 assistant_ref 维护功能域标准测试集
   例如：基础查询集 / 订单履约集 / 采购付款集 / BOM 集

2. 测试计划
   例如：所有 Agent 冒烟测试 / 所有 Agent 回归测试 / 指定 Agent 冒烟测试
```

测试计划支持：

```text
scope = all              所有 Agent
scope = selected         指定 assistant_ref
strategy = smoke         每个 Agent 的每个测试集挑 1 条
strategy = regression    选中 Agent 的全部用例
```

执行时每条用例携带自己的 `assistant_ref`，平台按用例调用对应 Agent；最终生成一份 HTML 报告，报告中按 Agent 分组，表格中标注测试集名称。

如果 run 返回 `awaiting=form|confirmation`，平台不会自动确认，而是记录为失败并提示人工处理。

## 5. 快速创建任务

### 5.0 测试用例集：上传 Excel

前端“测试用例集”已改为上传 `.xlsx` 文件。平台先做确定性解析；表头无法识别时，AI 只识别表结构并返回列映射，平台校验后按映射读取单元格。上传后先显示预览，用户点击“确认使用当前解析结果”后才写入用例集。选择文件后自动调用：

```text
POST /api/cases/import
```

一份测试集只支持一个角色助手。若 Excel 含“目标助手 / assistantRef / 角色”列，多行必须是同一个助手；出现多个不同角色时会拒绝导入并提示按助手拆分。若 cURL 中已声明 `assistantRef`，两者必须一致。

Excel 中若含评判标准列，平台会优先按表内标准判卷；五个维度分数只作为参考和区间内微调。支持的列包括：

```text
预期回答要点 / 评判标准 / 判定标准 / 验收标准 / 评分标准 / 参考答案 / 金标
核对关键值 / 关键值 / 核对点
不通过标准 / 负例标准 / 错误标准
人工判定 / 判定结果 / 判定
判定依据 / 判定理由
```

若表格没有评判标准列，也允许导入，该批用例只按五维评分。上传后前端会显示识别到的评判标准列及有/无标准的题数。

请求体：

```json
{
  "filename": "cases.xlsx",
  "content_base64": "<xlsx 文件的 base64 内容>"
}
```

响应：

```json
{
  "cases": [
    {
      "qid": "SM-BR-01",
      "category": "BOM反查",
      "orig": "Q-01",
      "prompt": "02.05.0002 被哪些 BOM 使用？",
      "expected": "返回引用该物料的 BOM 清单……",
      "source": "original"
    }
  ],
  "summary": {
    "case_count": 30,
    "categories": ["BOM反查", "销售退货"]
  }
}
```

表头识别支持中文和英文别名：

```text
题号 / qid / 冒烟编号 / 用例编号
分类 / category / 业务域
原编号 / orig
测试问题 / prompt / 题面
预期回答要点 / expected / 预期要点 / 金标
```

平台会要求同时识别到 `prompt` 和 `expected` 两列；`qid` 缺失时自动生成 `XLSX-001` 形式的编号。

### 5.1 仅执行测试

`POST /api/tasks` 示例：

```json
{
  "mode": "run_only",
  "profile": "ontoqa-smoke-binary-v2",
  "title": "一轮新测试",
  "target": {
    "curl_file": "runs/<task_id>/curl.txt",
    "cookie_env": "QA_COOKIE"
  },
  "cases": {
    "format": "json",
    "path": "runs/<task_id>/cases.json"
  },
  "execution": {
    "auto_judge": false,
    "gap_seconds": 15,
    "fail_limit": 3,
    "probe_interval": 60
  },
  "report": {
    "include_diff": true,
    "include_sse_events": true
  }
}
```

说明：

- `auto_judge=false`：不调模型，适合已有人工判定结果。
- `auto_judge=true`：调用模型判读，必须配置模型环境变量。

前端不要求普通用户填写 JSON：

- 执行设置使用中文表单：每题间隔、连续失败上限、失败后重试间隔、自动判读开关
- 拓展设置使用中文表单：目标题数、过滤字段确认、人工审核开关
- 只有复杂模板放在“高级”折叠区，默认不需要填写

### 5.2 取数拓展后执行

```json
{
  "mode": "expand_and_run",
  "profile": "ontoqa-smoke-binary-v2",
  "target": {
    "curl_file": "runs/<task_id>/curl.txt",
    "cookie_env": "QA_COOKIE"
  },
  "source": {
    "curl_file": "runs/<task_id>/source_curl.txt",
    "cookie_env": "K3_COOKIE",
    "adapter": "k3cloud.json",
    "object": "ENG_BOM"
  },
  "cases": {
    "format": "json",
    "path": "runs/<task_id>/cases.json"
  },
  "profile": "ontoqa-smoke-binary-v2",
  "expansion": {
    "filter_field_confirmed": false,
    "target_count": 50,
    "require_review": true,
    "templates": []
  }
}
```

如果 `filter_field_confirmed=false`，任务会停在 `WAIT_CONFIRM`，不会自动继续。

---

## 6. 常用 API

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/session` | 当前会话、角色和权限 |
| POST | `/api/login` | 用户登录，返回会话 token |
| POST | `/api/logout` | 退出登录 |
| GET | `/api/users` | 用户列表（管理员） |
| POST | `/api/users/create` | 新增用户；首个用户强制为管理员 |
| POST | `/api/users/<username>/role` | 调整用户角色（管理员） |
| POST | `/api/users/<username>/password` | 重置用户密码（管理员） |
| POST | `/api/users/<username>/delete` | 删除用户（管理员） |
| GET | `/api/audit` | 查询操作审计（管理员） |
| GET | `/api/bootstrap` | 前端启动数据：任务、判卷标准、模型状态、权限和首屏用例 |
| POST | `/api/credentials/import` | 从 cURL 导入 Cookie/CSRF，脱敏持久化到本机凭证文件 |
| POST | `/api/cases/import` | 上传 Excel 并解析为标准 cases 数组 |
| GET | `/api/credentials` | 查看已导入凭证的脱敏摘要 |
| POST | `/api/credentials/clear` | 清空内存凭证 |
| GET | `/tasks` | 任务列表 |
| GET | `/api/tasks/<id>` | 任务详情 |
| POST | `/api/tasks` | 创建任务；支持 `request_id` 幂等，重复提交返回原任务 |
| POST | `/api/tasks/batch` | 批量操作任务：cancel/resume/rerun/archive/unarchive/delete/restore/purge |
| POST | `/api/tasks/<id>/confirm` | 确认过滤字段 / 提交审核 |
| POST | `/api/tasks/<id>/resume` | 续跑（只补未完成题） |
| GET | `/api/tasks/<id>/manual-review` | 获取人工判读数据 |
| GET | `/api/tasks/<id>/stability` | 获取失败题稳定性分析 |
| POST | `/api/tasks/<id>/manual-review` | 保存人工判读结果；全部完成后生成报告 |
| POST | `/api/tasks/<id>/rerun` | 重跑（清空采集/判读/报告结果，按当前用例从头执行） |
| POST | `/api/tasks/<id>/cancel` | 取消 |
| GET | `/api/tasks/<id>/view-data` | 前端用例视图数据 |
| GET | `/api/tasks/<id>/events` | 事件存证 |
| GET | `/api/tasks/<id>/review-queue` | 获取拓展审核队列 |
| GET | `/tasks/<id>/report` | 打开任务 HTML 报告（仅任务 owner/admin） |
| GET | `/api/reports` | 获取已发布报告快照列表 |
| POST | `/api/reports/publish` | 发布当前 DONE 任务的报告快照 |
| POST | `/api/reports/revoke` | 撤销报告发布；旧链接立即失效 |
| GET | `/reports/<publication_id>/report` | 打开已发布报告快照 |
| GET | `/api/profiles` | profile 列表与版本历史 |
| POST | `/api/profiles/create` | 从零新增 profile |
| POST | `/api/profiles/delete` | 删除未被任务使用的判卷标准 |
| POST | `/api/profiles` | 保存 profile 新版本 |

日常使用以本地用户会话为准。兼容旧脚本时可设置 `QA_API_TOKEN`，此时脚本请求需要携带：

```text
Authorization: Bearer <QA_API_TOKEN>
```

任务报告兼容 query 参数：

```text
/tasks/<id>/report?token=<QA_API_TOKEN>
```

前端不再提供 API Token 输入框；浏览器使用登录会话，不会读取或保存 API Token。

确认示例：

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://127.0.0.1:8765/api/tasks/<task_id>/confirm" `
  -ContentType "application/json" `
  -Body '{"filter_field_confirmed":true}'
```

带审核结果：

```json
{
  "filter_field_confirmed": true,
  "reviewed_items": [
    {"qid": "EX-xxx", "approved": true},
    {"qid": "EX-yyy", "approved": false}
  ]
}
```

---

## 7. 命令行用法

### 7.1 从既有报告抽取用例

```powershell
python scripts/extract_smoke.py `
  --src 原报告.html `
  --out runs/<task_id> `
  --profile ontoqa-smoke-binary-v2 `
  --title "测试标题" `
  --target "被测助手标识" `
  --lead "导语" `
  --truth-note "真值说明"
```

只抽部分题：

```powershell
--qid 题目ID1 --qid 题目ID2
```

标记人工复核：

```powershell
--manual-recheck 题目ID
```

### 7.2 真采集

```powershell
$env:QA_COOKIE = "..."
python scripts/run_collect.py `
  --curl-file runs/<task_id>/curl.txt `
  --out runs/<task_id>/progress.json `
  --cases runs/<task_id>/cases.json `
  --profile ontoqa-smoke-binary-v2 `
  --run `
  --failed
```

不加 `--run` 只生成配置。

### 7.3 同步答案

```powershell
python scripts/sync_results.py --run runs/<task_id>
```

看字数差：

```powershell
python scripts/sync_results.py --run runs/<task_id> --diff
```

### 7.4 逐题重判

生成待判清单：

```powershell
python scripts/sync_results.py --run runs/<task_id> --rejudge
```

编辑：

```text
runs/<task_id>/pending_rejudge.json
```

写回：

```powershell
python scripts/sync_results.py `
  --run runs/<task_id> `
  --apply-rejudge runs/<task_id>/pending_rejudge.json
```

### 7.5 渲染报告

```powershell
python scripts/render_report.py --task runs/<task_id>/task.json
```

默认输出：

```text
runs/<task_id>/report.html
```

score 模式基于原报告做纯加法注入：

```powershell
python scripts/render_report.py `
  --task runs/<task_id>/task.json `
  --src 原报告.html `
  --out runs/<task_id>/report.html
```

### 7.6 取数拓展

```powershell
python scripts/expand_cases.py `
  --data runs/<task_id>/data.json `
  --templates config/templates.example.json `
  --out runs/<task_id> `
  --original runs/<task_id>/cases.json `
  --target-count 50 `
  --dedup-threshold 0.9 `
  --filter-field-confirmed `
  --require-review
```

审核后合并：

```powershell
python scripts/expand_cases.py `
  --data runs/<task_id>/data.json `
  --templates config/templates.example.json `
  --out runs/<task_id> `
  --original runs/<task_id>/cases.json `
  --filter-field-confirmed `
  --reviewed runs/<task_id>/review_queue.json
```

---

## 8. Profile 使用说明

每个 profile 必须同时有 `.json` 和 `.yaml` 两版。

- `.json` 是 sha256 的规范来源。
- `.yaml` 供人阅读/编辑；保存新版本时平台会写同构双版。
- 修改 profile 不要覆盖旧版，应通过 Profile 管理页或 `POST /api/profiles` 生成新版本。

当前内置：

```text
profiles/ontoqa-smoke-binary-v2.json / .yaml
profiles/customer-faq-v5.json / .yaml
```

---

## 9. 任务状态

```text
CREATED → VALIDATING → [EXPANDING] → COLLECTING → SCORING → REPORTING → DONE
              ↓              ↓             ↓
           PAUSED ←──────────┴─────────────┘
              ↓ resume
           FAILED / CANCELLED
```

常见状态：

| 状态 | 含义 |
|---|---|
| `WAIT_CONFIRM` | 等待人工确认过滤字段或审核用例 |
| `PAUSED` | 额度耗尽、会话失效、无有效答案；可 resume |
| `FAILED` | 取数核验失败、评分结构非法等 |
| `DONE` | 报告已生成 |

前端状态显示为中文标签，API/SQLite 仍保留英文状态值：

```text
CREATED 已创建 / VALIDATING 校验中 / EXPANDING 拓展中 / WAIT_CONFIRM 待确认
COLLECTING 采集中 / SCORING 判定中 / REPORTING 报告中 / DONE 已完成
PAUSED 已暂停 / FAILED 失败 / CANCELLED 已取消
```

任务列表每 15 秒自动刷新任务状态、已采集数和已判定数；操作反馈使用页面内提示，不再弹 `alert`。总览布局保持不变。

注意：

- `BUDGET_EXCEEDED` 不自动重试。
- 续跑一律只补没有答案的题。
- 判定不能跨轮沿用，每轮必须基于当前答案。

---

## 10. 目录结构

```text
.
├── DESIGN.md
├── README.md
├── HANDOFF.md
├── config/
│   ├── platform.example.json
│   ├── anchors.example.json
│   └── templates.example.json
├── profiles/
│   ├── ontoqa-smoke-binary-v2.json / .yaml
│   └── customer-faq-v5.json / .yaml
├── prototype/
│   ├── index.html                  # HTML 骨架
│   └── assets/
│       ├── qa.css                  # 平台样式
│       ├── qa.js                   # 入口、路由、全局函数桥接
│       ├── lib/
│       │   ├── state.js            # 共享状态
│       │   └── core.js             # api/token/通用格式化/状态文案
│       └── views/
│           ├── tasks.js            # 总览任务卡、任务中心、批量操作
│           ├── detail.js           # 详情抽屉、用例表、人工判读
│           ├── reports.js          # 报告中心
│           ├── profiles.js         # 判卷标准
│           └── wizard.js           # 新建任务向导
├── runs/
│   ├── platform.sqlite3
│   └── <task_id>/
│       ├── task.json
│       ├── cases.json
│       ├── progress.json
│       ├── results.json
│       ├── report.html
│       └── events.jsonl
└── scripts/
    ├── server.py
    ├── platform_engine.py
    ├── platform_store.py
    ├── platform_config.py
    ├── render_report.py
    ├── run_collect.py
    ├── sync_results.py
    ├── model_judge.py
    ├── expand_cases.py
    ├── build_truth.py
    ├── dedup_cases.py
    └── review_gate.py
```

---

## 11. 锚题集与基线报告

平台已内置基于 `ontoqa_11-30冒烟测试30条_判定报告.html` 和对应判定回填 xlsx 的锚题资产：

```text
config/anchors.json        当前锚题集：20 条 K3 实时取数高代表性锚题
config/anchors.full.json   当前锚题集：20 条，与默认锚题集一致
assets/reference/ontoqa_smoke30_report.html   原始 30 条判定报告
runs/ontoqa_smoke30/       30 条基线任务，含 cases/results/task/report
```

默认锚题覆盖：

- 六类业务域：BOM反查、销售退货、生产三接口、BOM本体、订单履约、采购付款
- 长清单与版本口径
- 金额字段口径
- GUID 枚举不编造
- 查无负例
- 基本 BOM 冲突
- 稳定性缺陷

负例来自报告中明确记录的已知错误答案，例如：

```text
SKD00000015：无法取到日期与状态 → 应判不通过
99.99.9999：该物料未被使用 → 应判不通过
CGRK99999：返回最接近的 CGRK09999 → 应判不通过
```

模型判读前默认运行 smoke 锚题校准：`config/anchors.json` 中 7 条覆盖不同业务域的锚题，通过后按模型/profile/锚题指纹缓存，后续任务命中缓存直接跳过。full 模式可用 `QA_ANCHOR_MODE=full` 或 `model.anchor_mode=full` 启用，运行全部 20 条；`QA_ANCHOR_MODE=off` 可关闭。

锚题按 `anchor_batch_size` 分批调用模型，默认每批 5 题；可通过 `QA_ANCHOR_BATCH_SIZE` 调整。

当前唯一二元校准口径使用 `profiles/ontoqa-smoke-binary-v2.json`，v1 已删除。

## 12. 当前限制

代码层面已具备小范围内网使用所需的基础能力：任务接入与闸门、重启恢复、用户与会话、任务归属、最小审计、子进程取消、账号锁租约、重跑代次、报告发布快照、模型重试与分批、Docker Compose 部署均已实现。

剩余主要是环境/数据依赖：

- Cookie 保存在本机凭证文件，服务重启后可恢复；更换部署目录或清理 `data/runs` 后需要重新粘贴 cURL。
- 默认锚题集已内置，但多轮对话/其他题型需要按 profile 另行扩充。
- 模型适配器已联调；线上 Cookie、K3 取数和真实业务批次仍需在实际环境验收。
- 原始 score 报告缺失，无法做逐字无损验收。
- `BUDGET_EXCEEDED` / HTTP 500 / watchdog 需要真实异常场景验证。
- 当前部署形态为单实例 SQLite + 本地持久化目录；多副本、PostgreSQL、对象存储和 KMS 属于后续演进。
- 安全加固边界见 [`HANDOFF.md`](./HANDOFF.md)，当前版本适用于公司可信内网测试环境。

更详细的技术交接见 [`HANDOFF.md`](./HANDOFF.md)。
