# QA Platform 技术交接文件

交接日期：2026-12-14
适用仓库：项目根目录
当前设计基线：`DESIGN.md`
使用说明：`README.md`

---

## 1. 当前状态

QA Platform 已从本地脚本和静态原型演进为可在公司可信内网小范围使用的测试平台。

当前已具备：

```text
REST 服务
PostgreSQL / SQLite 状态机
后台 worker
profile 驱动判定
binary / score 报告
模型判读与人工判读
取数拓展与人工闸门
用户、角色、任务归属与最小审计
重跑快照、失败题稳定性、报告发布快照
分页、localStorage 偏好、Docker Compose 部署
```

当前版本定位：

```text
公司内部可信测试环境
web + api + postgres + gateway 组合部署
PostgreSQL 状态库 + 本地报告目录
不面向公网
不假设存在恶意攻击者
```

需要真实环境进一步验收的内容见第 10 节。安全加固边界见第 11 节。

---

## 2. 架构总览

```text
浏览器
  │
  ▼
公司网关 / HTTPS（可选，推荐）
  │
  ▼
scripts/server.py
  ├─ REST API
  ├─ 静态页面
  ├─ 任务报告
  └─ 已发布报告快照
  │
  ▼
scripts/platform_engine.py
  ├─ 状态机与后台 worker
  ├─ 拓展 / 采集 / 判读 / 报告编排
  └─ 重跑代次与账号锁控制
  │
  ├──────────────┬──────────────┐
  ▼              ▼              ▼
platform_store  runs/<task_id>/  adapters
PostgreSQL/SQLite JSON / HTML    采集 / 取数 / 报告规则
  │
  ▼
模型 API（openai / azure / generic）
```

核心数据流：

```text
cases.json → progress.json → results.json → report.html
```

拓展流程：

```text
data.json → truth/cases → expansion_diff → cases.json
```

每个阶段只读取上一阶段产物。

---

## 3. 目录职责

### 3.1 服务与编排

| 文件 | 职责 |
|---|---|
| `scripts/server.py` | HTTP 路由、静态页面、用户会话、任务 API、报告 API、审计 |
| `scripts/platform_engine.py` | 状态机、后台 worker、任务编排、报告发布、模型调用 |
| `scripts/platform_store.py` | SQLite/PostgreSQL 适配、任务、事件、账号锁、审计、报告发布记录 |
| `scripts/platform_config.py` | 配置与环境变量覆盖、路径展开、适配器路径解析 |
| `scripts/credential_store.py` | 本机凭证文件读写、按用户命名空间隔离 |
| `scripts/user_store.py` | 本地用户、角色与密码哈希 |
| `scripts/audit_store.py` | 操作审计 JSONL |

### 3.2 判定、报告与用例

| 文件 | 职责 |
|---|---|
| `scripts/render_report.py` | binary / score 报告渲染与结构校验 |
| `scripts/profile_utils.py` | profile 双版加载、sha256、冻结校验 |
| `scripts/model_judge.py` | 模型请求、prompt/schema、重试、分批、锚题校准 |
| `scripts/sync_results.py` | 答案回写、逐题重判清单 |
| `scripts/xlsx_cases.py` | Excel 用例解析 |
| `scripts/expand_cases.py` | 拓展用例生成、diff、合并 |
| `scripts/build_truth.py` | 从 `data.json` 构造 expected 与 trace |
| `scripts/dedup_cases.py` | 近重复用例去重 |
| `scripts/review_gate.py` | 审核队列与放行控制 |
| `scripts/curl_credentials.py` | cURL 解析、Cookie/CSRF 提取、脱敏 cURL |

### 3.3 内置适配器

```text
scripts/adapters/collector/collect.py
scripts/adapters/source/
scripts/adapters/report/rules.py
```

平台默认使用内置适配器，不再依赖本机 WorkBuddy skill。旧 skill 仅在显式开启 `runtime.allow_local_skills` 时兼容。

### 3.4 前端

```text
prototype/index.html
prototype/assets/qa.css
prototype/assets/qa.js
prototype/assets/lib/state.js
prototype/assets/lib/core.js
prototype/assets/lib/pager.js
prototype/assets/views/tasks.js
prototype/assets/views/detail.js
prototype/assets/views/reports.js
prototype/assets/views/profiles.js
prototype/assets/views/wizard.js
prototype/assets/views/system.js
```

