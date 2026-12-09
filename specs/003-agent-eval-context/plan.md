# Implementation Plan: Agent Eval Context & Metering

**Branch**: `feat/agent-eval-context` | **Date**: 2026-11-30 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/003-agent-eval-context/spec.md`

## Summary

在 CommerceAgent 内把已有“业务状态判分 + 机制断言 + 故障注入”评测，补成可规模化闭环：先给每次 LLM 调用补上可持久化的计量与可观测；再让夹具按用例实例隔离并接入 Inspect AI；然后把单字符串请求升级为多轮上下文并扩展意图（退款 / 退货 / 查物流 / 查订单）；最后做受约束的上下文压缩，并用一次失败归因→单点修改→回归对比收口。独立通用 harness 仓库延期。

> **修订（2026-12-02）**：本阶段不接 Inspect AI。下文凡写“Inspect”之处（Primary Dependencies、Storage、Testing、`eval/inspect_tasks/`、接口映射表里的 Inspect Solver / Scorer、P2 阶段描述）均按 `research.md` 决策 3 的修订理解：评测入口是仓库自己的 `eval/runner.py` 与 `eval/tools/gate.py`，`contracts/eval-adapter.md` 的接口形状保留为接缝。原文不逐处改写，以保留当时的计划。
>
> **再修订（2026-12-02 晚，取代上一条）**：接了一层薄适配（`eval/inspect_tasks/`，依赖 `inspect-ai==0.3.294` 在 `agent-service/pyproject.toml` 的 `eval` 依赖组），作为第二个入口；`eval/runner.py` 与 `eval/tools/gate.py` 不迁移。下文的 Inspect 字样按 `research.md` 决策 3 的再修订理解，其中接口映射表里“Solver / Scorer 各对应一个接口”的拆法没有照做。

## Technical Context

**Language/Version**: Python 3.13（`agent-service`）、Java 21 / Spring Boot 4.1.1（`commerce-backend`）、YAML/JSON 数据集

**Primary Dependencies**: 既有 FastAPI + LangGraph + httpx + Pydantic；新增 Inspect AI（评测入口）、Langfuse（可选自托管 UI）；LLM 计量必须先改自写的 `OpenAICompatibleJsonClient`（见 research）

**Storage**: PostgreSQL（`agent.*` 计量与 checkpoint；`commerce.*` 权威业务状态与 fixture）；评测结果文件（Inspect 日志 / JSONL）；不自建第二套 trace 存储

**Testing**: Python `ruff` / `mypy` / `pytest`；Java `mvnw.cmd clean verify`；Inspect 任务 smoke；压缩 on/off 对比集

**Target Platform**: 本机 Windows 开发（代理 7897）、Docker Postgres、可选本机 Langfuse

**Project Type**: 既有单体仓库内的 Agent Runtime + Eval 能力扩展（非新微服务）

**Performance Goals**: P1 后成功模型调用 100% 有 token；稳定子集每案 ≥3 次；压缩对比集稳定通过集零回退、线索在被省略轮次里的用例仍落到同一单，token 按实测报告、不设最低节省比例（SC-005，2026-12-02 修订，原为“平均 token ≥30% 下降”）

**Constraints**: Constitution：资金/资格 oracle 仍是 Java 业务状态；Judge 不得做资金裁判；Multi-Agent / 独立 SaaS harness 不做；机密与决策无关字段不得进摘要模型

**Scale/Scope**: 数据集 ≥40 条；5 条以上多轮意图切换；一次完整归因回归文档；夹具支持实例隔离后的串行规模化（并行是隔离之后的加分项，不是第一刀）

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本 feature 如何遵守 |
|---|---|
| I 确定性业务权威 | 意图扩展只编排已有 Java 读/写面；金额/资格/归属仍只信 Java |
| II 安全幂等可验证写入 | 中途改意图不得完成新意图不再授权的资金写；未知写仍先读权威 |
| III 基于证据改变行为 | 多轮与扩展意图必须能走出退款/退货/查询/澄清等不同路径 |
| IV 输入不可信 | 摘要只吃允许列表；禁止凭据与未验证资金成功断言进 prompt |
| V 可复现 Eval/Trace | 业务状态 oracle + 机制断言保留；infra 失败与 Agent 失败分离；数字必须来自产物 |
| VI 范围克制 | 工作留在本仓库；不引入 Kafka/K8s/独立向量库/Multi-Agent；独立 harness 延期 |

**Post-design re-check**: 通过。合约只描述计量/多轮/评测接入/压缩纪律；不把 Langfuse 或 Inspect 写成业务权威；压缩契约明确禁止用摘要覆盖 Java 已验证事实。

## Project Structure

### Documentation (this feature)

```text
specs/003-agent-eval-context/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── metering-and-turns.md
│   ├── eval-case-shape.md
│   ├── eval-adapter.md          # AgentUnderTest / FixtureEnv / Scorer 接入面
│   └── compression-policy.md    # 机密禁入 / 裁剪 / 结构化事实投影
├── checklists/requirements.md
└── tasks.md                     # 已生成（T110+）；进度勾选以该文件为准
```

### Source Code (repository root)

```text
agent-service/
├── app/llm/openai_compatible.py     # 解析并返回 usage
├── app/trace/                       # 持久化 model call / 累加 run tokens
├── app/agent/state.py               # ConversationTurn；扩展 intent
├── app/agent/openai_*.py            # 理解/路由 prompt 吃 turns
└── app/agent/compression.py         # P4：预算、裁剪、受约束摘要

