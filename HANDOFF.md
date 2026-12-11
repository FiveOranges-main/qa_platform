# QA Platform 技术交接文件

交接日期：2026-12-02  
适用仓库：`d:\杂件\智渊\WorkBuddy\qa_platform`  
设计依据：`DESIGN.md`  
使用说明：`README.md`

---

## 1. 一句话现状

平台已从“本地脚本 + 静态原型”推进为可运行的 profile 驱动测试平台：REST 服务、SQLite 状态机、后台队列、binary/score 报告、模型判读、取数拓展、人工闸门和前端联动均已落地。

HANDOFF 第一版列出的代码层缺口已全部补齐：真正新增 Profile、前端闸门操作、服务重启恢复、API Token 鉴权、子进程取消、账号锁租约、任务详情动态化、模型 provider adapter 和 profile 版本索引均已实现。

剩余主要是真实环境验证：线上 Cookie、K3 取数、模型 API Key、锚题集和原始 score 报告。

---

## 2. 实现范围

### 已完成

| 模块 | 状态 | 说明 |
|---|---|---|
| 通用配置 | 完成 | 去掉本机绝对路径；skill 路径、模型、服务端口均可配置 |
| cURL 凭证交互 | 完成 | 粘贴 cURL 自动解析 Cookie/CSRF；脱敏 cURL 落盘；凭证仅存内存 |
| profile 双版加载 | 完成 | `.json` 为 sha256 规范来源；无 pyyaml 也能跑 |
| profile 冻结 | 完成 | 创建任务写 `profile_sha256`，渲染时校验 |
| binary 报告 | 完成 | 保持原有无损输出，仅新增重判标记 |
| score 报告 | 完成 | 标准表、五维明细、扣分分布、干净参照；三段纯加法注入 |
| 分数校验 | 完成 | 校验维度范围、extra 范围、总分、低于通过线的 issues |
| 采集入口 | 完成 | task 独立 progress；调用前预筛未完成题 |
| 重判工具 | 完成 | 生成待判清单、支持回填 verdict/reason 或 score 字段 |
| 模型判读 | 完成接口层 | provider adapter：openai / azure / generic；固定 prompt/schema；temperature=0；版本记录 |
| 取数拓展 | 完成接口层 | fetch → verify → build truth → dedup → review → merge |
| REST 服务 | 完成 | 标准库 `http.server` + `ThreadingHTTPServer`；API Token 鉴权；CORS 白名单 |
| 持久化 | 完成 | SQLite：tasks/events/locks/processes/baselines/model_runs |
| 前端联动 | 完成 | 五视图接 API；闸门按钮、审核弹层、任务详情动态化；Profile 新增与历史 |
| 服务恢复 | 完成 | 启动扫描非终态任务重新入队；`COLLECTING` 遵守 retry_after |
| 子进程取消 | 完成 | `processes` 表记录 PID；cancel 终止子进程；阶段间检查取消状态 |
| 账号锁 | 完成 | 租约 + 心跳 + 启动清理过期锁 |
| profile 索引 | 完成 | `profiles/index.json` 记录版本历史、sha 和任务引用数 |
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
| `scripts/curl_credentials.py` | cURL 解析、Cookie/CSRF 提取、脱敏 cURL 生成 |
| `scripts/credential_store.py` | 进程内临时凭证库，按 env + credential_id 提供子进程环境变量 |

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
| `scripts/xlsx_cases.py` | 上传 Excel 用例表解析为标准 cases 数组 |

### 4.4 样例与配置

| 路径 | 用途 |
|---|---|
| `config/platform.example.json` | 平台配置示例 |
| `config/templates.example.json` | 拓展模板示例 |
| `config/anchors.json` | 默认锚题集：12 正例 + 3 负例，来自用户提供的 30 条报告/xlsx |
| `config/anchors.full.json` | 全量锚题集：30 条正例 |
| `config/anchors.example.json` | 锚题模板，保留作格式说明 |
| `assets/reference/ontoqa_smoke30_report.html` | 用户提供的 30 条判定报告原件 |
| `profiles/ontoqa-smoke-binary.*` | binary profile 双版 |
| `profiles/customer-faq-v5.*` | score profile 双版 |
| `runs/smoke10/*` | 真采集样例和 binary 回归基线 |
| `runs/ontoqa_smoke30/*` | 30 条判定报告抽取出的基线任务 |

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

