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

## 3. ModelCallRecord

一次 LLM 调用的可持久化计量。

| 字段 | 含义 | 约束 |
|---|---|---|
| `run_id` | 所属 Run | 必填 |
| `step_index` | 与图步进对齐的序号 | ≥0 |
| `purpose` | 如 `UNDERSTAND` / `EVIDENCE_ROUTE` / `COMPRESS` | 有限词汇，便于聚合 |
| `input_summary` | 脱敏后的输入摘要 | 禁止凭据；可截断 |
| `output_summary` | 脱敏后的输出摘要 | 禁止凭据；可截断 |
| `input_tokens` / `output_tokens` | provider 报告的用量 | 成功调用必须非空；失败可空但要有错误码 |
| `latency_ms` | 调用耗时 | ≥0 |
| `model_name` | 实际模型名 | 与 run 配置可对照 |
| `external_trace_id` | Langfuse/OTel 关联 id | 可空 |

关系：多对一挂到 `AgentRun`。Run 行上的 `input_tokens` / `output_tokens` 是各次调用的累加投影。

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
| `tokenTotals` | 可选；来自 ModelCallRecord 汇总 |
| `externalTraceId` | 可选 |

两个结果集的逐用例 diff：`newly_passed` / `newly_failed` / `still_failing` / `flaky`。

## 7. Intent 词汇（本 feature）

`REFUND_REQUEST` | `RETURN_REQUEST` | `LOGISTICS_INQUIRY` | `ORDER_INQUIRY` | `UNKNOWN`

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
