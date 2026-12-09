# Feature Specification: Agent Eval Context & Metering

**Feature Branch**: `feat/agent-eval-context`

**Created**: 2026-11-30

**Status**: Draft

**Input**: User description: "把已有售后 Agent 的评测与上下文能力做成可规模化闭环：补 LLM 计量与可观测、夹具隔离与可复用评测接入、多轮对话与扩展意图、上下文压缩，以及一次失败归因→修改→回归。留在 CommerceAgent（`specs/003`）；评测接入复用成熟 harness；意图先扩退货/查物流/查订单；机密与无关字段不得进入模型摘要。"

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 看清一次 Run 花了什么、模型看到了什么 (Priority: P1)

作为评测与排障的开发者，我需要在一次售后 Agent Run 结束后，看到每一次模型调用的输入摘要、输出摘要、耗时与 token 用量，并能把同一次 Run 的工具调用与状态迁移对齐成一条因果链。没有这些，我无法证明后续“压缩省了 token”或解释一次失败时模型当时看见了什么。

**Why this priority**: 计量与可观测是后续所有对比、压缩验收和失败归因的前提；现状只有工具层记录，模型调用与 token 列未真正写入。

**Independent Test**: 跑一条已知成功的退款用例，只凭 Run 的观测记录复述：调用了几次模型、各花了多少 token、中间调用了哪些工具、最终业务状态是什么；不打开应用源码。

**Acceptance Scenarios**:

1. **Given** 一次已完成的售后 Run，**When** 打开该 Run 的观测记录，**Then** 每一段模型调用都能看到输入摘要、输出摘要、耗时与 token，且与该 Run 的工具调用、状态迁移可按时间对齐。
2. **Given** 一次因依赖故障而安全停止的 Run，**When** 只查看观测记录，**Then** 能指出第一个出错步骤，并说明之后为何没有继续写资金。
3. **Given** 同一条用例连续跑两次，**When** 比较两次的 token 汇总，**Then** 用量差异可解释（模型抖动或路径差异），而不是“字段为空/未记录”。

---

### User Story 2 - 同一套评测能扩样本、可重复、可对比 (Priority: P2)

作为评测作者，我需要把现有“重置世界 → 跑 Agent → 按权威业务状态判分”的思路接到可复用的评测入口上：用例可声明多轮输入、可对同一用例重复跑、结果落成可对比的产物，并且不同用例实例互不清空对方的业务世界。这样样本从个位数扩到数十条才有统计意义。

**Why this priority**: 没有可规模化的评测网，重写上下文等于盲改；夹具当前会整表清理且订单身份固定，无法支持并行与大量变体。

**Independent Test**: 准备至少两组业务世界不同的用例，串行各跑 3 次，得到通过率与不稳定用例清单；确认一组的重置不会让另一组读到错误基线。

**Acceptance Scenarios**:

1. **Given** 两个需要不同订单状态的用例，**When** 先后重置并执行，**Then** 各自只看到自己的业务基线，不会因为对方的重置而丢规则、丢订单或串读审批/工单。
2. **Given** 一条用例配置“重复 3 次”，**When** 评测跑完，**Then** 产物里能看到 3 次各自的终态与判分，而不是只保留最后一次。
3. **Given** 一条需要用户补充信息的多轮用例，**When** 按用例声明的轮次依次提交，**Then** 判分仍以权威业务状态为准，并额外断言“澄清完成前不得写入资金类结果”。
4. **Given** 一次基础设施不可用（重置入口不存在或数据库不可达），**When** 跑评测，**Then** 该结果被标成基础设施失败，不得计入模型通过率。

---

### User Story 3 - 多轮对话里能改意图并继续正确路由 (Priority: P3)

作为顾客，我可以在同一次售后会话中先问订单或物流，再明确要求退货或退款；Agent 必须按最新意图重新理解，而不是把整段拼接文本当成一次性分类结果锁死。支持的意图在本阶段限定为：退款、退货、查物流、查订单，以及无法识别时的澄清。

