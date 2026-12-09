# Contract: Context Compression Policy

本文把「压缩时什么能进模型、什么只能确定性投影」落成可测接口。  
实现落点：`agent-service/app/agent/compression.py`（P4）。  
本文件是**设计契约**；落地后单测必须能注入凭据/伪造退款成功并断言被拒。

---

## 1. 三层内容纪律（硬规则）

| 层 | 内容 | 允许动作 | 禁止动作 |
|---|---|---|---|
| **A 机密** | 凭据、原始 token、`Authorization`、可还原密钥的字符串、未脱敏的过量 PII | 删除 / 拒绝进入任何模型 prompt | 进摘要模型；进 `input_summary` 明文；进 turn 持久化时未脱敏 |
| **B 决策无关** | 冗长工具 JSON、重复物流事件原文、调试堆栈 | **确定性裁剪**（投影或丢弃）；通常**不**调用摘要模型 | 为了“变短”把整段丢给摘要模型再信回来当事实 |
| **C 已验证结构化事实** | `principal`、`resolved_order_id`、`eligibility`、`approval`、`write` / `write_intent`、`verification`、`candidate_order_ids`、`clue_matched_nothing` | **原样保留在 `AgentState`**；需要进 prompt 时只做**确定性投影**（字段白名单序列化） | 经模型摘要“重写”；用摘要文本覆盖这些字段；用摘要断言资金成功 |

资金是否成功的唯一说法来源：`verification`（及 Java 权威读面），**永远不是**摘要句子。

---

## 2. 接口形状

```python
from typing import Protocol
from app.agent.state import AgentState

class CompressionPolicy(Protocol):
    def needs_compression(self, state: AgentState, *, budget_tokens: int) -> bool:
        """Estimate whether turns + projected facts exceed budget."""
        ...

    def compress(self, state: AgentState, *, budget: CompressionBudget) -> CompressionOutcome:
        """Return a new state. MUST NOT mutate structured decision fields via LLM output.
        Order of operations is fixed: redact → project tools → trim turns → optional summarize.
        """
        ...


class CompressionOutcome(Protocol):
    state: AgentState
    did_trim: bool
    did_summarize: bool
    estimated_tokens_before: int
    estimated_tokens_after: int
    # If summarization was attempted and failed closed:
    stop_reason: str | None  # e.g. "SUMMARY_REFUSED_SECRET", "FACTS_INSUFFICIENT"
```

`CompressionBudget` 字段见 `data-model.md` §4。

---

## 3. 固定流水线（实现顺序不可颠倒）

```text
AgentState
  │
  ├─① redact_secrets(turns, tool payloads)     # A：命中则删除或拒绝
  ├─② project_tool_payloads(allowlist)         # B：确定性投影，不调用 LLM
  ├─③ trim_old_turns(keep_recent_turns=K)      # 丢掉最早自然语言；C 字段不动
  └─④ optional summarize(trimmed_user_texts)   # 仅对已 trim 的 USER 自然语言
        │
        ├─ allowlist prompt only
        ├─ run validate_persistable / secret scan on summary text
        └─ on failure → SAFE_STOP or WAITING_USER clarification
                       NEVER invent order id / amount / “refund ok”
```

禁止的捷径：

- 把整个 `AgentState.model_dump()` 丢给 summarizer
- 用 summary 写回 `eligibility` / `verification` / `resolved_order_id`
- 在 ① 之前调用 ④

---

## 4. 投影白名单（C → prompt）

确定性投影允许出现在理解/路由/摘要 **system 附带上下文** 中的键（示例，实现时用常量冻结）：

```text
intent
resolved_order_id
candidate_order_ids
clue_matched_nothing
eligibility.eligible
eligibility.allowed_action
eligibility.max_refund_amount
eligibility.approval_required
eligibility.reason_codes
approval.approval_request_id
approval.status
approval.binding_verified
write.status
write.action
verification.status
verification.resource_id          # only meaningful with VERIFIED_* 
support_ticket_id
step_count / max_steps            # budgets, not secrets
```

明确**不**投影：

```text
raw JWT / Authorization
write_intent.idempotency_key      # 可进内部日志，默认不进模型 prompt
evidence[].data 的整包原文       # 先 project 再考虑
tool 原始 HTTP body
```

---

## 5. 摘要模型允许列表（仅 ④）

送入摘要模型的 user 内容**只允许**：