### 6.6 Profile 真正新增

`POST /api/profiles/create` 从零创建 profile：

- 名称必须唯一且合法
- 双版文件同时写入
- `.json` 为 sha256 规范来源
- 通过 `profiles/index.json` 记录版本历史

### 6.7 鉴权与 CORS

`QA_API_TOKEN` 设置后：

- `/api/health` 与静态页面开放
- 其他 API 和报告需要 Bearer Token
- 报告链接可用 `?token=` 传 Token
- `QA_ALLOWED_ORIGINS` 控制 CORS 白名单；为空时只允许同源

### 6.8 取消与锁租约

- `processes` 表记录子进程 PID
- cancel 终止 PID，并标记任务 `CANCELLED`
- `_script()` 每轮轮询取消状态并刷新账号锁心跳
- 账号锁带 `expires_at`，服务启动清理过期锁

### 6.9 模型 provider adapter

`model.provider` 支持：

| provider | 认证头 | 响应解析 |
|---|---|---|
| `openai` | `Authorization: Bearer` | `choices[0].message.content` |
| `azure` | `api-key` | `choices[0].message.content` |
| `generic` | `Authorization: Bearer` | 尝试 `choices` / `output` / `response` / `content` / `text` |

### 6.10 cURL 凭证交互

当前交互已从“手工设置环境变量”改为“粘贴 cURL 自动解析”：

```text
target.curl_text → QA_COOKIE / QA_CSRF / assistantRef → runs/<task_id>/curl.txt（脱敏）
source.curl_text → K3_COOKIE / K3_CSRF               → runs/<task_id>/source_curl.txt（脱敏）
```

- Cookie/CSRF 只存 `credential_store` 进程内存
- 子进程运行时通过环境变量注入
- 日志、SQLite、报告、配置均不写明文 Cookie
- 服务重启后凭证丢失，需要重新粘贴
- 环境变量方式仍兼容，作为兜底

新增接口：

```text
POST /api/credentials/import
GET  /api/credentials
POST /api/credentials/clear
```

被测 cURL 解析增强：

- 支持相邻粘贴的多条 cURL，不再要求空行分隔
- 创建任务前校验必须包含 `POST .../sessions/{id}/messages`
- 缺少发消息 cURL 时在任务创建阶段直接拦截，不再等采集阶段 `exit=1`
- 子进程固定 `PYTHONIOENCODING=utf-8`，修复事件日志中文乱码

### 6.11 30 条锚题与基线报告

用户提供两份业务资产：

```text
ontoqa_11-30冒烟测试30条_判定报告.html
ontoqa_11-30冒烟测试集_30条_判定回填.xlsx
```

处理结论：

- 全量 30 条正例写入 `config/anchors.full.json`
- 默认 12 条代表性正例 + 3 条已知错误答案负例写入 `config/anchors.json`
- 原报告复制到 `assets/reference/ontoqa_smoke30_report.html`
- 用原报告抽取 `runs/ontoqa_smoke30/` 基线任务（cases/results/task）
- 平台重渲染报告写入 `runs/ontoqa_smoke30/report_platform.html`

负例来自报告中明确记录的已知错误答案，不虚构业务结论。

### 6.12 模型校准升级

真实模型联调发现两项问题：

1. `model.name` / `api_key_env` 被配置路径展开，导致 Key 读取失败
2. 15 条锚题一次性判读时模型偶发串题/漏判

处理：

- 配置只展开路径字段，模型名、环境变量名、API URL 不再路径化
- 模型基础 URL 支持自动补 `/chat/completions`
- 锚题校准改为分批执行，默认 `anchor_batch_size=5`
- 锚题理由关键词改为软审计字段，严格校验只按判定结论
- 因“查无后提示相近单号”口径分歧，新增 `ontoqa-smoke-binary-v2`，旧任务仍冻结 v1

