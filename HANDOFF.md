# QA Platform 技术交接文件

交接日期：2026-12-02  
适用仓库：`d:\杂件\智渊\WorkBuddy\qa_platform`  
设计依据：`DESIGN.md`  
使用说明：`README.md`

---

## 1. 一句话现状

平台已从“本地脚本 + 静态原型”推进为可运行的 profile 驱动测试平台：REST 服务、SQLite 状态机、后台队列、binary/score 报告、模型判读、取数拓展、人工闸门和前端联动均已落地。

但当前仍适合**本机/内网试用**，还不能当作生产平台直接上线：缺少鉴权、前端闸门操作、服务重启恢复、子进程取消和真实环境端到端验证。

---

## 2. 实现范围

### 已完成

| 模块 | 状态 | 说明 |
|---|---|---|
| 通用配置 | 完成 | 去掉本机绝对路径；skill 路径、模型、服务端口均可配置 |
| profile 双版加载 | 完成 | `.json` 为 sha256 规范来源；无 pyyaml 也能跑 |
| profile 冻结 | 完成 | 创建任务写 `profile_sha256`，渲染时校验 |
| binary 报告 | 完成 | 保持原有无损输出，仅新增重判标记 |
| score 报告 | 完成 | 标准表、五维明细、扣分分布、干净参照；三段纯加法注入 |
| 分数校验 | 完成 | 校验维度范围、extra 范围、总分、低于通过线的 issues |
| 采集入口 | 完成 | task 独立 progress；调用前预筛未完成题 |
| 重判工具 | 完成 | 生成待判清单、支持回填 verdict/reason 或 score 字段 |
| 模型判读 | 完成接口层 | OpenAI-compatible；固定 prompt/schema；temperature=0；版本记录 |
| 取数拓展 | 完成接口层 | fetch → verify → build truth → dedup → review → merge |
| REST 服务 | 完成 | 标准库 `http.server` + `ThreadingHTTPServer` |
| 持久化 | 完成 | SQLite：tasks/events/locks/baselines/model_runs |
| 前端联动 | 部分完成 | 总览/任务列表/用例表/报告列表/Profile 列表/创建表单已接 API |
| SSE 事件存证 | 完成 | SQLite + `events.jsonl` |
| 跨轮次基线 | 完成 | `baseline_compare.json` + SQLite baselines |

### 未完成 / 未验证

见第 8 节。

---

## 3. 架构总览

```text
                    ┌──────────────────────┐
                    │ prototype/index.html│
                    └──────────┬───────────┘
                               │ fetch
                               ▼
                    ┌──────────────────────┐
                    │ scripts/server.py    │
                    │ REST / static / report│
                    └──────────┬───────────┘
                               ▼
                    ┌──────────────────────┐
                    │ platform_engine.py   │
                    │ 状态机 / 队列 / 编排  │
                    └───────┬──────┬───────┘
                            │      │
              ┌─────────────┘      └──────────────┐
              ▼                                   ▼
   ┌────────────────────┐                ┌────────────────────┐
   │ platform_store.py  │                │ runs/<task_id>/    │
   │ SQLite 持久化       │                │ JSON / HTML 产物    │
   └────────────────────┘                └────────────────────┘
              │
              ▼
   ┌──────────────────────────────────────────────┐
   │ 外部 skill：onto-qa-app-question-test / web-data-fetch │
   └──────────────────────────────────────────────┘
```

核心原则：**每个阶段只读上一阶段产物**。

```text
cases.json → progress.json → results.json → report.html
```

拓展流程作为可选前置：

```text
data.json → truth/cases → expansion_diff → cases.json → progress.json
```

---

## 4. 文件职责

### 4.1 服务与状态机

| 文件 | 职责 |
|---|---|
| `scripts/server.py` | HTTP 路由、静态文件、报告文件、JSON API |
| `scripts/platform_engine.py` | `create_task` / `confirm_task` / `resume_task` / `_run_task` |
| `scripts/platform_store.py` | SQLite 表、事件、账号锁、基线、模型运行记录 |
| `scripts/platform_config.py` | 配置加载、路径解析、环境变量默认值 |

