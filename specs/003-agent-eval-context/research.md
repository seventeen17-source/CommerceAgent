# Research: Agent Eval Context & Metering

本文固化 `003-agent-eval-context` 的技术取舍。目标是回答“为什么这样接”，不是堆名词。

## 决策 1 — 计量必须改自写 LLM client，不能只靠 Langfuse LangChain Callback

**决定**：在 `OpenAICompatibleJsonClient.complete_json` 解析 provider 响应里的 `usage`（或等价字段），返回结构化 usage；由 Agent 运行时写入 Model Call Record，并累加到 `agent_runs.input_tokens` / `output_tokens`。Langfuse 作为可选外挂 UI：用 SDK 对同一次调用打 generation，或后置关联 `trace_id`。

**原因**：CommerceAgent 的模型调用走自写 httpx 客户端，不经过 LangChain ChatModel。Langfuse 官方 LangGraph/LangChain `CallbackHandler` 只能看见经 LangChain 回调面发出的调用；挂上它而客户端仍直连 HTTP，会得到“图跑了但 generation 为空”的假可观测。

**Alternatives considered**:
- 把理解/路由改成 LangChain ChatModel 再吃 Callback：改动面大，且与现有 JSON-mode 窄接口冲突。
- 只写 Langfuse、不写库：外部 UI 挂了就丢对比数字，违反 Constitution V。
- 继续只靠 `tool_executions`：看不到模型当时的输入输出与 token，压不了压缩验收。

## 决策 2 — Trace 本体不自建；库内只留评测对比所需最小计量

**决定**：详细层级 span/generation 交给 Langfuse（或日后 OTel）；PostgreSQL 持久化 Run 级 token 汇总 + 每调用脱敏摘要/usage/latency/`langfuse_trace_id`（可空）。评测对比命令以库内字段与结果文件为准。

**原因**：三个月内自建第二套 trace 存储是常见坑；但简历/回归数字不能绑死外部 UI 可用性。

**Alternatives considered**:
- 只依赖 Langfuse API 拉数做回归：本地/CI 脆弱。
- 把完整 prompt 明文进 `agent.*`：密钥与用户原文风险高；摘要 + 结构化事实已够归因。

## 决策 3 — 评测入口用 Inspect AI；权威判分仍是自研 business_state

**决定**：用 Inspect 的 `Task` / `Dataset`/`Sample` / `Solver` / `Scorer` 组织跑批、重复与日志；Solver 内调用 CommerceAgent（HTTP：fixture reset → `POST /runs` → 必要时 `/input`）；Scorer 调用现有 `score_business_state` 与机制断言。不重写并发调度当卖点。接入面冻结在 `contracts/eval-adapter.md`（`AgentUnderTest` / `FixtureEnv` / `BusinessStateScorer` / `AttemptResult`）。

**原因**：用户要可复用工具；Inspect 的抽象已经覆盖数据集、solver、scorer、日志。CommerceAgent 的差异化在“权威状态 oracle + 故障注入 + 机制断言”，应保留在 Scorer/适配层。

**Alternatives considered**:
- 继续扩 `eval/runner.py`：快，但并发/重复/日志/对比都要自造，面试像补丁堆。
- 完全自写 asyncio harness：能讲并发，但与“用成熟工具”目标冲突，且延期独立仓库后会重复劳动。
- DeepEval / promptfoo / Ragas 当主入口：偏指标库与 RAG/生成质量，不契合“最终 DB 状态”主 oracle。

## 决策 4 — Fixture 先做“用例实例隔离”，并行是第二步

**决定**：每个 Eval Attempt 使用实例化的用户/订单（或带 attempt 后缀的资源 id），reset 只清理该实例相关行；全局 `after_sales_rules` 改为按 case 命名空间或版本化插入/删除，禁止“删光全表规则”成为并行默认。第一阶段验收以串行大规模为准；抢锁冲突仍算 infrastructure failure。