commerce-backend/
└── .../fixture/                     # 实例化 caseId / 按实例清理，禁止整表互踩

eval/
├── inspect_tasks/                   # Inspect Task / Solver / Scorer 适配（实现 contracts/eval-adapter.md）
├── datasets/dev/                    # 扩到 ≥40；多轮 + repeat 元数据
└── scorers/business_state.py        # 继续作为权威判分核心

infra/                               # 可选：Langfuse compose 片段（只读文档也可先外置）
```

**Structure Decision**: 不新建第四个顶层应用。评测入口挂在既有 `eval/`，运行时改动落在 `agent-service` 与 `commerce-backend` fixture。Inspect 与 Langfuse 是边界依赖，不是新业务权威。

## Interface map（接入面一览）

| 接口 | 契约文件 | 谁实现 | 谁调用 |
|---|---|---|---|
| `AgentUnderTest` / HTTP Run API | `contracts/eval-adapter.md` | `eval/inspect_tasks/` 适配层 | Inspect Solver |
| `FixtureEnv.reset` | 同上 + `eval-case-shape.md` §4 | Java `FixtureLoader` + Python 客户端 | Solver，在 `run_attempt` 之前 |
| `BusinessStateScorer` | 同上 | 包装既有 `business_state` | Inspect Scorer |
| `AttemptResult` / compare | `eval-case-shape.md` §2–3 | 结果落盘脚本 | P2/P5 回归 |
| Model metering | `metering-and-turns.md` | `openai_compatible` + `trace/` | 图驱动每次 LLM 调用 |
| `CompressionPolicy` | `compression-policy.md` | `app/agent/compression.py` | P4 超预算时 |
| Conversation turns / intents | `metering-and-turns.md` + data-model | `AgentState` / `/input` | P3 主链 |

## Complexity Tracking

> 本 feature 无 Constitution 违规需要开例外。下列是工程复杂度说明，不是原则豁免。

| 风险点 | 为何需要 | 更简单方案为何不够 |
|---|---|---|
| 自写 LLM client 手工计量 | 现网调用不经 LangChain ChatModel | 只挂 Langfuse Callback 会漏掉全部 generation |
| Fixture 实例隔离 | 否则无法扩样本/将来并发 | 继续整表 DELETE + 固定 order-001 会互踩 |
| 对话 turns + 结构化事实双轨 | 压缩只能动自然语言轨 | 把整个 `AgentState` 丢给摘要模型会污染权威事实 |

## Implementation Phases (maps to spec stories)

| Phase | Spec story | 交付 | 依赖 |
|---|---|---|---|
| P1 Metering | US1 | `OpenAICompatibleJsonClient` 保留 usage；每调用落 Model Call Record；累加 `agent_runs.input_tokens/output_tokens`；可选 Langfuse generation 关联 | 无 |
| P2 Scalable eval | US2 | Fixture 实例隔离；Inspect Task 适配 reset/run/score；repeat + 多轮 case 形状；infra vs agent 分桶；结果可 diff | P1（对比才有 token）可部分并行，但验收对比要 P1 |
| P3 Conversation + intents | US3 | `ConversationTurn`；每轮重识别；意图：退款/退货/查物流/查订单/UNKNOWN；中途改意图规则 | P2 回归网 |
| P4 Compression | US4 | token 预算；旧轮次 trim + 受约束摘要；工具原文裁剪；on/off 对比 | P1+P3 |
| P5 Closed loop | US5 | ≥10 条失败归因表 + 单点修改 + 逐用例回归 diff | P2+（建议有 P3 样本） |

## Branch / baseline note

- 当前文档分支 `feat/agent-eval-context` 对齐 `origin/dev/002-commerce-after-sales-mvp` @ `0c734a1`。
- 本机另有 `feat/operator-run-read`（含 T096/T098，领先 origin/dev 5 提交）尚未进本分支。
- **实现 P1 前**：先把集成线快进到含运营只读/登录的 tip（或 rebase 本 feature），再改计量；避免在过期 tip 上接线后又 rebase 丢改动。
- 任务号以本目录 `tasks.md`（T110+）为准；`PROJECT_PROGRESS.md` 里旧口头 T110–T116 序列在立项收口时改为指向本文件。
