# Contract Notes: Metering & Conversation Turns

本文是设计契约说明，不是已发布 OpenAPI 的替代品。落地改 `specs/002-commerce-after-sales-agent/contracts/agent-api.openapi.yaml` 时，按仓库 AGENTS.md §10 判断升版。

## 1. Model metering（Agent 内部 + 可选对外）

### 必须持久化（库内）

每次成功的模型调用至少写入：

- `runId`
- `purpose`
- `inputSummary` / `outputSummary`（脱敏）
- `inputTokens` / `outputTokens`
- `latencyMs`
- `modelName`

Run 投影列 `input_tokens` / `output_tokens` 必须在调用成功后累加；验收时不允许“调用成功但两列仍为 0”。

### 可选关联

- `externalTraceId`：Langfuse trace / generation id

### 明确不保证

- 不对外承诺完整 prompt 原文可读
- 不把 provider 原始 Authorization 写入任何持久化层

## 2. Conversation turns（AgentState / checkpoint）

`AgentState` 增加有序 `turns`（见 `data-model.md`）。

对外 Run 视图：

- 可不暴露完整 turns（与现有不暴露 `state_json` 的口径一致）
- 若产品调试需要，单独只读调试面再议；本 feature 默认评测与排障读 checkpoint / 观测记录

`/input` 行为变更：

- 仍仅在 `WAITING_USER` 接受
- 追加为新的 `USER` turn，并触发重新理解
- 超长拒绝（422），禁止静默截断
- 不再把“唯一真相”只放在拼接后的单字符串里；`user_request` 若保留，语义降为“最新用户文本”或派生视图

## 3. Intent 枚举扩展（语义变更 → 升版）

新增：`RETURN_REQUEST`、`LOGISTICS_INQUIRY`、`ORDER_INQUIRY`。

若契约/错误码/澄清 kind 因查询路径变化而增枚举，同步升 `agent-api` patch；破坏性收窄另议。

## 4. 中途改意图

规则（可测）：

1. 以最新用户 turn 的理解结果更新 `intent`
2. 若新意图为查询类或 `UNKNOWN`，不得再发起资金写 Tool
3. 若已存在 `write_intent` 且写结果未知，仍走既有未知写恢复，不得用新意图“假装没发过”