关键入口：

```text
server.py → platform_engine.create_task()
platform_engine._loop() → _run_task()
_run_task() → _expand() → _collect() → _score() → _report()
```

### 4.2 报告与判定

| 文件 | 职责 |
|---|---|
| `scripts/render_report.py` | binary/score 报告渲染、score 校验、diff/事件/基线展示 |
| `scripts/profile_utils.py` | profile 加载、双版校验、sha256、冻结校验 |
| `scripts/model_judge.py` | 模型调用、prompt/schema、锚题校准、问法润色 |
| `scripts/sync_results.py` | 答案回写、逐题重判清单与回填 |

score 加法注入的位置：

- CSS：追加到 `</style>` 前
- 评分标准表：插入第一个 `<h2>` 前
- 每题明细：插入题号后、`<details>` 前
- 扣分总结：插入 `<h2 id=clean>` 或 footer 前

skill 的 `inject_details.py` 中 `loss_of` / `classify` 会动态加载复用；但 qid 正则和维度 key 硬编码问题在平台侧做了泛化。

### 4.3 采集与拓展

| 文件 | 职责 |
|---|---|
| `scripts/run_collect.py` | cURL 解析、task 独立配置、未完成题预筛、调用 skill collect.py |
| `scripts/expand_cases.py` | 模板 × data.json 生成候选、diff、合并 |
| `scripts/build_truth.py` | 从 data.json 行构造 expected，并生成 trace |
| `scripts/dedup_cases.py` | 基于题面+预期的近重复去重 |
| `scripts/review_gate.py` | 审核队列，只有 `approved=true` 才放行 |

### 4.4 样例与配置

| 路径 | 用途 |
|---|---|
| `config/platform.example.json` | 平台配置示例 |
| `config/templates.example.json` | 拓展模板示例 |
| `config/anchors.example.json` | 模型锚题模板，当前是占位符 |
| `profiles/ontoqa-smoke-binary.*` | binary profile 双版 |
| `profiles/customer-faq-v5.*` | score profile 双版 |
| `runs/smoke10/*` | 真采集样例和 binary 回归基线 |

---

## 5. 数据契约

### 5.1 `task.json`

通用字段：

```json
{
  "task_id": "<task_id>",
  "profile": "<profile 名>",
  "verdict_mode": "binary | score",
  "case_count": 0,
  "title": "",
  "lead": "",
  "truth_note": "",
  "target": "",
  "profile_sha256": "<sha256>"
}
```

服务创建的任务还会附加：

```json
{
  "mode": "run_only | expand_and_run",
  "report": {},
  "model": {}
}
```

`source_report_sha256` 已从样例 `runs/smoke10/task.json` 移除，不属于通用契约。

### 5.2 `cases.json`

```json
[
  {
    "qid": "<唯一题号>",
    "category": "<分类>",
    "orig": "<原题号，可选>",
    "prompt": "<题面>",
    "expected": "<预期要点，可含 HTML 片段>",
    "source": "original | expanded"
  }
]
```

拓展用例额外带：

```json
{
  "source_field": ["字段1", "字段2"],
  "trace": [{"field": "字段1", "value": "值", "source": "data.json"}],
  "reason": "生成原因",
  "filter_field": "..."
}
```

### 5.3 `progress.json`

```json
{
  "<qid>": {
    "q": "题面",
    "answer": "正文或 null",
    "err": null,
    "err_code": null,
    "elapsed": 0.0,
    "session_id": "..."
  }
}
```

完成判据：`answer` 非空。

### 5.4 `results.json`

binary：

```json
{
  "<qid>": {
    "verdict": "通过 | 不通过 | 未采集",
    "reason": "判定依据",
    "answer_html": "回答全文 HTML",
    "summary": "看助手回答（N字）",
    "manual_recheck": false,
    "rejudged": "时间 + 说明"
  }
}
```