真实校准结果：

```text
deepseek-v4.1-flash
15 条锚题分 3 批校准通过
```

### 6.13 Excel 用例集上传

测试用例集入口从手填 JSON/路径改为 Excel 上传：

- 前端读取 `.xlsx` 为 base64 后调用 `POST /api/cases/import`
- 后端用 `xlsx_cases.py` 解析，返回标准 `cases` 数组
- 表头支持中英文别名；必须同时识别 `prompt` 和 `expected`
- `qid` 缺失时自动生成 `XLSX-001` 形式编号
- 上传内容不写文件、不进 SQLite、不进日志
- 创建的任务直接携带解析后的 `cases.inline`

样例文件：

```text
assets/reference/ontoqa_11-30冒烟测试集_30条_判定回填.xlsx
```

### 6.14 状态中文与实时反馈

总览结构不变，显示层改造：

- 状态徽标显示中文标签，API/SQLite 仍保留英文状态值
- 任务视图像 `collected` / `judged`，区分“已采集”和“已判定”
- 总览每 3 秒轮询 `/tasks` 和当前任务详情，不重绘新建任务表单
- 操作反馈改为页面内 toast，按钮提交期间禁用
- `/api/health` 增加 `model_configured` / `model_name`，前端提示模型是否就绪
- 采集子进程显式设置 `PYTHONIOENCODING=utf-8`

### 6.15 新建任务表单去 JSON 化

普通用户不再直接填写 JSON：

- 执行参数改为中文表单：每题间隔、连续失败上限、失败后重试间隔、自动判读开关
- 拓展配置改为中文表单：目标题数、过滤字段确认、人工审核开关
- 复杂模板仅保留在“高级”折叠区，默认不影响使用
- `auto_judge` 默认勾选，避免 score 模式因空扣分点导致误失败

### 6.16 全站用户语言检查

按“不懂程序的用户也能用”的标准复查全部页面：

- 去掉“原型 · 前端演示”“API Token”“Profile”“score/binary”“sha256”“task_id”等直露术语
- Profile 管理改为“判卷标准”，模式显示为中文
- 报告中心空状态时隐藏答案对比表
- 任务中心删除静态假进度条，改为真实事件时间线
- 总览统计改为真实数据：最近任务用例数、最近任务耗时
- 任务列表压缩列宽，去掉横向滚动
- 新建任务预览改为中文摘要，接口参数收进“高级”折叠区
- 审核弹窗改为勾选用例，JSON 只留在高级区

### 6.17 凭证持久化与采集跳过

- `credential_store` 改为本地凭证文件：`runs/.credentials.json`
- 凭证文件已加入 `.gitignore`，不进 Git；内部 base64 编码，不是强加密
- 服务启动时自动恢复凭证，新建任务粘贴一次 cURL 后无需每次重填
- `curl.txt` 仍为脱敏文件，SQLite/日志不含 Cookie
- 采集已全部完成时，续跑直接跳过采集阶段进入判读，不再要求 Cookie
- 任务中心支持原地修正自动判读与执行参数，无需新建任务

### 6.18 表内评判标准优先

- `xlsx_cases.py` 扩展评判标准列识别：正向标准、关键值、负例标准、人工金标、判定依据
- `核对关键值` 不再固定视为负例，改为独立 `key_checks`
- 允许没有评判标准列的表格导入，标记为 `criteria_source=none`
- `model_judge.py` 要求模型先逐条核对表内标准并给出 evidence，再给五维参考分
- 判定优先级：人工金标 > 负例命中 > 表内正向/关键值 > 五维参考分
- 表内标准与五维分冲突时按表内标准，并标记 `needs_review`
- `render_report.py` 增加“表内标准核对”表格，显示来源、标准、结果和依据
- 前端上传 Excel 后显示识别到的评判标准列与有/无标准题数

### 6.19 5xx 即时重试与未采题目拦截