前端为原生 ES Module，不引入 npm 构建链。

### 3.5 配置与数据

```text
config/platform.example.json
config/anchors.json
config/anchors.full.json
config/templates.example.json
config/adapters/*.example.json
profiles/*.json / *.yaml
runs/
data/
```

真实 `config/users.json`、`config/adapters/*.json`、`.env`、`runs/` 与 `data/` 不进 Git。

### 3.6 部署文件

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

云效部署使用：

```bash
WEB_IMAGE="harbor.wnpoint.com/qa-platform/qa-platform-web:dev-${CI_COMMIT_ID}"
API_IMAGE="harbor.wnpoint.com/qa-platform/qa-platform-api:dev-${CI_COMMIT_ID}"

bash ${DEPLOY_DIR:-/data/qa_platform}/scripts/deploy.sh "$WEB_IMAGE" "$API_IMAGE"
```

`deploy.sh` 负责项目级 Harbor 登录、web/api 镜像拉取、`# managed by deploy.sh` 镜像行更新、Compose 全量重建、gateway 健康检查和失败回滚。
脚本只从 `.env` 读取端口变量，不整份加载 `.env`，确保云效 Secret 优先。

---

## 4. 数据契约

### 4.1 任务

`task.json` 保存任务元数据与冻结口径：

```json
{
  "task_id": "<任务 ID>",
  "profile": "<profile 名>",
  "verdict_mode": "binary | score",
  "case_count": 0,
  "title": "<报告标题>",
  "lead": "<导语>",
  "truth_note": "<页脚说明>",
  "target": "<被测 assistantRef>",
  "profile_sha256": "<冻结 sha256>",
  "mode": "run_only | expand_and_run",
  "report": {},
  "model": {}
}
```

SQLite `tasks` 表另存：

```text
state / owner / stage / generation / retry_after
archived_at / deleted_at / report_path / updated_at
```

### 4.2 用例

```json
[
  {
    "qid": "<唯一题号>",
    "category": "<分类>",
    "orig": "<原题号，可选>",
    "prompt": "<测试问题>",
    "expected": "<预期要点>",
    "source": "original | expanded"
  }
]
```

Excel 导入可附加：

```text
key_checks / negative_criteria / gold_verdict / reason
assistant_ref / source_field / trace
```

一份任务只支持一个角色助手。

### 4.3 采集进度

```json
{
  "<qid>": {
    "q": "<题面>",
    "answer": "<正文或 null>",
    "err": null,
    "err_code": null,
    "elapsed": 0.0,
    "session_id": "<会话 ID>"
  }
}
```

完成判据为 `answer` 非空。续跑只补未完成题。

### 4.4 判定结果

binary：

```json
{
  "<qid>": {
    "verdict": "通过 | 不通过 | 未采集",
    "reason": "<判定依据>",
    "answer_html": "<回答 HTML>",
    "manual_reviewed": false,
    "rejudged": "<时间或说明>",
    "judge_source": "model | manual"
  }
}
```

score：

```json
{
  "<qid>": {
    "ask": "<题面实际范围>",
    "<dimension_key>": 0,
    "why": "<总理由>",
    "issues": [],
    "miss": [],
    "total": 0
  }
}
```

`total` 按 profile 动态计算。`extra` 为扣分项，允许负数。

### 4.5 报告发布

`report_publications` 表记录：

```text
publication_id / task_id / owner / publisher / title / profile
pass_rate / case_count / report_path / include_answers
published_at / revoked_at
```

快照路径：

```text
runs/<task_id>/publications/<publication_id>/report.html
```

撤销发布后旧链接失效。

---

## 5. 状态机

```text
CREATED → VALIDATING → [EXPANDING] → COLLECTING → SCORING → REPORTING → DONE
```

旁路状态：

```text
WAIT_CONFIRM   过滤字段或拓展用例待确认
WAIT_REVIEW    自动判读关闭，等待人工判读
PAUSED         可恢复暂停
FAILED         不可自动恢复失败
CANCELLED      已取消
```

关键约束：