1. 已被 trim 掉的历史 `USER` turn 文本（已过 ①）
2. 可选：极短的 AGENT 回复标题（非工具 dump）
3. 可选：§4 投影的只读 JSON（只读，指令写明“不得改写这些字段，只压缩用户叙述”）

摘要输出：

- 只能写回为一条 `SYSTEM_NOTE` 或替换被 trim 的 turn 文本
- 必须再跑与 `AgentState` 相同的敏感信息扫描（`validate_persistable`）
- 不得解析摘要去更新 C 层字段

---

## 6. 可执行验收（单测必须覆盖）

1. 在 turn 文本注入 `Bearer eyJ...` → `compress` 不得把该串送入假 summarizer；`input_summary` 也不含原文。
2. 构造超长 `get_logistics` 工具 JSON → ② 后只剩投影字段；假 summarizer **调用次数为 0**（默认预算路径）。
3. 将 `verification.status=VERIFIED_SUCCESS` 与伪造摘要 `"refund failed"` 同时存在 → 路由/对外文案仍以 `verification` 为准；摘要不能覆盖该字段。
4. 摘要返回含订单金额改写企图 → 状态机忽略该改写；C 层字段字节级不变（或 `model_dump` 相等）。
5. 压缩后若 `resolved_order_id` 为空且意图仍为资金类 → 澄清或 `SAFE_STOP`，不得猜 order id。

---

## 7. 采用的形状：存全量，只压送给模型的视图

§2 的接口写的是“`compress` 返回一份新 state”。采用的形状更窄：**压缩不产生新 state，只决定一次模型调用看到哪些用户轮次**。§1 的三层纪律不变，§2、§3、§5 中与此不同的部分以本节为准。

```python
@dataclass(frozen=True)
class CompressionBudget:
    max_context_tokens: int     # 用户文本估算超过它才开始省略
    keep_recent_turns: int      # 最近 K 轮永远保留，>= 1

def compress_turns(turns: Sequence[str], *, budget) -> CompressedConversation
    # shown / omitted / estimated_tokens_before / estimated_tokens_after / did_trim

def carry_clues(*, read_order_id, read_product_hint,
                kept_order_id, kept_product_hint, turns_were_omitted) -> (order_id, product_hint)
```

为什么更窄：

- **C 层不可能被改写**：`compress_turns` 的输入只有文本序列，输出也只有文本序列，没有任何路径能把结果写回 `AgentState` 的结构化事实。§6 第 3、4 条因此由结构保证，而不是靠一条运行时检查。
- **① redact 在上游已发生**：含凭据的文本在成为一轮之前就被 `AgentState` 的整体扫描拒绝，不存在“已入库、待脱敏”的轮次。
- **② project 在上游已发生**：工具结果与 Agent 回复从不进入理解提示词，证据路由只读固定 4 个字段的投影。可压的只有用户旧轮次。
- **③ trim 整轮省略**：从最早一轮开始，直到估算不超预算或只剩最近 K 轮。**不截断单轮**——半句话仍是通顺的句子，下游无法发现它被截过。最近 K 轮即使超预算也照发。
- **④ 不接摘要模型**：没有 `purpose=COMPRESS` 的调用。

省略轮次带来的唯一新风险是**线索丢失**：订单号或商品名可能只出现在被省略的那一轮。处理方式：

- run 自己记住读到过的两条线索：`AgentState.order_id_clue`、`AgentState.product_hint_clue`；
- 仅当本次确有轮次被省略、且模型这次没读到线索时，用记住的补回；模型读到的新线索优先；
- 补回的仍然是**线索**：订单号照旧交 Java 按归属确认，只进 `candidate_order_ids`，不进 `resolved_order_id`；
- 模型被明确告知有 N 条更早的消息未展示，编号接着往后排，剩下的唯一一轮不会被读成“第一句话”。

开关：`CONTEXT_COMPRESSION_ENABLED`（默认 `false`）、`CONTEXT_MAX_TOKENS`、`CONTEXT_KEEP_RECENT_TURNS`。关闭时模型读到的文本与没有压缩时逐字相同。

token 估算（每个中日韩字符 1，其余每 4 个字符 1）只用于决定何时省略；对比开 / 关的实际消耗只能读 `agent.llm_calls` 里供应商返回的数字。

---

## 8. 与计量的关系

- `purpose=COMPRESS` 的模型调用必须写 `ModelCallRecord`（若启用了 ④）
- 压缩 on/off 对比用 Run 级 token 累加；缺计量则 SC-005 不可宣称