score：

```json
{
  "<qid>": {
    "ask": "题面实际范围",
    "cover": 45,
    "fact": 25,
    "view": 20,
    "comp": 10,
    "extra": 0,
    "why": "总理由",
    "issues": [],
    "miss": [],
    "total": 100
  }
}
```

`total` 由 profile 动态计算，不写死各维相加为 100；`extra` 允许负数。

---

## 6. 关键实现决策

### 6.1 profile sha256 口径

以同名 `.json` 文件字节为准。

已验证：

```text
profiles/ontoqa-smoke-binary.json
sha256 前缀 = 4da5a32af3e1
```

与 `DESIGN.md` 中记录一致。

### 6.2 `collect.py --failed`

调研发现 skill 的 `--failed` 实际是空操作，但 `collect.py` 本身总是只跑未完成题。

平台侧仍做了显式保护：`run_collect.py` 在调用 skill 前按 `progress.json` 计算 targets，写入：

```text
runs/<task_id>/questions_targets.json
```

这样即使 skill 语义变化，也只补缺失项。

### 6.3 账号锁

锁 key：

```text
<cookie_env>|<assistant_ref>
```

当前是 SQLite `account_locks` 表，无租约/过期。

### 6.4 取数 cURL 与 adapter

`web-data-fetch/fetch.py` 实际只读 adapter，不消费 `parse_curl.py` 产出的 `request.json`。当前实现：

- `source.curl_file` 用于解析留痕 `source_request.json`
- `source.adapter` + `source.object` 用于真正取数
- `verify.py` 产出 manifest，引擎检查 `verdict == "通过"`

### 6.5 profile 新版本

`POST /api/profiles` 不会覆盖旧 profile。

例如：

```text
ontoqa-smoke-binary → ontoqa-smoke-binary-v2
```

写入双版文件。无 pyyaml 环境下，`.yaml` 文件内容写的是同构 JSON（JSON 也是合法 YAML）。

---

## 7. 验证记录

已执行并通过：

| 验证项 | 结果 |
|---|---|
| `python -m py_compile scripts/*.py` | 通过 |
| 前端 JS `node --check` | 通过 |
| binary 报告回归 | 与原 `report_真采集_重判.html` 仅差 1 行重判标记 |
| score CLI 端到端 | 标准表/明细表/扣分总结/干净参照齐全 |
| score 校验器 | `extra=-20` 被拦截 |
| 拓展流水线 | 字段值来自 data.json，trace 正确，filter gate 生效 |
| review gate | 只放行 `approved=true` |
| `POST /tasks` WAIT_CONFIRM | `filter_field_confirmed=false` 时状态正确 |
| `POST /api/profiles` | 生成新版本，不覆盖旧版 |
| 服务接口 | `/api/health`、`/tasks`、`/api/profiles`、`/prototype/index.html` 返回 200 |
| 代码写死值检查 | scripts 和 prototype 中无 `smoke10`、具体题号、`kd-sales-analysis`、本机绝对路径 |

binary 回归命令：

```powershell
python scripts/render_report.py --task runs/smoke10/task.json --out runs/smoke10/_check.html
```

与原报告对比，唯一新增：

```html
<span class=reason>2026-11-30 真采集后重判</span>
```

---

## 8. 当前缺口

### 8.1 代码层面