```text
1. filter_field_confirmed=false 必须停在 WAIT_CONFIRM
2. BUDGET_EXCEEDED 不自动重试
3. 续跑只补未完成题
4. 重跑递增 generation，旧 worker 自动退出
5. 人工判读全部完成后才生成报告
6. 每轮判定必须基于本轮回答
```

---

## 6. 关键实现说明

### 6.1 Profile 与版本冻结

以同名 `.json` 文件字节计算 sha256。任务创建时冻结版本，渲染时校验一致性。修改口径必须生成新版本，不覆盖旧版本。

唯一二元模型为 `ontoqa-smoke-binary-v2`，v1 已删除。

### 6.2 单一角色助手

一份 Excel 或一个任务只对应一个角色助手。出现多个助手时导入或创建阶段直接拒绝。

### 6.3 凭证

业务 Cookie 通过粘贴 cURL 导入：

```text
target.curl_text → QA_COOKIE / QA_CSRF / assistantRef
source.curl_text → K3_COOKIE / K3_CSRF
```

Cookie/CSRF 保存到：

```text
runs/.credentials.json
```

内部为 base64 编码，不是强加密。服务重启后自动恢复。脱敏 cURL 落盘为：

```text
runs/<task_id>/curl.txt
```

Cookie 不写 SQLite、日志和报告。

凭证 ID 按 owner 命名空间隔离。

### 6.4 账号锁

账号锁由 SQLite `account_locks` 表维护：

```text
expires_at / heartbeat_at
```

采集期间定期刷新心跳。服务启动清理过期锁。锁冲突时有限等待，默认 60 秒，可通过 `QA_LOCK_WAIT_SECONDS` 调整。

### 6.5 子进程与取消

`processes` 表记录运行中的子进程 PID。取消任务时终止 PID，状态置为 `CANCELLED`。`_script()` 轮询取消状态与任务代次。

### 6.6 Worker 稳定性

任务表增加：

```text
stage / generation
```

关键 JSON 写入使用临时文件 + `os.replace`。重跑递增 generation，旧 worker 发现代次变化后退出，不覆盖新结果。

### 6.7 用户与权限

本地用户存于 `config/users.json`，密码使用 PBKDF2 + 随机 salt。

角色：

```text
admin   全部权限、用户管理、审计查看
tester  创建、运行、续跑、重跑、人工判读
viewer  只读
```

任务按 owner 隔离。admin 可访问全部。

### 6.8 会话与 API Token

日常使用本地用户会话。兼容旧脚本时可设置 `QA_API_TOKEN`，持有 token 的请求按 admin 处理。前端不再提供 API Token 输入框。

### 6.9 审计

审计文件：

```text
runs/audit.jsonl
```

记录：

```text
401 / 403
POST 操作
任务详情读取
任务报告读取
报告下载
用户与凭证列表
```

记录字段顺序：

```text
method / path / actor / role / status / detail / result
```

密码、token、cURL、base64 内容自动脱敏。

### 6.10 模型判读

支持 provider：

```text
openai / azure / generic
```

特性：

```text
固定 system prompt
固定 JSON schema
temperature=0
失败重试与指数退避
QA_JUDGE_BATCH_SIZE / QA_ANCHOR_MODE / QA_ANCHOR_SMOKE_QIDS / QA_ANCHOR_CACHE_FILE 分批判读
响应结构校验
模型版本写入 task
锚题校准
```

### 6.11 人工判读

`auto_judge=false` 时采集完成后进入 `WAIT_REVIEW`。

支持：

```text
binary：判定 + 理由
score：维度分数 + 说明 + 扣分点 + 漏答点
部分保存
全部完成后生成报告
```

人工判读区块默认折叠，点击“展开判读”后才显示表单。

结果标记：

```text
manual_reviewed / rejudged / judge_source=manual
```

### 6.12 报告

报告包括：

```text
统计卡
总体结论
判定说明
分类导航
逐题卡片
表内标准核对
拓展 diff
重跑前后变化
失败题稳定性
事件存证
```

发布报告时生成不可变快照。报告中心只展示已发布快照。

### 6.13 分页与偏好

```text
最近任务：6 条/页
任务中心：默认 20 条，可切 10/20/50
报告中心：默认 10 条，可切 5/10/20
```

每页数量通过 `localStorage` 持久化；页码不持久化，刷新后回到第 1 页。

