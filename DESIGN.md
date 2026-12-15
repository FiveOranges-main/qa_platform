# QA Platform 设计文档

版本：v2.0
状态：当前系统设计基线
配套文档：`README.md`（使用说明）、`HANDOFF.md`（实现记录与交接状态）

---

## 1. 定位与目标

QA Platform 是一个 profile 驱动的问答测试平台，用于把以下两类流程统一到同一条流水线中：

```text
问答测试：用例 → 采集回答 → 自动/人工判读 → 报告
取数拓展：数据 → 核验 → 用例生成 → 人工审核 → 汇入问答测试
```

平台面向公司内部可信测试环境，支持：

```text
单一入口管理测试任务
同一套用例在不同轮次下复现判定
自动判读与人工判读共存
报告发布为不可变快照
小范围 Docker Compose 部署
```

平台不面向公网开放，安全加固边界见 `HANDOFF.md`。

---

## 2. 设计原则

### 2.1 Profile 是唯一判定口径

判定模式、维度、阈值、报告展示字段均来自 profile。

```text
用例集变化 = 换测试数据
判定口径变化 = 换 profile 版本
```

代码不内置具体业务题号、助手名、报告标题或判定文案。

### 2.2 版本冻结

任务创建时记录：

```text
profile 名称
profile 版本
profile sha256
```

后续 profile 更新不得覆盖旧任务口径。老任务按创建时冻结的版本复现。

### 2.3 每轮独立判定

被测助手输出存在波动。每轮任务必须基于当轮采集到的回答重新判定，不得沿用历史判定结果。

### 2.4 任务隔离

每个任务拥有独立目录与状态：

```text
runs/<task_id>/
```

任务按 owner 归属管理：

```text
admin   可访问全部任务
tester  只能访问自己的任务
viewer  只读可见范围
```

任务凭证 ID 按用户命名空间隔离。

### 2.5 产物分层

结构化状态进入数据库，任务产物留在文件系统：

```text
PostgreSQL / SQLite：任务状态、用户、事件、审计、报告发布记录
文件系统：report.html、results.json、progress.json、cases.json
```

本地直接启动默认 SQLite；Docker Compose 部署默认 PostgreSQL。对象存储和 KMS 属于后续可选演进。

### 2.6 配置外置

部署参数通过环境变量覆盖配置文件：

```text
服务地址/端口
模型 API
数据库路径
执行参数
判读批次
账号锁等待
```

上线时不修改业务代码。

---

## 3. 总体架构

```text
浏览器
  │
  ▼
公司网关 / HTTPS（可选但推荐）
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
  ├─ 状态机
  ├─ 后台 worker
  ├─ 拓展 / 采集 / 判读 / 报告编排
  └─ 重跑代次控制
  │
  ├──────────────────────┬──────────────────────┐
  ▼                      ▼                      ▼
platform_store.py      runs/<task_id>/         adapters
PostgreSQL/SQLite      任务产物与报告快照       采集/取数/报告规则
  │
  ▼
模型 API（openai / azure / generic）
```

当前推荐部署形态：

```text
web / api / postgres / gateway 四个 Docker Compose 服务
gateway 是唯一对外入口，nginx.conf 串联 web 与 api
web 提供静态前端，api 在同一进程内运行 Web API 与后台 worker
PostgreSQL、runs/、profiles/、config/ 通过 volume 持久化
```

当前版本不按多副本设计。

---

## 4. 数据契约

所有任务产物位于：

```text
runs/<task_id>/
```

每个阶段只读取上一阶段产物，不反向调用前序接口。

### 4.1 `task.json`

任务元数据与冻结口径。

```json
{
  "task_id": "<任务唯一 ID>",
  "profile": "<profile 名>",
  "verdict_mode": "binary | score",
  "case_count": 0,
  "title": "<报告标题>",
  "lead": "<报告导语>",
  "truth_note": "<页脚说明>",
  "target": "<被测 assistantRef>",
  "profile_sha256": "<创建时冻结的 profile sha256>",
  "mode": "run_only | expand_and_run",
  "report": {},
  "model": {}
}
```