- `run_collect.py` 在采集子进程返回 0 后，只筛选 `answer` 为空且错误为 5xx 的题目
- 5xx 题目生成独立 `questions_5xx_retry.json`，最多重试 2 轮，默认间隔 3 秒
- 重试只跑失败题，不改已成功题；`BUDGET_EXCEEDED` 和连续失败 3 次仍按原逻辑退出
- `platform_engine._collect()` 在 `exit=0` 后检查所有 case 是否都有答案
- 若仍有未采题目，任务进入 `PAUSED`，不再进入判读和报告阶段

### 6.20 报告下载按钮

- 报告中心每个已完成报告增加“下载报告”按钮
- 任务中心和任务详情中，已完成状态也提供下载入口
- 报告路由支持 `?download=1`，返回 `Content-Disposition: attachment`
- 下载文件名为 `report_<task_id>.html`
- 原“打开报告”行为保持不变

### 6.21 cURL 解析确认弹窗

- 新建任务的被测请求、取数请求，以及任务中心补填 cURL 处均增加“解析”按钮
- 新增 `POST /api/curl/parse`，只读解析，不保存凭证
- 弹窗展示角色助手、请求方法、网站地址、请求块数、Cookie 名称与数量、CSRF 状态
- 弹窗展示脱敏后的 cURL，不含 Cookie 值
- 角色、发消息请求或 Cookie 缺失时给出明确警告

### 6.22 前端工作台重构

- 顶栏收敛访问令牌入口，改为用户设置弹窗
- 左侧导航保留文字标签；移动端改为底部导航
- 总览与任务中心改用紧凑 KPI 条
- 任务中心精简为任务/状态/进度/结果/操作五列，移动端改任务卡片
- 操作按钮按任务状态收敛，异常任务显示原因与下一步
- 新建任务改为四步向导：用例、被测入口、判卷设置、确认创建
- 任务详情失败题优先显示，状态横幅补充“下一步”指引
- 报告中心改为清晰的列表与归档入口

### 6.23 任务中心二次重构

- 任务中心改为“待处理优先 + 列表 + 右侧详情抽屉”的工作台模型
- 新增待处理队列，优先展示暂停、失败、待确认任务，并直接给出“去处理”入口
- 任务详情从列表下方移入右侧抽屉，列表保持原位；移动端抽屉全屏
- 需处理任务行增加浅色状态底纹，便于快速定位
- 新建任务四步向导增加每一步的说明提示
- 状态横幅统一为“当前状态 / 原因 / 下一步”三段式

### 6.24 总览指标与任务管理闭环

- 总览 KPI 调整为：累计任务、运行中、最近判定通过率、平均耗时
- 通过率按近 7 天已完成任务加权计算：`sum(passed)/sum(judged)`
- 平均耗时按近 7 天已完成任务计算
- 删除总览底部“快速开始”，仅保留右上角全局新建任务入口
- 任务为空时，在空状态中提供“创建第一个任务”引导
- 任务中心增加复选框、批量操作栏、删除/归档/回收站能力
- 后端 `tasks` 表增加 `request_id/title/archived_at/deleted_at` 字段
- 新增 `POST /api/tasks/batch`，支持 cancel/resume/archive/unarchive/delete/restore/purge
- 运行中任务不能直接删除，需先取消

### 6.25 防重复创建任务

- 前端创建按钮点击后立即禁用，防止快速连点
- 前端生成并保存 `request_id`，网络重试复用同一请求号
- 后端按 `request_id` 幂等：重复请求返回原任务，不创建新任务
- 同名任务自动追加时间戳后缀：`任务名 · YYYYMMDD-HHMMSS`
- 技术唯一性由 `task_id/request_id` 保证，任务名只做展示层区分

### 6.26 任务重跑

- 新增“重跑”：停止当前进程、释放账号锁，清空采集/判读/报告产物后按当前用例从头执行
- 重跑保留用例、cURL/凭证、判卷标准和执行设置；不清空 baselines
- `expand_and_run` 任务重跑时复用已确认用例，设置 `rerun_skip_expand=true`，避免重复拓展
- 单任务入口：`POST /api/tasks/<id>/rerun`
- 批量入口：`POST /api/tasks/batch` 的 `rerun` action
- 前端在任务行、详情抽屉和批量工具栏提供“重跑”，并带清空结果的确认提示