| 优先级 | 缺口 | 影响 | 建议 |
|---|---|---|---|
| P0 | 前端没有确认/审核/续跑/取消按钮 | 人工闸门只能调 API | 在任务中心加操作列和审核弹层 |
| P0 | 服务重启只恢复 `COLLECTING` | 其他中间态任务会卡住 | 启动时扫描非终态任务重新入队 |
| P0 | 无鉴权，CORS `*` | 不适合公网/多人环境 | 加 API Token 或网关鉴权，收紧 CORS |
| P1 | cancel 不终止子进程 | 取消后子任务可能继续跑 | 保存 PID，cancel 时 terminate，并在阶段间检查状态 |
| P1 | 账号锁无租约 | 强杀服务后锁残留 | 加 `expires_at` / heartbeat，启动清理 |
| P1 | 任务详情顶部静态 | 任务元信息展示不完整 | 调 `GET /api/tasks/<id>` 渲染详情卡 |
| P2 | 模型协议单一 | 换网关需改代码 | 抽 provider adapter |
| P2 | profile 版本历史无索引 | 不方便回滚/审计 | 从 SQLite task 记录或 `profiles/index.json` 生成 |

### 8.2 环境/数据层面

| 缺口 | 需要 |
|---|---|
| 真采集未实跑 | 有效 `QA_COOKIE`、真实 cURL |
| K3 取数未实跑 | `K3_COOKIE`、adapter、object、filter |
| 模型判读未实跑 | 模型 URL、Key、模型名 |
| 锚题校准未生效 | 替换 `config/anchors.example.json` 占位符 |
| score 原报告无损验收未做 | 原始评分报告 HTML + 评分 JSON |
| `BUDGET_EXCEEDED` / HTTP 500 / watchdog 未实测 | 真实异常场景 |

---

## 9. 后续接手建议

### 第一阶段：让它可安全试用

1. 在 `prototype/index.template.html` 和 `index.html` 加任务操作列。
2. 调通：
   - `POST /api/tasks/<id>/confirm`
   - `POST /api/tasks/<id>/resume`
   - `POST /api/tasks/<id>/cancel`
3. `server.py` 加 Token 鉴权中间件。
4. `platform_engine.py` 启动时恢复非终态任务。

### 第二阶段：稳定性

1. `platform_store.py` 的锁表加 `expires_at`。
2. `_script()` 返回/保存 PID。
3. `cancel_task()` 终止子进程。
4. 每个阶段执行前检查任务状态是否仍为运行态。

### 第三阶段：真实验收

按顺序跑：

```powershell
$env:QA_COOKIE = "..."
$env:K3_COOKIE = "..."
$env:QA_MODEL_API_URL = "..."
$env:QA_MODEL_API_KEY = "..."
$env:QA_MODEL_NAME = "..."

python -m py_compile scripts/*.py
python scripts/server.py
```

然后：

1. 创建 1 题 run_only 任务，验证采集与报告。
2. 用 `BUDGET_EXCEEDED` 测试环境验证 PAUSED/resume。
3. 创建 expand_and_run 任务，验证 WAIT_CONFIRM。
4. 用真实锚题跑模型判定。
5. 用原始 score 报告做逐字无损对照。

---

## 10. 不要踩的坑

1. **不要把 Cookie 写进 cURL 文件、配置或报告**，只走环境变量。
2. **不要覆盖 profile**，修改要生成新版本。
3. **不要沿用上一轮判定**，每轮必须基于当前答案重判。
4. **不要把 `BUDGET_EXCEEDED` 当普通失败重试**。
5. **`filter_field_confirmed=false` 必须停在 WAIT_CONFIRM**。
6. **`web-data-fetch` 文档与代码有偏差**：以代码为准，`fetch.py` 不读 `request.json`。
7. **score 的 issues 归因允许一条归多个维度**，不要 used 去重。
8. **`extra` 是扣分项，范围 `[min, 0]`**，不能按普通维度处理。
9. **binary 报告的 summary 字数不要重算**，沿用原文。
10. **修改 `runs/smoke10/` 前先确认**：它当前是 binary 回归基线样例。

---

## 11. 交接结论

代码主体已可用，推荐下一步优先补：

```text
前端闸门操作 → 重启恢复 → 基础鉴权 → 真实凭证端到端验证
```

完成这四步后，平台才适合从“本机/内网试用”进入“团队稳定使用”。
