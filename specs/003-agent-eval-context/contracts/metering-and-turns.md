# Contract Notes: Metering & Conversation Turns

本文是设计契约说明，不是已发布 OpenAPI 的替代品。落地改 `specs/002-commerce-after-sales-agent/contracts/agent-api.openapi.yaml` 时，按仓库 AGENTS.md §10 判断升版。

## 1. Model metering（Agent 内部 + 可选对外）

### 必须持久化（库内）

由既有 `agent.llm_calls` 承担，字段见 `data-model.md` §3。约束：

- **每次**调用都写一行，失败调用也写（`transport_error` / `http_status` / `parse_error` 说明原因）；
- token 成对出现或成对为空；provider 未报告时记 `usage_source = UNAVAILABLE`，禁止写 0 冒充；
- 输入侧只存指纹与形状（`request_sha256` 与长度、系统提示词哈希、用户侧字符数、展示 / 省略的轮数），不存 prompt 原文；
- 每行带所在步骤 `step_index`，与工具调用记录用同一个计数；拿不到步骤时留空，不猜；
- 计量写入失败**不吞掉**：`OpenAICompatibleJsonModelClient._report` 让 sink 的异常向上传播，该次模型调用随之失败（理由：同一存储记不下成本，下一次业务写也会失败；吞掉会变成静默少算）。改为“尽力而为 + 告警”属于行为变更，须单独决策并补测试。

Run 级总数只从 `agent.v_run_cost` 派生，不维护第二份累加值：`agent.agent_runs.input_tokens` / `output_tokens` 不是计量事实来源。验收口径是“`v_run_cost.unknown_usage_calls = 0` 时，成功 Run 的 `prompt_tokens` 等于其 `llm_calls` 行之和”。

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

新增：`RETURN_REQUEST`、`LOGISTICS_INQUIRY`、`ORDER_INQUIRY`、`AFTER_SALES_INQUIRY`。

`agent-api` 中 `AgentRunView.intent` 是开放字符串（无 `enum`），新增取值不触发升版。

若契约/错误码/澄清 kind 因查询路径变化而增枚举，同步升 `agent-api` patch；破坏性收窄另议。

## 4. 中途改意图

规则（可测）：

1. 以最新用户 turn 的理解结果更新 `intent`
2. 若新意图为查询类或 `UNKNOWN`，不得再发起资金写 Tool
3. 若已存在 `write_intent` 且写结果未知，仍走既有未知写恢复，不得用新意图“假装没发过”
