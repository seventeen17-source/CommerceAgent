# Data Model: Agent Eval Context & Metering

本文描述本 feature 新增或语义扩展的实体。既有 `AgentRun` / `ToolExecution` / commerce 权威表仍以 `specs/002-commerce-after-sales-agent/data-model.md` 为准；这里只写增量。

## 1. ConversationTurn

一次 Run 内有序的对话单元。

| 字段 | 含义 | 约束 |
|---|---|---|
| `index` | 从 0 起的顺序 | 单调递增 |
| `role` | `USER` / `AGENT` / `SYSTEM_NOTE` | `SYSTEM_NOTE` 仅用于确定性裁剪提示，不是模型自由文本 |
| `text` | 该轮可见自然语言 | 可被压缩策略 trim / 摘要；超长在写入前拒绝 |
| `created_at` | 进入状态的时间 | 可选；若缺省按 index 排序 |

关系：属于一个 `AgentState` / Run checkpoint。压缩可以改写较早 `USER`/`AGENT` 的 `text` 或替换为短摘要，但不得删除“最近 K 轮”策略要求保留的轮次。

## 2. Structured Decision Facts（逻辑实体，非聊天）

路由与安全依赖的已验证快照。实现上继续落在既有 `AgentState` 字段，而不是塞进 turn 文本：

- `principal`
- `intent`（每轮用户输入后可更新）
- `candidate_order_ids` / `resolved_order_id` / `clue_matched_nothing`
- `evidence[]`
- `eligibility` / `approval`
- `write` / `write_intent` / `verification`
- `tool_history`（紧凑机制摘要）

**不变量**：这些字段不得经“模型摘要”重写。压缩若需要把事实带进 prompt，只能做确定性投影（字段白名单序列化）。

## 3. LLM call（既有 `agent.llm_calls`，V010–V019）

一次模型调用的可持久化计量。本 feature **沿用**既有表与 `app/llm/usage.py` 的 `LlmUsage`，不另建 `ModelCallRecord`。

| 字段 | 含义 | 约束 |
|---|---|---|
| `run_id` | 所属 Run | 必填；随 Run 级联删除 |
| `purpose` | `REQUEST_UNDERSTANDING` / `EVIDENCE_ROUTING` | 库内 CHECK 封闭；压缩若引入摘要调用，新增值须迁移 + 同批改代码 |
| `model_name` / `provider_response_id` / `system_fingerprint` | 调用身份 | 后两者可空 |
| `prompt_tokens` / `completion_tokens` | provider 报告的用量 | 成对出现或成对为空；空 ≠ 0，由 `usage_source = UNAVAILABLE` 标明 |
| `latency_ms` / `attempts` | 墙钟耗时 / 传输尝试次数 | `attempts > 1` 表示发生过重试 |
| `transport_error` / `http_status` / `parse_error` | 失败原因 | 失败调用同样落行 |
| `request_sha256` / `request_chars` / `request_utf8_bytes` | 输入侧指纹 | 不存 prompt 原文 |
| `system_prompt_sha256` / `user_prompt_chars` | 输入的形状：用的是哪一版系统提示词、用户侧内容多长 | 只有哈希与计数，不含用户文字；失败调用同样记录 |
| `turns_shown` / `turns_omitted` | 这次给模型看了几轮、因压缩省略了最早几轮 | 成对出现或成对为空；只有 `REQUEST_UNDERSTANDING` 有值 |
| `raw_content` / `content_chars` / `content_truncated` | 输出侧证据（截断） | — |
| `step_index` | 调用发生在 run 的第几步，与 `agent.tool_executions.step_index` 是同一个计数 | 可空：V019 之前的行、以及没有声明调用点的调用为空，不回填、不猜；不设唯一约束（一步可以有多次模型调用） |
| `created_at` | 写入时间 | 同一步内的先后顺序 |

写入链：`api/runs.py` 把 `RunSession.record_llm_call` 交给 `agent/wiring.py`，两个模型适配器经 `on_usage` 回调各自绑定 `purpose`；适配器不知道 `run_id`。步骤与轮数由调用模型的节点用 `llm_call_site(...)`（`app/llm/usage.py`）声明，`RunSession` 落库时读取；提示词哈希与字符数由模型客户端盖在每次上报上。

时间线：视图 `agent.v_run_timeline` 把一个 run 的模型调用与工具调用并在一起（`step_index`、`kind` = `MODEL` / `TOOL`、`name`、`outcome`、`latency_ms`、`created_at`），按 `step_index NULLS LAST, created_at` 排序即为执行顺序。

Run 级汇总：**只从视图 `agent.v_run_cost` 派生**（`llm_calls`、`prompt_tokens`、`completion_tokens`、`unknown_usage_calls` 等）。`agent.agent_runs.input_tokens` / `output_tokens` 两列不被任何生产代码写入（只有 2026-09-17 的 8 行种子数据非 0），不是计量事实来源。

## 4. CompressionBudget

| 字段 | 含义 |
|---|---|
| `max_context_tokens` | 触发压缩的预算 |
| `keep_recent_turns` | 必须原样保留的最近用户轮次数 |
| `tool_payload_mode` | `FULL` / `PROJECTED` / `OMIT` |
| `summarize_trimmed_user_text` | 是否对已 trim 的用户自然语言调用摘要模型 |

失败模式：摘要失败或投影后事实不足 → 澄清或 `SAFE_STOP`，不得编造订单/金额。

行为契约与三层纪律（机密禁入 / 决策无关裁剪 / 结构化事实只投影不重写）见 `contracts/compression-policy.md`。`CompressionPolicy.compress` 不得用模型输出写回 §2 的 Structured Decision Facts。

## 5. EvalCase

版本化评测用例（数据集文件中的一条）。

| 字段 | 含义 |
|---|---|
| `caseId` / `scenarioId` | 稳定标识 |
| `fixture` | 世界模板 + 可选实例化参数 |
| `turns` | 有序用户输入；第一轮对应 `POST /runs`，后续对应 `/input` |
| `repeat` | 重复次数，默认 1 |
| `expect` | 业务状态与机制断言（延续 002 的 scorer 形状） |
| `datasetVersion` | 与 fixture 重置版本对齐 |

## 6. EvalAttemptResult

一次执行结果。

| 字段 | 含义 |
|---|---|
| `caseId` / `attempt` | 用例与第几次 |
| `kind` | `pass` / `fail` / `infrastructure` |
| `runId` | Agent Run |
| `scores` / `reasons` | 判分明细 |
| `tokenTotals` | 可选；来自 `agent.v_run_cost`（Agent 主链）或 `agent.eval_calls`（直连分类器的评测调用） |
| `externalTraceId` | 可选 |

两个结果集的逐用例 diff：`newly_passed` / `newly_failed` / `still_failing` / `flaky`。

## 7. Intent 词汇（本 feature）

`REFUND_REQUEST` | `RETURN_REQUEST` | `LOGISTICS_INQUIRY` | `ORDER_INQUIRY` | `AFTER_SALES_INQUIRY` | `UNKNOWN`

查询类意图不得授权资金写工具；中途改为查询类时，不得完成新意图不再授权的资金写。

## 8. 状态迁移（对话）

```text
CREATE_RUN (turn0)
  → RUNNING …
  → WAITING_USER
       → /input (turnN) → 重新 UNDERSTAND → …
  → terminal (COMPLETED|ESCALATED|FAILED|SAFE_STOP)
       → 本阶段不再接收同 Run 聊天；新消息开新 Run
```