### 6.27 判卷标准删除与报告变化重做

- 判卷标准支持删除，但被任务使用时禁止删除并给出明确提示
- 任务中心自动刷新间隔从 3 秒调整为 15 秒
- 删除报告中心“答案变化对比”模块及无意义的字数差计算
- 重跑前保存上一轮快照到 `history/`，最多保留 10 轮
- 新增“重跑前后变化”：对比同一任务上一轮与本轮的判定/分数，展示改善、退化、无变化
- 任务详情抽屉和 HTML 报告都展示“重跑前后变化”
- HTML 报告中的旧基线模块改名为“同标准历史基线（参考）”并补充口径说明

### 6.28 单一角色助手约束

- 产品决策：一份测试集/一个任务只对应一个角色助手，不做题目级多角色路由
- Excel 新增识别“目标助手 / assistantRef / 角色 / 助手”等列
- 同一份 Excel 中出现多个不同角色时，导入直接拒绝并提示按助手拆分
- 创建任务时再次校验用例中的角色助手一致性
- 若 Excel 只有一个角色且 cURL 中未声明角色，用表中角色补全任务目标
- 若 Excel 角色与 cURL 中角色不一致，创建任务直接拒绝

### 6.29 人工判读界面

- 关闭 `auto_judge` 后，采集完成进入 `WAIT_REVIEW`，不再调用模型判读
- 任务中心新增“需处理/待判读”口径和“待判读”筛选
- 任务详情抽屉新增人工判读区域，逐题展示问题、预期和真实回答
- binary 模式录入“判定 + 判定理由”
- score 模式录入各维度分数、判定说明、扣分点、漏答点
- 支持部分保存；全部题完成后自动生成报告并把任务置为 `DONE`
- 新增接口：
  - `GET /api/tasks/<id>/manual-review`
  - `POST /api/tasks/<id>/manual-review`
- 人工判读结果写入 `results.json`，标记 `manual_reviewed / rejudged / judge_source=manual`
- 低于通过线的 score 结果必须填写扣分点

### 6.30 前端模块化

- 删除 `prototype/index.template.html`，不再由服务端注入 `__DATA__`
- `prototype/index.html` 只保留 HTML 骨架，引用外部 CSS 和 ES Module
- 样式抽到 `prototype/assets/qa.css`
- 入口 `prototype/assets/qa.js` 负责路由、启动和 window 全局函数桥接
- `assets/lib/state.js` 保存共享状态，`assets/lib/core.js` 保存公共能力
- `assets/views/` 按视图拆分：
  - `tasks.js`：总览任务卡、任务中心、批量操作
  - `detail.js`：详情抽屉、用例表、人工判读
  - `reports.js`：报告中心
  - `profiles.js`：判卷标准
  - `wizard.js`：新建任务向导
- 新增 `GET /api/bootstrap`，启动时一次返回任务、判卷标准、模型状态和首屏用例
- 保留原生 ES Module，不引入 npm 构建链

### 6.31 用户权限与操作审计

- 新增本地用户存储 `config/users.json`（已加入 `.gitignore`）
- 密码使用 PBKDF2 + 随机 salt 哈希，不保存明文
- 三个角色：
  - `admin`：全部权限、用户管理、判卷标准删除、审计查看
  - `tester`：创建/运行/续跑/重跑/人工判读等日常操作，不能管理用户或删除数据
  - `viewer`：只读
- 兼容原有共享 `api_token`，配置为 token 时仍视为管理员
- 首次启动可通过 `QA_ADMIN_USER / QA_ADMIN_PASSWORD` 创建管理员
- 未创建任何用户时保留“本机匿名管理员”模式，方便单机使用
- 创建第一个本地用户后，匿名访问自动关闭，必须登录
- 新增会话接口：
  - `GET /api/session`
  - `POST /api/login`
  - `POST /api/logout`
- 新增用户管理接口：
  - `GET /api/users`
  - `POST /api/users/create`
  - `POST /api/users/<username>/role`
  - `POST /api/users/<username>/password`
  - `POST /api/users/<username>/delete`