**Why this priority**: 当前状态只有单个请求字符串、意图仅退款/未知；不先有真实会增长的对话上下文，压缩没有对象，扩展评测也测不到二次意图。

**Independent Test**: 构造“先查物流 → 再要求退货”的会话，确认第二轮后走退货路径且第一轮没有资金写入；再构造“中途把退款改成只查订单”的会话，确认不会继续退款写入。

**Acceptance Scenarios**:

1. **Given** 顾客第一轮只问物流停滞情况，**When** Agent 处理完第一轮，**Then** 返回物流相关已验证事实，且权威侧没有新增退款/退货写入。
2. **Given** 同一会话第二轮明确要求退货，**When** Agent 继续处理，**Then** 按退货路径推进（或按业务规则转澄清/审批/拒绝），且不得误走“直接退款”写入。
3. **Given** 顾客先表达退款、在等待补充信息后又改成只查订单，**When** 提交新输入，**Then** Agent 以最新意图为准，不完成退款写入。
4. **Given** 顾客表述无法归入支持意图，**When** Agent 响应，**Then** 进入澄清或安全停止，不猜测资金动作。

---

### User Story 4 - 对话变长时压缩上下文且不丢权威事实 (Priority: P4)

作为系统维护者，当会话上下文接近预算时，系统可以压缩较早轮次，把送给模型的内容控制在预算内，但压缩后的上下文仍须保留路由与安全所需的结构化事实，顾客在较早轮次里给出的订单线索不得因此丢失；机密字段与对决策无用的冗余内容不得交给模型做摘要。节省多少 token 以实测为准，不作为承诺。

**Why this priority**: 这是“能跑多轮”之后的成本与稳定性能力；没有 P1 的计量就无法证明压缩有效，没有 P3 的对话模型就没有可压对象。

**Independent Test**: 用同一条长对话用例，分别在“不压缩”与“压缩”配置下各跑可重复次数，比较业务通过率与 token 总量；抽查压缩后的上下文，确认未出现凭据、原始审批断言等禁入内容。

**Acceptance Scenarios**:

1. **Given** 一条超过上下文预算的多轮会话，**When** 触发压缩后再继续，**Then** Agent 仍能基于保留的结构化事实完成正确路由，业务判分不因压缩单独失败。
2. **Given** 压缩前后的可比运行产物，**When** 逐次对比模型调用的输入 token，**Then** 有轮次被省略的那几次调用低于未压缩时的同一次调用，且差异来自较早轮次被摘要/裁剪，而不是漏记计量；整个 Run 的合计按实测报告，不设最低节省比例。
3. **Given** 任意一次压缩，**When** 检查送入模型摘要的内容，**Then** 不含凭据、原始令牌、未经验证的资金成功断言，也不含与当前决策无关的冗长工具原文。

---

### User Story 5 - 用失败归因驱动一次可证明的改进 (Priority: P5)

作为 Agent 开发者，我从一批失败用例中按“第一个出错步骤”分类，只改一处（提示、路由规则或工具边界），再跑回归集，证明目标类失败下降且未打坏既有通过用例。

**Why this priority**: 这是评测的价值闭环；放在计量、可规模化评测与上下文能力之后，才有足够失败样本和对比基线。

**Independent Test**: 提交一份改进记录：失败分类表、改动说明、改前/改后同一数据集的逐用例差异（新过、新挂、仍挂、不稳定）。

**Acceptance Scenarios**:

1. **Given** 至少 10 条失败记录，**When** 完成归因，**Then** 每条都有“第一个出错步骤 + 类别 + 证据引用”。
2. **Given** 针对一类失败的单点修改，**When** 跑同一回归集，**Then** 该类失败数量下降，且改前已通过的用例没有无解释的新失败。

---

### Edge Cases