**原因**：当前 `FixtureLoader.reset` 整表删审计/审批/工单/规则，且订单 id 固定——这是扩样本与并发的硬顶。先隔离才能安全加量；先开 Inspect 并发而不隔离，只会制造假失败。

**Alternatives considered**:
- DB schema per attempt：重，超过本阶段。
- 单例世界 + 文件级锁串行到 40 条：能扩样本，但教不会隔离，也堵死后续并发对比。

## 决策 5 — 上下文双轨：ConversationTurn（可压缩）与 Structured Decision Facts（不可交给摘要改写）

**决定**：`AgentState` 增加有序 `turns`；`user_request` 可保留为“最新用户文本”或派生视图，但权威路由以 turns + 结构化快照为准。每轮用户输入触发重新理解意图。压缩只作用于 turns/工具原文；`eligibility` / `approval` / `write` / `verification` / `resolved_order_id` / `principal` 等结构化事实原样保留，绝不经模型摘要“重写”。完整可测规则见 `contracts/compression-policy.md`。

**原因**：用户拍板的三层纪律：
- **机密**：凭据、token、`Authorization` → **禁止**进摘要与明文计量摘要。
- **决策无关**：冗长工具 JSON → **确定性裁剪**，通常不必调用摘要模型。
- **已验证结构化事实**：eligibility / approval / write / verification / `resolved_order_id` → **不得经模型重写**，只能确定性投影。

**Alternatives considered**:
- 继续单字符串 + `[follow-up]` 拼接：无法做二次意图与压缩对象。
- 把整个 `AgentState` JSON 丢给 summarizer：会把权威事实变成概率文本。

## 决策 6 — 压缩采用“先裁剪、后摘要”，流水线顺序固定

**决定**（与 `compression-policy.md` §3 一致）：
1. `redact_secrets`（层 A）
2. `project_tool_payloads`（层 B，确定性）
3. `trim_old_turns`（保留最近 K 轮自然语言；层 C 字段不动）
4. 可选 `summarize`（只吃已 trim 的用户自然语言 + 投影只读上下文）

失败 → 澄清或 `SAFE_STOP`；禁止用摘要覆盖 C 层字段或编造订单/金额。

**原因**：裁剪可单测、无幻觉；摘要有幻觉风险。先证明 trim 能降 token，再引入摘要。

**Alternatives considered**:
- 只上 LangMem `SummarizationNode`：依赖 LangChain message 栈，与当前 JSON 窄客户端不完全同构；可作参考实现，不作第一依赖。
- 滑动窗口只留最后 1 轮：多轮澄清会丢线索。

## 决策 7 — 意图扩展集合固定为五类

**决定**：`REFUND_REQUEST`、`RETURN_REQUEST`、`LOGISTICS_INQUIRY`、`ORDER_INQUIRY`、`UNKNOWN`。取消订单等无权威 API 的意图不做。查询类路径禁止资金写工具。

**原因**：Java 侧已有 order/logistics/return/refund 能力；扩展意图是编排与理解问题，不是新业务系统。

## 决策 8 — LLM Judge 本阶段不做资金/资格裁判

**决定**：若后续加 Judge，只用于“回复是否误导”等规则难写点，且必须先人工校准。本 feature 成功标准不依赖 Judge 分数。

**原因**：Constitution V；未校准 Judge 不能进简历。

## 决策 9 — 与 002 / 归档 UX 003 的关系

**决定**：本目录 `specs/003-agent-eval-context` 是新的 Agent Infra 特性。归档分支 `feat/ui-experience-layer` 上的 UX `specs/003` 不继承。002 的业务权威与 Run API 继续有效；本 feature 对 agent-api 的语义变更按仓库 §10 升版。

## Open items for implementation (not blockers for plan)

- Provider 若为非 OpenAI 形状，usage 字段映射表在 P1 任务里钉死并加测试。
- Inspect 具体依赖版本在首次接入任务锁定到 `uv`/`pyproject` 可复现版本。
- Langfuse 自托管是可选；P1 验收以库内计量为准。