- 新增操作审计：
  - 本地文件 `runs/audit.jsonl`（已加入 `.gitignore`）
  - 自动记录 POST 操作的操作人、角色、接口、状态和时间
  - 密码、token、cURL、base64 内容自动脱敏
  - `GET /api/audit` 仅管理员可访问
- 前端新增“权限与审计”视图，提供登录、用户管理、角色调整和审计查看
- API Token 输入框已从前端移除；服务端鉴权兼容逻辑保留，浏览器旧 token 仍会被读取，但不再提供新入口
- 新增本机用户恢复命令：
  - `python scripts/manage_users.py list`
  - `python scripts/manage_users.py reset <username>`
  - `python scripts/manage_users.py add <username> --role tester`
  - `python scripts/manage_users.py role <username> <role>`
  - `python scripts/manage_users.py delete <username>`

### 6.32 内置适配器与去本地 skill 化

- 平台默认不再依赖 `~/.workbuddy/skills`
- 新增 `scripts/adapters/collector/collect.py`，内置 HTTP/SSE 采集器
  - 去掉原 skill 中硬编码站点地址
  - Cookie 环境变量由 `auth_env` 配置指定
- 新增 `scripts/adapters/report/rules.py`
  - 内置 `loss_of / classify / why_phrase`
  - 替代 `inject_details.py` 的核心函数
- 新增 `scripts/adapters/source/common.py`、`fetch.py`、`verify.py`
  - 内置取数、会话自检、分段拉取、去重和核验
- 新增脱敏适配器模板：
  - `config/adapters/k3cloud.example.json`
  - `config/adapters/ontoqa.example.json`
  - 真实 `config/adapters/*.json` 已加入 `.gitignore`
- `scripts/platform_config.py` 新增：
  - `runtime.use_builtin_adapters`
  - `runtime.allow_local_skills`
  - `adapter_script()`
  - `adapter_config()`
- 采集、取数、报告渲染调用点已切换到内置适配器，本地 skill 只在显式开启时兼容
- `GET /api/health` 和 `GET /api/bootstrap` 返回适配器健康状态
- 新增测试：
  - 无本地 skill 时适配器路径仍指向仓库内文件
  - 报告规则来自内置 adapter
  - 适配器示例脱敏
  - 内置采集器通过本地 HTTP/SSE 服务完成一次真实采集

### 6.33 在线化基础改造（第一批）

- 任务归属：
  - `tasks` 增加 `owner` 字段，旧任务迁移为 `local`
  - 任务列表、任务详情、子资源、报告、批量操作、凭证 ID 均按 owner 隔离
  - admin 可访问全部，tester 仅自己的任务，viewer 仅只读可见范围
- Worker 稳定性：
  - `tasks` 增加 `stage` / `generation`
  - 关键 JSON 写入改为临时文件 + `os.replace` 原子替换
  - rerun 递增 generation；旧 worker 发现代次变化会退出，不覆盖新结果
  - 账号锁冲突改为有限等待，默认 60 秒，可通过 `QA_LOCK_WAIT_SECONDS` 调整
- 部署配置外置：
  - `server.host/port`、`QA_MODEL_*`、`QA_DB_PATH`、执行参数等支持环境变量覆盖配置文件
  - `config/platform.example.json` 改为占位符写法
- 报告发布快照：
  - 新增 `report_publications` 表
  - 发布时复制不可变报告快照
  - 报告中心读取发布快照；撤销后链接失效
- 模型重试与分批：
  - `call_chat()` 支持重试与指数退避
  - `QA_JUDGE_BATCH_SIZE` 可开启分批判读
  - 判读 meta 记录批次数与批次大小
- 最小操作审计：
  - 修正 method/path 字段顺序
  - 401/403、POST 操作、任务读取、报告下载、用户与凭证列表纳入审计

### 6.34 失败题稳定性分析

- 基于最多 10 轮重跑快照和当前结果统计失败题稳定性
- binary 模式将“不通过/未采集”视为失败
- score 模式按判卷标准通过线判断失败
- 每题统计：
  - 多轮结果轨迹
  - 失败次数
  - 失败率
  - 连续失败轮数
  - 最近趋势