### 6.14 Docker 部署

Compose 服务：

```text
web         静态前端镜像，仅内网 80
api         Web + API + worker，仅内网 8765
postgres    PostgreSQL，仅内网 5432
gateway     nginx 网关，唯一对外入口，通过 nginx.conf 串联 web/api
migrate     一次性迁移任务，按需 profile 启动
```

容器启动时 `docker-entrypoint.sh` 会：

```text
创建 runs / config / profiles 目录
从镜像默认目录补齐缺失配置和 profile
不覆盖已有文件
```

持久化目录：

```text
./data/runs       → /app/runs
./data/profiles   → /app/profiles
./data/config     → /app/config
./data/postgres   → PostgreSQL 数据目录
```

当前部署形态：

```text
gateway 单入口
web 静态镜像
api 单实例 + 单后台 worker
PostgreSQL 状态库
本地报告目录
```

数据库迁移：

```bash
docker compose --profile migrate run --rm migrate
```

---

## 7. 配置与环境变量

### 服务与数据库

```text
QA_DATABASE_BACKEND   sqlite 或 postgres
QA_DATABASE_URL       PostgreSQL 连接串
FRONT_BIND_HOST       gateway 对外绑定地址
GATEWAY_PORT          gateway 对外端口
POSTGRES_DB
POSTGRES_USER
POSTGRES_PASSWORD
QA_SERVER_HOST       默认 127.0.0.1；容器内应为 0.0.0.0
QA_SERVER_PORT       默认 8765
QA_BIND_HOST         Compose 对外绑定地址，默认 127.0.0.1
QA_HOST_PORT         Compose 对外端口，默认 8765
QA_ALLOWED_ORIGINS   CORS 白名单，逗号分隔
QA_API_TOKEN         兼容旧脚本的管理员 token
```

### 用户

```text
QA_ADMIN_USER
QA_ADMIN_PASSWORD
```

仅首次创建用户时生效。

### 模型

```text
QA_MODEL_PROVIDER
QA_MODEL_API_URL
QA_MODEL_API_KEY
QA_MODEL_NAME
QA_MODEL_VERSION
QA_MODEL_TIMEOUT
QA_MODEL_RETRY_LIMIT
QA_MODEL_RETRY_BACKOFF
QA_JUDGE_BATCH_SIZE / QA_ANCHOR_MODE / QA_ANCHOR_SMOKE_QIDS / QA_ANCHOR_CACHE_FILE
QA_ANCHOR_BATCH_SIZE
QA_ANCHORS_FILE
```

### 执行参数

```text
QA_GAP_SECONDS
QA_FAIL_LIMIT
QA_PROBE_INTERVAL
QA_WATCHDOG_MAX_RETRIES
QA_LOCK_TTL_SECONDS
QA_LOCK_WAIT_SECONDS
```

### 路径

```text
QA_PROJECT_ROOT
QA_RUNS_DIR
QA_PROFILES_DIR
QA_DB_PATH
QA_PLATFORM_CONFIG
QA_CONFIG_ADAPTERS_DIR
```

---

## 8. API 概览

### 认证与用户

```text
GET  /api/session
POST /api/login
POST /api/logout
GET  /api/users
POST /api/users/create
POST /api/users/<username>/role
POST /api/users/<username>/password
POST /api/users/<username>/delete
GET  /api/audit
```

### 任务

```text
GET  /api/tasks
GET  /api/bootstrap
POST /api/tasks
POST /api/tasks/batch
GET  /api/tasks/<id>
GET  /api/tasks/<id>/cases
GET  /api/tasks/<id>/progress
GET  /api/tasks/<id>/results
GET  /api/tasks/<id>/events
GET  /api/tasks/<id>/view-data
GET  /api/tasks/<id>/review-queue
GET  /api/tasks/<id>/manual-review
POST /api/tasks/<id>/manual-review
POST /api/tasks/<id>/confirm
POST /api/tasks/<id>/resume
POST /api/tasks/<id>/rerun
POST /api/tasks/<id>/cancel
POST /api/tasks/<id>/curl
POST /api/tasks/<id>/settings
```

### 报告

```text
GET  /tasks/<id>/report
GET  /api/reports
POST /api/reports/publish
POST /api/reports/revoke
GET  /reports/<publication_id>/report
```