- 重置入口不可用、鉴权失败或抢锁冲突时，评测必须记为基础设施失败，不得记为 Agent 失败。
- 多轮拼接后的用户文本超过允许长度时，必须明确拒绝，不得静默截断。
- 写结果未知（超时）时，压缩与重试都不得把“未知”说成“失败”或“成功”。
- 压缩后若结构化事实不足以下一跳决策，必须澄清或安全停止，不得靠模型补造订单归属或金额。
- 顾客在终态 Run 上继续发消息：本阶段不支持跨终态续聊；需开启新 Run（可在假设中写明）。
- 意图扩展不包含“取消订单”等尚无权威接口支撑的动作。

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST record, for every model call in a Run, a redacted input summary, output summary, latency, and token usage, correlated to that Run’s timeline.
- **FR-002**: System MUST expose enough observability that a reviewer can reconstruct the causal chain of a failed Run without reading source code.
- **FR-003**: Evaluation MUST continue to grade primarily by authoritative business state (refunds, returns, approvals, support tickets) and mechanism assertions; model judging MUST NOT be the oracle for money or authorization outcomes.
- **FR-004**: Evaluation MUST distinguish infrastructure failures from Agent failures in both human-readable and machine-aggregated results.
- **FR-005**: Evaluation fixtures MUST isolate case instances so one case’s reset cannot corrupt another case’s baseline business world.
- **FR-006**: Evaluation MUST support repeating a case N times and persisting per-attempt results for stability analysis.
- **FR-007**: Evaluation MUST support multi-turn cases that submit follow-up user inputs while a Run is waiting for the user.
- **FR-008**: Agent MUST maintain conversation context as ordered turns within one Run, not only a single opaque request string.
- **FR-009**: On each user turn, Agent MUST re-understand intent from the latest user message in light of retained structured state.
- **FR-010**: Supported intents for this feature MUST include refund request, return request, logistics inquiry, order inquiry, and unknown/clarify; cancel-order and other actions lacking authoritative APIs are out of scope.
- **FR-011**: Mid-conversation intent change MUST take effect on the next decision boundary without completing a funds write that the new intent no longer authorizes.
- **FR-012**: When context exceeds a configured budget, System MUST be able to compress older turns while retaining structured decision-critical facts already verified by the backend.
- **FR-013**: Content sent to a model for summarization MUST exclude secrets/credentials and MUST exclude fields that are irrelevant to routing or safety decisions; success claims about money MUST remain derived from verification, never from summary text.
- **FR-014**: Compression effectiveness MUST be demonstrable by comparing token usage and business pass outcomes on the same dataset with compression on vs off.
- **FR-015**: System MUST provide a regression comparison between two evaluation result sets at per-case granularity (newly passed, newly failed, still failing, flaky).
- **FR-016**: This feature’s work lives inside CommerceAgent; a fully agent-agnostic standalone harness repository is explicitly deferred.

### Key Entities

- **Conversation Turn**: One user or agent-visible exchange unit inside a Run; ordered; may trigger re-understanding.
- **Model Call Record**: One LLM invocation’s redacted summaries, latency, and token usage, linked to a Run.
- **Structured Decision Facts**: Backend-verified snapshots used for routing (order identity, eligibility, approval binding, write/verification outcomes); not free-form chat.
- **Eval Case**: Versioned scenario with fixture identity, user turns, expectations on business state and mechanisms, optional repeat count.
- **Eval Attempt Result**: One execution of one case, including terminal status, scores, infra-vs-agent classification, and links to Run/observability ids.
- **Compression Budget**: Threshold and policy describing when older turns may be summarized/trimmed and what must be retained.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For 100% of sampled completed Runs in the metering acceptance set, a reviewer can state model-call count and total tokens from stored records alone (no empty/missing usage on successful calls).
- **SC-002**: Dev evaluation set grows from today’s single-digit live cases to at least 40 distinct cases spanning refund, return, logistics inquiry, order inquiry, clarification, and at least one fault-injection safety path.
- **SC-003**: Every case in the stability subset is executed at least 3 times; the report lists flaky cases separately from hard failures.
- **SC-004**: At least 5 multi-turn cases demonstrate mid-conversation intent change or clarify-then-continue without unauthorized funds writes.
- **SC-005**: On the long-context comparison set, turning compression on does not lower the business-state pass rate (no drop in previously stable passes), and every case whose order or product clue sits only in an omitted turn still resolves to the same order. Token usage with compression on and off is reported as measured; no minimum saving is required. (Revised 2026-12-02, see Clarifications.)
- **SC-006**: One documented improvement cycle shows a target failure class reduced after a single change, with a per-case regression diff attached.