SQLite `tasks` 表另有：

```text
owner / stage / generation / state / retry_after / archived_at / deleted_at
```

### 4.2 `cases.json`

用例集数组。

```json
[
  {
    "qid": "<唯一题号>",
    "category": "<分类>",
    "orig": "<原题号，可选>",
    "prompt": "<测试问题>",
    "expected": "<预期要点，可含 HTML 片段>",
    "source": "original | expanded"
  }
]
```

Excel 导入可补充：

```text
expected / key_checks / negative_criteria / gold_verdict / reason
assistant_ref / source_field / trace / reason
```

一份任务只支持一个角色助手。

### 4.3 `progress.json`

采集进度，按 qid 索引。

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

完成判据：`answer` 非空。续跑只补未完成题。

### 4.4 `results.json`

判读结果，按 qid 索引。

binary 模式：

```json
{
  "<qid>": {
    "verdict": "通过 | 不通过 | 未采集",
    "reason": "<判定依据>",
    "answer_html": "<回答 HTML>",
    "summary": "<摘要>",
    "manual_reviewed": false,
    "rejudged": "<时间或说明>",
    "judge_source": "model | manual"
  }
}
```

score 模式：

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

`total` 根据 profile 动态计算。`extra` 是扣分项，允许负数。

### 4.5 Profile

每个 profile 同时提供：

```text
profiles/<name>.json
profiles/<name>.yaml
```

`.json` 是 sha256 规范来源。无 PyYAML 时读取 `.json`。

核心字段：

```text
name / scene / version / verdict_mode / principle
verdicts[] / dimensions[] / thresholds / report
```

修改判定口径必须生成新版本，不覆盖旧版本。

### 4.6 报告发布快照

发布记录存 SQLite `report_publications` 表。发布时生成不可变文件：

```text
runs/<task_id>/publications/<publication_id>/report.html
```

撤销发布后旧链接失效。报告中心只读取未撤销的发布快照。

---

## 5. 状态机

```text
CREATED
  ↓
VALIDATING
  ↓
[EXPANDING]
  ↓
COLLECTING
  ↓
SCORING
  ↓
REPORTING
  ↓
DONE
```

旁路状态：

```text
WAIT_CONFIRM   拓展过滤字段或用例待人工确认
WAIT_REVIEW    自动判读关闭，等待人工判读
PAUSED         额度、会话、账号锁等可恢复暂停
FAILED         不可自动恢复的失败
CANCELLED      用户取消
```

关键约束：

```text
1. filter_field_confirmed=false 必须停在 WAIT_CONFIRM
2. BUDGET_EXCEEDED 不自动重试，恢复后 resume
3. 续跑只补未完成题
4. 重跑递增 generation，旧 worker 自动退出
5. 人工判读全部完成后才生成报告
```

---

## 6. 流水线设计

### 6.1 拓展阶段

适用 `expand_and_run` 模式：

```text
取数 → 取数核验 → 生成候选用例 → diff → 人工审核 → 合并 cases.json
```

字段值必须来自 `data.json`，并保留 trace。模型只做问法润色，不编造业务字段。

### 6.2 采集阶段

采集器通过内置 adapter 调用被测站点：

```text
POST /sessions
POST /sessions/{id}/messages
SSE 读取流式回答
```

失败题独立记录和补跑。账号锁按 Cookie 环境与 assistantRef 维度控制。

### 6.3 判读阶段

支持：

```text
模型判读
人工判读
```

模型判读使用：

```text
固定 system prompt
固定 JSON schema
temperature=0
响应结构校验
失败重试与分批判读
```

人工判读用于 `auto_judge=false` 或模型结果需要人工修正的场景。

### 6.4 报告阶段

报告包含：

```text
统计卡
总体结论
判定说明
分类导航
逐题卡片
拓展 diff
重跑变化
失败题稳定性
事件存证
```