- 趋势分类：
  - 稳定失败
  - 高频失败
  - 偶发失败
  - 已恢复
  - 回归
  - 稳定通过
  - 样本不足
- 任务详情抽屉新增“失败题稳定性分析”区块，重点展示风险题
- HTML 报告新增同区块
- 新增接口：
  - `GET /api/tasks/<id>/stability`
- 旧任务缺少 `stability_compare.json` 时，接口和详情页会按当前结果实时计算，显示“样本不足”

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
| `POST /api/profiles/create` | 从零创建 profile 双版，返回 sha256 |
| cURL 凭证解析 | 正确提取 Cookie/CSRF；脱敏 cURL 不含 Cookie；凭证保存本机并支持重启恢复 |
| 相邻 cURL 拆分 | 无空行的两条 cURL 正确拆分并识别 messages 请求 |
| 采集失败前置拦截 | 缺少 messages cURL 时在 create_task 阶段返回清晰错误，不产生空目录 |
| 锚题集加载 | 默认 15 条（12 正 + 3 负），全量 30 条；路径由 `model.anchors_file` 指向 |
| 模型真实联调 | `deepseek-v4.1-flash` 连通成功；15 条锚题分 3 批校准通过 |
| Excel 用例导入 | 30 条样例解析成功；6 个业务域；创建任务带入 30 条 cases |
| 状态与实时反馈 | 中文状态标签；任务视图含 collected/judged；每 3 秒轮询；toast 操作反馈 |
| 新建任务表单 | 执行参数与拓展配置改为中文控件；默认开启 auto_judge；高级模板折叠 |
| 表内评判标准 | Excel 列别名识别、标准核对 evidence、表内优先合成规则、报告核对明细 |
| 5xx 补采拦截 | 5xx 单题即时重试；exit=0 后未采题目检测并暂停 |
| 报告下载 | 报告中心与已完成任务提供下载按钮；download=1 返回附件响应 |
| cURL 解析确认 | 三处粘贴入口增加解析按钮；弹窗显示角色与脱敏结果且不保存凭证 |
| 工作台重构 | 任务中心 KPI/筛选/五列表格/移动卡片；新建任务四步向导；状态下一步指引 |
| 任务中心二次重构 | 待处理队列、右侧详情抽屉、移动端全屏抽屉、向导步骤提示 |
| 总览指标与任务管理 | KPI 新口径、移除快速开始、批量操作、软删除/回收站/彻底删除 |
| 防重复创建 | 按钮禁用、request_id 幂等、同名任务时间戳后缀 |
| 任务重跑 | 清空结果并重新入队；单任务与批量入口均验证 |
| 判卷标准删除 | 未引用标准可删除；被引用标准被明确拦截 |
| 重跑变化 | 快照、逐题判定/分数变化、报告区块均验证 |
| 单一角色约束 | 多角色 Excel 拒绝、角色冲突拒绝、单角色通过均验证 |
| 人工判读 | binary/score 保存、非法判定拦截、报告生成、界面保存均验证 |
| 前端模块化 | 模块语法、导入解析、全局桥接、bootstrap、静态骨架均验证 |
| 用户权限与审计 | 首用户管理员、角色校验、登录拦截、tester 权限、审计脱敏、界面登录登出均验证 |
| 内置适配器 | 36 个测试通过；无本地 skill 的 HTTP/SSE 采集、适配器健康检查和脱敏模板均验证 |
| 失败题稳定性 | 38 个测试通过；稳定失败、偶发失败、已恢复、回归及旧任务兼容均验证 |
| 30 条基线任务 | cases/results/task 均为 30 条；平台重渲染报告成功 |
| profile 版本索引 | `profiles/index.json` 正确记录 v1/v2 与引用数 |
| `WAIT_CONFIRM` → cancel → resume | 状态流转通过；cancel 返回终止 PID 列表 |
| `GET /api/tasks/<id>/review-queue` | 返回审核队列或空对象 |
| API Token | 无 token / 错误 token 返回 401；正确 token 返回 200 |
| 服务重启恢复 | 非终态任务重新入队，不会静默卡住 |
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

