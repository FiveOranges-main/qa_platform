# QA Platform 设计文档 v1.0

> 目标：把两个 skill（`onto-qa-app-question-test` 问答评测、`web-data-fetch` 取数核验）整合为一个 **profile 驱动的问答测试平台**。
> 本文档交给 CodeBuddy 完成剩余实现。**先读第 2 节现状，不要重写已有代码。**

---

## 1. 核心设计原则

1. **一条流水线，profile 决定怎么判、怎么渲染**。不做"二元判定"和"五维打分"两套流程。
   ```
   准备 → 接入探测 → 采集 → 判定 → 报告
                  ↑ 拓展为可选前置（取数 → 核验 → 生成用例 → 合并 → 汇入采集）
   ```
2. **profile 是唯一口径来源**。判定模式、维度、阈值、报告展示字段全部从 profile 读。换用例集 = 换 profile，脚本不动。
3. **版本冻结，不覆盖**。task 记录 profile 名 + version + sha256。改 profile 走新版本，老任务永远按当时口径复现。
4. **判定不可跨轮沿用**。被测助手输出不稳定（实测同题字数差 1678 字），每轮必须基于当轮答案重新判定。
5. **凭证只走环境变量，绝不落盘**。`QA_COOKIE` / `K3_COOKIE`。cURL 文件必须剥离 `-b` Cookie。

---

## 2. 现状盘点（已实现，勿重写）