binary 与 score 由 profile 决定展示口径。

---

## 7. API 设计

接口统一前缀：

```text
/api
```

主要分组：

```text
认证与用户
  /api/session /api/login /api/logout /api/users /api/audit

任务
  /api/tasks /api/tasks/<id> /api/tasks/batch
  /api/tasks/<id>/confirm /resume /rerun /cancel
  /api/tasks/<id>/manual-review /stability /view-data /events /review-queue

报告
  /api/reports
  /api/reports/publish
  /api/reports/revoke
  /reports/<publication_id>/report

判卷标准
  /api/profiles /api/profiles/create /api/profiles/delete

凭证与用例
  /api/credentials/import /api/credentials /api/credentials/clear
  /api/cases/import

启动与诊断
  /api/bootstrap /api/health
```

报告原文件：

```text
/tasks/<task_id>/report
```

仅任务 owner 或 admin 可读。已发布报告快照通过 publication 链接访问。

---

## 8. 权限与隔离

角色：

```text
admin   全部权限、用户管理、审计查看
tester  创建、运行、续跑、重跑、人工判读等日常操作
viewer  只读
```

隔离范围：

```text
任务列表
任务详情
任务子资源
任务报告
批量操作
凭证 ID
```

所有关键操作写入 `runs/audit.jsonl`。

---

## 9. 配置与部署

### 9.1 关键环境变量

```text
QA_SERVER_HOST / QA_SERVER_PORT
QA_MODEL_PROVIDER / QA_MODEL_API_URL / QA_MODEL_API_KEY
QA_MODEL_NAME / QA_MODEL_VERSION
QA_ADMIN_USER / QA_ADMIN_PASSWORD
QA_RUNS_DIR / QA_PROFILES_DIR / QA_DB_PATH
QA_JUDGE_BATCH_SIZE
QA_MODEL_RETRY_LIMIT / QA_MODEL_RETRY_BACKOFF
QA_LOCK_TTL_SECONDS / QA_LOCK_WAIT_SECONDS
QA_ALLOWED_ORIGINS
```

### 9.2 Docker Compose

当前提供：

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

Compose 服务：

```text
web         静态前端镜像，仅内网 80
api         Web + API + worker，仅内网 8765
postgres    PostgreSQL，仅内网 5432
gateway     nginx 网关，唯一对外入口，通过 nginx.conf 串联 web/api
migrate     一次性迁移任务，按需 profile 启动
```

持久化目录：

```text
./data/runs       → /app/runs
./data/profiles   → /app/profiles
./data/config     → /app/config
./data/postgres   → PostgreSQL 数据目录
```

启动初始化脚本会在挂载目录为空时复制默认配置和 profile，不覆盖已有文件。

### 9.3 当前部署边界

```text
单 Web 实例
单后台 worker
PostgreSQL 状态库
本地报告目录
```

对象存储和 KMS 属于后续演进，不在当前设计基线内。

---

## 10. 后续演进方向

```text
对象存储
  替代本地报告目录，支持多实例与生命周期归档

KMS
  集中管理模型 API Key、Cookie 与密钥轮换

网关身份接入
  从本地用户体系升级为公司统一身份

安全加固
  静态资源白名单、XSS、SSRF、报告链接与限流
```

具体风险与暂缓项记录在 `HANDOFF.md`。

---

## 11. 验收标准

平台设计是否达成，按以下标准判断：

```text
1. 同一 profile 版本可复现历史任务判定口径
2. 不同 owner 的任务互不可见、不可操作
3. WAIT_CONFIRM / WAIT_REVIEW 必须人工处理后才可继续
4. 每轮任务基于当轮回答重新判定
5. 重跑后 generation 递增，旧 worker 不覆盖新结果
6. 报告可发布为快照，撤销后链接失效
7. 部署配置全部可通过环境变量覆盖
8. Docker 重建容器后持久化数据不丢失
9. 模型调用失败可重试，配置分批次可减缓冲突
10. 关键操作有审计记录
```
