# Contract: Eval Adapter Interfaces

本文定义 CommerceAgent 接到 Inspect AI（或等价 runner）时的**接入面**。  
实现可以放在 `eval/inspect_tasks/`；**权威判分仍在** `eval/scorers/business_state.py`。  
独立多项目 harness 仓延期（spec FR-016）；此处接口形状先定死，避免以后拆仓时再发明第二套。

> 2026-12-02：本阶段不接 Inspect AI（`research.md` 决策 3 的修订），`eval/inspect_tasks/` 不建。本文的接口形状不变，继续作为以后接任何 runner 时的接缝；文中 Inspect 的命名对照与组装一节在重新评估前只作参考。
>
> 2026-12-02 晚（`research.md` 决策 3 的再修订，取代上一条）：接了一层薄适配，在 `eval/inspect_tasks/`。它**没有**按 §1、§3、§4 把重置 / 驱动 / 判分拆成三个接口，而是让 Solver 调现有 runner 跑完整次尝试、Scorer 只翻译结论；`AttemptResult` 的 `kind` / `reasons` / `run_id` / `token_totals` 四项语义照本文执行。§5 的串行要求（`max_samples=1`）已在入口里写死。

命名对照（Inspect → 本仓库）：

| Inspect 概念 | 本仓库职责 |
|---|---|
| `Task` | 一份数据集 + Solver + Scorer 的组装 |
| `Sample` | 一条 `EvalCase`（含 turns / expect / fixture） |
| `Solver` | 调用本仓库的 `AgentUnderTest` 跑完一轮 attempt |
| `Scorer` | 包装 `score_business_state` + 机制断言 |

---

## 1. `AgentUnderTest`（被测对象接入）

两种接入方式共用同一语义；实现可二选一或都提供。

### 1.1 Python-callable（进程内 / 测试双）

```python
from typing import Protocol
from eval_adapter_types import AttemptRequest, AttemptObservation

class AgentUnderTest(Protocol):
    async def run_attempt(self, request: AttemptRequest) -> AttemptObservation:
        """Reset is NOT this method's job. Caller resets the world first.
        This only drives one attempt against an already-ready fixture world.
        """
        ...
```

### 1.2 HTTP（默认生产路径）

| 步骤 | 方法 | 路径 / 行为 |
|---|---|---|
| Reset | `POST` | `{JAVA}/internal/eval/fixtures/{caseId}/reset`（仅 eval profile；body 可带 `datasetVersion` + `instanceKey`） |
| Create | `POST` | `{AGENT}/api/v1/agent/runs` body `{ "message": turns[0] }` |
| Follow-up | `POST` | `{AGENT}/api/v1/agent/runs/{runId}/input` body `{ "message": turns[n] }`，仅当 `WAITING_USER` |
| Observe | `GET` | `{AGENT}/api/v1/agent/runs/{runId}`（+ 可选 `/trace`） |
| Grade reads | SQL | 以 **business role** 读 `commerce.*`；以 **agent role** 读 `agent.tool_executions` |

Solver 不得用 Agent 身份读 `commerce.*` 来给自己打分。

---

## 2. 请求 / 观测 / 结果形状

### `AttemptRequest`

| 字段 | 类型 | 含义 |
|---|---|---|
| `case_id` | str | fixture 模板 id |
| `scenario_id` | str \| null | 对外稳定名 |
| `dataset_version` | str | 与 fixture 版本对齐 |
| `instance_key` | str \| null | 本 attempt 的资源命名空间；空 = 兼容旧固定世界 |
| `user_id` | str | 发 JWT 的主体（或由 instance 派生） |
| `turns` | list[str] | 有序用户输入；`turns[0]` → create；其后 → `/input` |
| `repeat_index` | int | 从 1 起的第几次重复 |
| `approval_flow` | str \| null | 沿用 002 runner 的审批脚本名（若有） |

### `AttemptObservation`

| 字段 | 类型 | 含义 |
|---|---|---|
| `run_id` | str \| null | 若 create 失败可空 |
| `terminal_status` | str \| null | Run 视图 status |
| `run_view` | object \| null | 最后一次 Run JSON（脱敏后可落盘） |
| `http_create_status` | int \| null | |
| `infra_error` | str \| null | 非空 ⇒ 本 attempt 的 `kind` 必须是 `infrastructure` |
| `external_trace_id` | str \| null | Langfuse 等 |

### `AttemptResult`（Scorer 输出，落盘）

| 字段 | 类型 | 含义 |
|---|---|---|
| `case_id` / `scenario_id` | str | |
| `attempt` | int | |
| `kind` | `pass` \| `fail` \| `infrastructure` | |
| `reasons` | list[str] | |
| `run_id` | str \| null | |
| `token_totals` | `{input: int, output: int}` \| null | 来自库内计量 |
| `external_trace_id` | str \| null | |

**硬规则**：`infrastructure` 不得进入模型通过率分母（与现 `eval/runner.py` exit 2 口径一致）。

---

## 3. `FixtureEnv`（环境隔离与重置）

```python
class FixtureEnv(Protocol):
    async def reset(self, *, case_id: str, dataset_version: str, instance_key: str | None) -> None:
        """Make the world ready for one attempt.
        MUST only touch resources owned by this instance_key (when provided).
        On missing eval profile / 404 / lock conflict / 5xx: raise InfraError.
        """
        ...
```

不变量（与 `eval-case-shape.md` §4 一致）：

1. 有 `instance_key` 时，禁止“删光全表 `after_sales_rules` / 全表审计”作为默认实现。
2. 无 `instance_key` 时，允许旧固定世界路径，但文档必须标明**不可并行**。
3. Reset 失败一律映射为 `AttemptResult.kind = infrastructure`，不是 Agent `fail`。

---

## 4. `BusinessStateScorer`（权威判分）

```python
class BusinessStateScorer(Protocol):
    def score(self, observation: AttemptObservation, case: EvalCase) -> AttemptResult:
        """Read commerce.* + mechanism traces; never ask an LLM whether money moved."""
        ...
```

必须覆盖的断言族（延续 002）：

- 退款 / 退货行数与状态
- 审批行与状态计数（若 expect 声明）
- 工单行 + 审计（若 expect 声明）
- 机制：`toolCallRequired` / `toolCallForbidden` / `recoveryReadRequired` / `writeToolForbidden` 等
- 多轮：澄清完成前禁止资金写（见 case 形状里的阶段断言）

---

## 5. Inspect 组装（逻辑，非必须照抄 API 名）

```text
Task
  ├── Dataset  ← YAML/JSON EvalCase[]
  ├── Solver   ← FixtureEnv.reset → AgentUnderTest.run_attempt
  └── Scorer   ← BusinessStateScorer.score
```

并发：Inspect 可开多 worker，但**仅当** `FixtureEnv` 已实例隔离。隔离完成前强制 `max_samples=1`（或等价串行）。

对比命令（P2 交付）：

```text
compare(baseline_results, candidate_results) →
  newly_passed | newly_failed | still_failing | flaky | unchanged_pass
```

---

## 6. 明确不做（本契约边界）

- 不在 Adapter 内实现第二套业务规则
- 不用 LLM Judge 判定退款/退货是否成功
- 不把 Celery/Kafka 当评测队列（本阶段 Inspect 进程内调度足够）
- 不要求被测对象实现 OpenAI Apps / A2A；HTTP Run API + eval reset 即接入面