### 8.1 代码层面（已全部修复）

| 优先级 | 原缺口 | 当前实现 |
|---|---|---|
| P0 | 前端没有确认/审核/续跑/取消按钮 | 任务列表新增操作列；审核弹层从 `GET /api/tasks/<id>/review-queue` 加载队列；按钮调用 confirm/resume/cancel |
| P0 | 服务重启只恢复 `COLLECTING` | `start_background()` 扫描全部非终态任务重新入队；`COLLECTING` 遵守 `retry_after` |
| P0 | 无鉴权，CORS `*` | `QA_API_TOKEN` 鉴权；报告支持 `?token=`；CORS 改为白名单/同源 |
| P1 | cancel 不终止子进程 | `processes` 表记录 PID；cancel 终止进程；`_script()` 轮询取消状态；阶段间 `_ensure_active()` |
| P1 | 账号锁无租约 | `expires_at` / `heartbeat_at`；采集期间刷新；启动清理过期锁 |
| P1 | 任务详情顶部静态 | `renderTaskDetail()` 调用 `GET /api/tasks/<id>` 填充详情卡、状态、事件时间线 |
| P2 | 模型协议单一 | `model_judge._build_request()` / `_parse_response()` 支持 openai / azure / generic |
| P2 | profile 版本历史无索引 | `profiles/index.json`；`POST /api/profiles/create` 支持从零新增 profile |
| P2 | 无法真正新增 profile | 前端“新增 Profile”按钮 + `POST /api/profiles/create`；双版写入、sha256 计算、禁止覆盖 |

### 8.2 环境/数据层面

| 缺口 | 需要 |
|---|---|
| 真采集未实跑 | 有效 `QA_COOKIE`、真实 cURL |
| K3 取数未实跑 | `K3_COOKIE`、adapter、object、filter |
| 模型判读未实跑 | 模型 URL、Key、模型名 |
| 锚题真实判读未跑 | 已提供默认/全量锚题；仍需模型 API Key 执行真实校准 |
| score 原报告无损验收未做 | 原始评分报告 HTML + 评分 JSON |
| `BUDGET_EXCEEDED` / HTTP 500 / watchdog 未实测 | 真实异常场景 |

---

## 9. 后续接手建议

### 第一阶段：让它可安全试用（已完成）

1. 任务操作列、审核弹层、任务详情动态化已完成。
2. confirm / resume / cancel 接口与前端按钮已调通。
3. `QA_API_TOKEN` 鉴权与 CORS 白名单已完成。
4. 服务启动恢复非终态任务已完成。

### 第二阶段：稳定性（已完成）

1. 账号锁租约与心跳已实现。
2. `_script()` 记录 PID 并轮询取消状态。
3. `cancel_task()` 终止子进程。
4. 每个阶段执行前 `_ensure_active()` 检查任务状态。

### 第三阶段：真实验收（待用户提供凭证）

按顺序跑：

```powershell
$env:QA_COOKIE = "..."
$env:K3_COOKIE = "..."
$env:QA_MODEL_PROVIDER = "openai"
$env:QA_MODEL_API_URL = "..."
$env:QA_MODEL_API_KEY = "..."
$env:QA_MODEL_NAME = "..."
$env:QA_API_TOKEN = "..."

python -m py_compile scripts/*.py
python scripts/server.py
```

然后：

1. 创建 1 题 run_only 任务，验证采集与报告。
2. 用 `BUDGET_EXCEEDED` 测试环境验证 PAUSED/resume。
3. 创建 expand_and_run 任务，验证 WAIT_CONFIRM。
4. 用 `config/anchors.json` / `config/anchors.full.json` 跑真实模型校准。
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

代码主体已可用，HANDOFF 第一版列出的代码层缺口均已补齐。当前推荐下一步只剩：

```text
真实凭证端到端验证 → 锚题校准 → score 原报告逐字验收 → 生产网关/备份
```

用户提供 API Key 和线上 Cookie 后，按第 9 节第三阶段逐项验收即可。