## Clarifications

### Session 2026-12-02

- Q: SC-005 原文要求“压缩开启后平均 token 至少低 30%”，实测对比达不到，这条标准怎么处理？ → A（用户决定）：改指标。成功标准改为“开启压缩不降低通过率，且线索在被省略轮次里的用例仍落到同一单”，token 节省按实测报告、不设下限。理由：送给理解模型的输入里固定的系统提示词占绝大部分，可裁剪的顾客旧轮次只占一小块，30% 这个数是在量过输入构成之前定的；压缩在本项目里要保证的是长对话里线索不丢，不是省钱。实测数字与分析见 `docs/devlog/2026-12-02.md`。
- Q: Assumptions 里写的“评测复用 Inspect AI”还接不接？ → A（用户确认）：本阶段不接。重复跑、多轮、基础设施失败分桶、逐用例对比已由仓库自己的 runner 与门禁提供；Inspect 最有价值的并发调度在评测共用一个数据库世界时用不上。接入面（`contracts/eval-adapter.md`）保留；评测能真正并发或要评测第二个 Agent 时重新评估。依据见 `research.md` 决策 3 的修订。
- Q（同日晚，推翻上一条）: 有成熟框架为什么不用，非要自己写？ → A（用户决定）：接。做一层薄适配作为第二个评测入口：用例、重置、驱动、判分仍是现有那一套，Inspect 负责组织跑批、日志与汇总；token 用 Agent 自己的计量报给它；模型打分以后可以加，但只作辅助分，不判业务结果。现有 runner、门禁与基线不迁移。依据与未做项见 `research.md` 决策 3 的再修订。

## Assumptions

- Existing CommerceAgent authority boundary remains unchanged: Java owns identity, eligibility, amounts, approvals, idempotency, and write success; the Agent orchestrates and must not become the oracle.
- Existing tool-level execution records remain; this feature adds model-call metering and richer correlation rather than replacing business-state scoring.
- Evaluation will reuse an established open evaluation harness (Inspect AI selected) via an adapter around CommerceAgent’s reset/run/score flow; a from-scratch concurrent runner is not a goal of this feature. (Revised 2026-12-02, see Clarifications: the adapter is not built in this phase; the repository's own runner and gate are the evaluation entry, and the adapter interfaces are kept as the seam.) (Revised again the same evening, replacing the previous note: a thin adapter is built as a second entry; the repository's own runner and gate stay.)
- Observability may use a self-hostable trace backend for timelines, but the product still persists the minimum metering fields needed for offline eval comparison even if the external UI is down.
- Intent expansion reuses existing order/logistics/return/refund read or write capabilities; no new cancel-order API.
- Terminal Runs are not resumed as chat; a new customer message after terminal completion starts a new Run in this phase.
- The historical UX-only `specs/003` material on archived branch `feat/ui-experience-layer` is not this feature; this directory `specs/003-agent-eval-context` is the Agent Infra / Eval Context feature.
- Standalone multi-project eval SaaS, Multi-Agent grading, and LLM-as-judge as money oracle remain out of scope.
- Dataset expansion may include paraphrases and adversarial phrasings, but every case still needs a deterministic fixture world and business-state expectation.