### 配置与导入

```text
GET  /api/health
GET  /api/profiles
POST /api/profiles
POST /api/profiles/create
POST /api/profiles/delete
POST /api/cases/import
POST /api/curl/parse
POST /api/credentials/import
GET  /api/credentials
POST /api/credentials/clear
```

---

## 9. 验证记录

当前自动化验证：

```text
pytest：67 passed
py_compile：通过
前端 JS ESM 检查：通过
git diff --check：通过
Docker 部署文件静态检查：通过
```

浏览器验证过：

```text
搜索 / 筛选
分页切换
每页数量持久化
人工判读折叠与展开
hash 路由
任务状态与报告展示
```

模型适配器曾完成真实联调：

```text
deepseek-v4.1-flash
15 条锚题分 3 批校准通过
```

原始样例验证：

```text
binary 报告与原报告仅差重判标记
30 条基线任务 cases/results/task 均为 30 条
```

---

## 10. 待真实验收

仍需真实环境验证：

```text
线上 Cookie 与真实问答站点采集
K3 取数、filter 和完整拓展流程
真实模型 API 配额与限流表现
线上批次的模型判读质量
原始 score 报告逐字无损对照
BUDGET_EXCEEDED / HTTP 500 / watchdog 真实异常场景
多轮重跑与人工判读混合流程
```

---

## 11. 安全边界与暂缓项

当前平台仅面向公司可信内网小范围测试使用，不假设存在恶意攻击者。

以下安全加固暂缓，扩大范围或接入公网前必须处理：

```text
1. 静态文件白名单
   当前静态文件服务仍可能读取项目目录内非预期文件。

2. XSS 与报告内容净化
   用例文本、模型输出、报告 HTML 需要按上下文转义和净化。

3. 报告链接 token
   任务报告仍支持 query token；已发布快照通过链接访问，撤销后失效。

4. SSRF 与路径输入约束
   cURL URL、模板路径、审核文件路径需要增加白名单和目录约束。

5. QA_API_TOKEN 管理员兼容
   持有 token 的请求按 admin 处理，仅建议脚本环境短期兼容使用。

6. 凭证加密
   runs/.credentials.json 当前为 base64，不是强加密。

7. 登录限流、请求体大小限制、安全响应头
   当前未做完整防护。

8. 公司统一身份
   当前使用本地用户体系，尚未接入 SSO / OIDC。
```

已实现但不等同于安全加固：

```text
用户角色
任务 owner 隔离
最小审计
凭证按用户命名空间
```

---

## 12. 后续演进

按优先级：

```text
1. 真实环境端到端验收
2. 数据备份与恢复演练
3. HTTPS 网关与账号接入
4. 安全加固项
5. 对象存储
6. KMS
7. 多 worker / 多实例
```

对象存储与 KMS 不是当前小范围上线阻断项。PostgreSQL 已进入当前 Compose 部署基线。

---

## 13. 历史变更摘要

以下仅保留里程碑，详细实现说明见 Git 历史。

```text
初始阶段：
  本地脚本、binary 报告、原型页面、smoke10 样例。

平台化阶段：
  score 报告、配置化、profile sha256、断点续跑、模型接口、取数拓展。

服务化阶段：
  REST 服务、SQLite 状态机、后台队列、前端联动、审计与鉴权。

交互完善阶段：
  工作台重构、任务抽屉、新建向导、批量操作、重跑、判卷标准删除。

业务增强阶段：
  表内标准优先、5xx 即时重试、人工判读、失败题稳定性、单一角色助手。

模块化阶段：
  前端 ES Module 拆分、bootstrap 接口、内置适配器、去本地 skill 化。

上线准备阶段：
  分页、localStorage 偏好、人工判读折叠、owner 隔离、Worker 稳定性、
  配置外置、报告发布快照、模型重试与分批、最小审计、Docker Compose。
```

---

## 14. 交接结论

当前代码已具备公司内部小范围试用的基础能力。推荐下一步：

```text
1. 配置模型 API
2. 使用 Docker Compose 部署
3. 完成真实环境端到端验收
4. 按第 11 节记录安全边界
5. 规模扩大后再评估对象存储 / KMS / 多 worker
```