工作目录：`D:\杂件\智渊\WorkBuddy\qa_platform\`

### 2.1 已交付文件

| 文件 | 行数 | 作用 | 状态 |
|---|---|---|---|
| `scripts/extract_smoke.py` | 85 | 从原判定报告 HTML 无损抽取用例/判定，生成三份 JSON | 可用 |
| `scripts/run_collect.py` | 81 | 解析 cURL → 生成 `collect_config.json` → 调 skill 的 `collect.py` | 可用 |
| `scripts/sync_results.py` | 58 | 把 `progress.json` 答案回写 `results.json`，`--diff` 看字数差 | 可用 |
| `scripts/render_report.py` | 157 | 按 profile 渲染报告，**binary 分支可用，score 分支报错占位** | 部分 |
| `assets/report.css` | — | 从原报告原样提取的样式 | 可用 |
| `profiles/ontoqa-smoke-binary.yaml/.json` | — | 二元判定 profile（两版，因本机无 pyyaml） | 可用 |
| `prototype/index.html` | 491 | 前端原型，5 视图 + Profile 编辑弹层 + hash 路由 | 可用 |
| `prototype/index.template.html` | 370 | 原型模板，数据通过 `__DATA__` 占位符注入 | 可用 |
| `runs/smoke10/*` | — | 完整样例：10 题真采集的 task/cases/results/progress/3 份报告 | 样例 |

### 2.2 已验证结论（不要重复验证）

- 10 题真采集全部成功（首轮 9 题 + SM-API-02 补跑 OK），总耗时 415 秒
- binary 报告校验：统计 10/10/0/100%、题号集合一致、四字段逐条无损、CSS 完全一致
- 冒烟报告 SM-ORD-04 已重判通过（旧答案错、新答案对），有 `rejudged` 字段可回溯
- profile sha256 前缀 `4da5a32af3e1`

### 2.3 未实现（CodeBuddy 要做）

- `render_report.py` 的 **score 分支**（当前直接报错）
- **模型接入**：判定环节目前靠人工/助手读答案填 `results.json`，未接 API
- **取数拓展流程**：`web-data-fetch` 那条线一行未动
- **API/服务层**：目前是本地脚本 + JSON，无 HTTP 服务、无队列、无持久化
- **前端原型的后端联动**：原型数据内嵌，未接真实接口
- **通用化**：`run_collect.py` 的 `SKILL` 路径、`render_report.py` 的 `ROOT` 都是本机绝对路径需改配置

---

## 3. 数据契约（四份 JSON 贯穿）

所有产物落在 `runs/{task_id}/`。每阶段只读上一阶段产物，不回头调前序接口。

### 3.1 `task.json` — 任务元数据

> **字段是契约，值只是示例**。以下是通用模板，尖括号占位符表示运行时填入。
> 平台不得把任何具体用例集、题号、助手名、报告标题写死在代码里。

```json
{
  "task_id": "<任务唯一 ID，如 run_20261130_001>",
  "profile": "<profile 名，决定 verdict_mode / 维度 / 阈值>",
  "verdict_mode": "binary | score",
  "case_count": 0,
  "title": "<报告标题，从用例集或入参生成>",
  "lead": "<报告导语，从用例集或入参生成>",
  "truth_note": "<页脚：真值来源 ｜ 被测 ｜ 日期>",
  "target": "<被测 assistantRef，从 cURL 解析或入参指定>",
  "profile_sha256": "<创建任务时冻结的 profile 文件 sha256>"
}
```

字段说明：

| 字段 | 来源 | 说明 |
|---|---|---|
| `task_id` | 创建任务时生成 | 决定产物目录 `runs/{task_id}/`，同时用于进度隔离 |
| `profile` | 入参 | 唯一口径来源，见第 3.5 节 |
| `verdict_mode` | 从 profile 读取 | 冗余存一份便于报告渲染快速分支；须与 profile 一致 |
| `case_count` | 由 `cases.json` 长度计算 | 不用入参传入，避免不一致 |
| `title` / `lead` / `truth_note` | 入参或用例集元数据 | 纯展示文案，渲染器不解释其内容 |
| `target` | cURL 解析 / 入参 | 被测助手标识，不写死 |
| `profile_sha256` | 创建任务时计算 | 版本冻结；profile 更新后老任务仍按此 sha256 复现 |

**示例值**见 `runs/smoke10/task.json`（真实跑通过的那份）：`task_id=smoke10`、`profile=ontoqa-smoke-binary`、`case_count=10`、`target=kd-sales-analysis`。该文件里的 `source_report_sha256` 是"从原报告抽取"这个一次性场景的痕迹，**不属于通用契约，新实现不要带这个字段**。

### 3.2 `cases.json` — 用例集（数组）

> 以下是**字段结构示例**，qid / 题面 / 分类均由用例集提供，渲染器不预设任何具体题目。

```json
[{
  "qid": "<用例唯一 ID>",
  "category": "<分类，报告据此分组>",
  "orig": "<原用例编号，可选>",
  "prompt": "<测试问题>",
  "expected": "预期要点（HTML 片段，可含 <br>）",
  "source": "original | expanded"
}]
```

`source=expanded` 标记拓展生成的用例，报告据此生成"拓展前后差异"区。

### 3.3 `progress.json` — 采集进度（dict，按 qid）

```json
{
  "<qid>": {
    "q": "题面", "answer": "正文（纯文本）", "err": null, "err_code": null,
    "elapsed": 0.0, "session_id": "..."
  }
}
```

由 skill 的 `collect.py` 产出。断点续跑按 `answer` 非空判定完成。键名来自 `cases.json` 的 qid，不预设。

### 3.4 `results.json` — 判定结果（dict，按 qid）

binary 模式：
```json
{
  "SM-ORD-04": {
    "verdict": "通过 | 不通过 | 未采集",
    "reason": "判定依据",
    "answer_html": "回答全文（HTML 片段）",
    "summary": "看助手回答（N字）",
    "manual_recheck": false,
    "rejudged": "2026-11-30 真采集后重判",
    "collected_elapsed": 15.4,
    "collected_session": "..."
  }
}
```

score 模式（待实现）：
```json
{
  "qid": {
    "ask": "题面实际范围",
    "cover": 45, "fact": 25, "view": 20, "comp": 10, "extra": 0,
    "why": "总理由", "issues": ["扣分点"], "miss": ["漏答要点"]
  }
}
```

### 3.5 profile schema

```yaml
name: ontoqa-smoke-binary
scene: 场景中文名
version: v1
verdict_mode: binary          # binary | score，默认 score
principle: 判定口径（注入给判读者）
verdicts:                     # binary 专用
  - {key: pass, label: 通过}
  - {key: fail, label: 不通过}
  - {key: not_collected, label: 未采集}
report:                       # binary 专用
  group_by: category
  show: [qid, category, orig, question, expected, verdict, reason, answer]
summary_lines: []             # 报告总体结论的附加说明
# score 模式沿用：dimensions[] / thresholds / deduction_hints / attribution
```

**每个 profile 必须同时提供 `.yaml` 和 `.json` 两版**（本机无 pyyaml，渲染器会自动回退 JSON）。

---

## 4. 接口设计

### 4.1 CLI（当前形态）

```bash
# 抽取用例
python extract_smoke.py --src 原报告.html --out runs/smoke10

# 生成采集配置（解析 cURL）
export QA_COOKIE='...'
python run_collect.py --curl-file curl.txt --out runs/smoke10/progress.json
# 加 --run 正式采集，加 --failed 断点续跑

# 答案回写
python sync_results.py --run runs/smoke10 [--diff]

# 渲染报告
python render_report.py --task runs/smoke10/task.json [--out report.html]
```

### 4.2 REST（待实现，前端原型已按此设计入参）

```
POST /tasks                 创建任务，返回 task_id + state
GET  /tasks/{id}            查状态
POST /tasks/{id}/confirm    确认过滤字段 / 拓展用例（人工闸门）
POST /tasks/{id}/resume     断点续跑
GET  /tasks/{id}/report     取报告
```

`POST /tasks` 入参：
```json
{
  "mode": "run_only | expand_and_run",
  "target": {"curl_file": "...", "cookie_env": "QA_COOKIE", "assistant_ref": null},
  "source": {"curl_file": "...", "cookie_env": "K3_COOKIE", "adapter": "k3cloud.json"},
  "cases": {"format": "json", "path": "...", "inline": null},
  "profile": "<profile 名>",
  "expansion": {
    "filter_field_confirmed": false,
    "target_count": 50,
    "truth_fields": [], "templates": [],
    "dedup_threshold": 0.9, "require_review": true
  },
  "execution": {"gap_seconds": 15, "fail_limit": 3, "probe_interval": 60},
  "report": {"include_diff": true, "include_sse_events": true}
}
```

`filter_field_confirmed=false` 时任务只能停在 `WAIT_CONFIRM` —— 必须显式人工确认，不能打印提示就算数。

---

## 5. 任务状态机

```
CREATED → VALIDATING → [EXPANDING] → COLLECTING → SCORING → REPORTING → DONE
              ↓              ↓             ↓
           PAUSED ←──────────┴─────────────┘
              ↓ (resume)
           FAILED (不可续跑) / CANCELLED
```

### 5.1 异常映射（按现有脚本退出码，不自造重试）

| 触发 | 状态 | 处理 |
|---|---|---|
| `BUDGET_EXCEEDED`（exit 4） | PAUSED | **不重试**，额度恢复后 resume |
| `UPSTREAM_UNAVAILABLE` | COLLECTING | 固定 15s 间隔，禁止指数退避 |
| 连续失败 3 次（exit 3） | COLLECTING | watchdog 固定 60s 探活，恢复续跑 |
| 会话失效 / 空结果 | PAUSED | 已知对象二次确认，重贴 cURL |
| 过滤字段未确认 | WAIT_CONFIRM | 列出字段让人工确认 |
| 分段命中上限 / 合计不符 | FAILED | 带 manifest 告警停止，不静默出数 |
| 评分缺失或维度分越界 | FAILED | 不产报告，避免"看起来完整"的错报告 |
| 常规 HTTP 500 | COLLECTING | 单题记 FAIL，用 `--failed` 补跑（实测补跑 OK） |

### 5.2 硬约束

- `progress` 必须按 task 隔离。现成 `collect.py --failed` 实际不过滤 targets（仍跑全量未完成题），任务化时必须修
- 同一 Cookie 账号加任务级锁，防多任务互挤额度
- `task_id + qid` 幂等，重复提交只补缺失项
- 后台任务被中断时 progress 可能尚未落盘，重跑一律用 `--failed`

---

## 6. 报告设计

### 6.1 binary（已实现）

统计卡（N 用例 / 通过 / 不通过 / 未采集 / 通过率）→ 总体结论 → 判定说明 → 分类锚点导航 → 每类卡片（qid/cat/orig/判定/测试问题/预期要点/判定依据/折叠回答）→ 页脚。

人工复核、重判要显式标记（`<span class=reason>人工实测复核</span>`）。

### 6.2 score（待实现）

复用 skill 的 `inject_details.py`：评分标准表（读 profile）→ 每题五维明细表 → 扣分点维度分布总结 → 干净回答参照。**原文纯加法注入，不重写**。

注意：`extra` 是 `max:0 / min:-10` 的扣分项，校验器按 profile 动态算总分，不能写死"各维相加=100"。

### 6.3 拓展前后差异（待实现）

三张表：`added` / `removed` / `modified`，字段含 qid、题面、真值、分类、类型、变更原因、来源字段。

---

## 7. 实现任务清单（给 CodeBuddy）

### P0 — 让平台完整可用

1. **score 分支**：在 `render_report.py` 实现 `build_score()`，复用 `inject_details.py` 的 `loss_of`/`classify`；加分数结构校验器（各维不超 max、extra 在 [min,0]、按 profile 算总分、issues 非空）。
2. **去掉本机绝对路径与写死值**：`run_collect.py` 的 `SKILL`、`render_report.py` 的 `ROOT` 改为配置文件或环境变量；检查所有代码，不得出现具体用例集名（如 smoke10）、具体题号（如 SM-BR-01）、具体助手名（如 kd-sales-analysis）、具体报告标题——这些全部来自入参或用例集。第 3 节 JSON 里的尖括号占位符就是通用契约，反例见第 3.1 节末尾说明。
3. **task 冻结 profile sha256**：创建任务时写入 `profile_sha256`，渲染时校验一致性，不一致报警。
4. **修 `collect.py --failed` 语义**或在新引擎里实现真正的"只补未完成题"。
5. **重判工具**：把 `sync_results.py` 扩展成支持"基于当前答案逐题重判"的辅助脚本（输出待判清单，判读者填 verdict/reason）。

### P1 — 自动化与拓展

6. **模型接入判定**：固定 system prompt（读 profile.principle）+ 固定 JSON schema + 结果校验器；`temperature=0`，记录模型版本到 task。锚题校准集。
7. **取数拓展生成器**：`expand_cases.py` / `build_truth.py` / `dedup_cases.py` / `review_gate.py`。模板 × 数据行 → 用例实例；模板库是配置不是代码；`filter_field` 写进模板强制人工确认；模型只做问法润色，字段值必须来自 `data.json` 并逐字段溯源回查。
8. **前端原型接后端**：把 `prototype/index.html` 的 seed 数据改为 fetch `GET /tasks`，五个视图接真实接口。

### P2 — 服务化

9. HTTP 服务 + 任务队列 + 状态机持久化（先 SQLite）。
10. 跨轮次回归基线、SSE 事件存证、账号级配额锁。

---

## 8. 已知坑（必读，逐条对应真实事故）

1. **无 pyyaml**：profile 必须 yaml+json 双版；渲染器已做回退，别改成只读 yaml。
2. **判定值中文 vs profile 英文 key**：`results.json` 里是"通过/不通过"，profile 是 `pass/fail/not_collected`，必须建 `label→key` 反查再统计（已修）。
3. **reason 不要再 escape**：原文含 `<br>`，再 esc 会破坏无损校验（已修）。
4. **分组渲染重排题号**：按 category 分组后题号顺序变了，校验用集合不用序列。
5. **summary 字数不要重算**：原报告 summary 的 1918 字 ≠ 去标签的 1890 字，直接沿用原文。
6. **cURL 用 `--url` + `--data-raw` 无 `-X POST`**：必须按 data-raw 存在判 POST，否则识别不到 messages 请求（已修）。
7. **Cookie 用 `-b`**：`curl.txt` 必须剥离，Cookie 从 `QA_COOKIE` 环境变量注入。
8. **本机 cURL 缺 sessions 那条**：`collect.py` 自己会 `POST /sessions`，只需从 messages URL 推 base_url（已修）。
9. **`collect.py` 的 `ORIGIN` 硬编码**为 `https://chatbox.smshj.com`，换站点必须改，否则 streamUrl 相对路径解析错。
10. **SSE 必须逐行读**：一次性 `read()` 遇 ping 心跳会阻塞；错误识别看事件名/type/code 三处；`BUDGET_EXCEEDED` 立即停不重试。
11. **理解式评分**：先读题面定范围，只评题面问到的；答了没问的不算缺陷，只有无依据补充才扣。机械评分已被证伪（曾把序号当编造数字、90+ 题错扣到 64–75）。
12. **问法真实感**：拓展生成的题面不能塞内部术语/公式（如"按物料看""金额÷订单数"）。
13. **一条 issue 可归多个维度**：不要 used 去重。扣分额客观（满分−得分），维度归属是语义映射。

---

## 9. 验收清单

- [ ] 用 smoke10 数据跑通 `render_report.py` 的 score 分支，五维明细表与原报告一致
- [ ] 换一个 profile 不脚本改动即可出对应报告
- [ ] 老任务在 profile 更新后仍能按旧 sha256 复现报告
- [ ] `POST /tasks` 两种 mode 都能创建任务，`filter_field_confirmed=false` 时停在 WAIT_CONFIRM
- [ ] `BUDGET_EXCEEDED` 不重试、HTTP 500 可补跑
- [ ] 同一 Cookie 下多任务不互挤额度
- [ ] 报告里人工复核/重判标记可见，拓展 diff 三表齐全
