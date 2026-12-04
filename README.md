# CommerceAgent

企业电商售后执行与异常处置 Agent。

> **当前进度**：`main` 已并入 **US5 —— 无法自动处理时安全转人工**（阶段 Gate `653058a`，2026-10-11）。US1 物流异常退款、US2 已签收退货、US3 澄清、US4 人工审批、US5 安全转人工都已经在这条分支上。
>
> 最近一次完整门禁（2026-10-11，本机实测）：Python `ruff check` / `ruff format --check` / `mypy` 全过，`pytest` **597 passed, 7 skipped**；Java `mvnw.cmd verify` **BUILD SUCCESS**（Spotless + Palantir、SpotBugs、JaCoCo 全过）。
>
> 评测 / 上下文 / 计量这一阶段的后续工作在 `dev` 线上、尚未合入 `main`；做到哪一步、哪些还没验收，只以 [`PROJECT_PROGRESS.md`](PROJECT_PROGRESS.md) 为准。
>
> 仓库里的通过率、时延、成本等数字，没有对应评测产物时都只是目标，不是已达成结果；换模型或改提示词后旧数字即失效——那是另一次实验。

## 项目要解决什么问题

CommerceAgent 不是 FAQ ChatBot，也不是固定的“识别退款意图 → 调退款接口”工作流。

它面向电商售后场景，让 Agent 根据订单、物流、业务规则和审批等证据动态决定下一步动作，并通过受保护的业务 Tool 执行退款、退货、澄清、审批或安全停止。

核心链路：

```text
User
  ↓
Python Agent
  ↓
Allowlisted Business Tools
  ↓
Java Business Backend
  ↓
PostgreSQL
  ↓
Verified Result + Structured Trace
```

## 核心设计原则

- **LLM 不负责资金类最终授权**：订单归属、退款/退货资格、金额、审批和状态迁移由 Java 后端确定性校验。
- **写操作必须幂等且可验证**：超时结果未知时先查询权威状态，禁止盲目重复写入。
- **Agent 行为必须依赖证据**：同一句退款类请求在不同业务状态下，应能够走向退款、退货、澄清或等待审批等不同路径。
- **政策检索不等于业务授权**：非结构化政策只能用于解释和引用，不能覆盖结构化业务规则。
- **Trace 不保存隐藏思维链**：只记录状态迁移、Tool、参数摘要、结果、错误、重试、审批和写后验证。

## 现在这套系统能做什么

按能力说，不按任务编号罗列：

- **读懂诉求、先取证**：模型只负责理解诉求、建议下一个要查的证据；订单归属、售后资格、金额与状态迁移都由 Java 确定性计算，模型的建议还要过 allowlist 和当前状态复核。
- **受保护的资金写入**：退款写请求先落 write-ahead intent，再带幂等 key 发出；结果未知时先读权威状态、不盲重试；写后按同一个 key 读回校验，才算成功。
- **退货路径**：已签收订单不会再被任何规则配置授予直接退款（只能走退货），退货写入与退款写入各走各的授权，互不代办。
- **澄清而不是硬猜**：订单号歧义或线索不足时停下来追问，并保证追问期间**零业务写入**——评测里就是拿“退款行数为 0”当断言。
- **人工审批**：金额越界时创建审批请求并停在 `WAITING_APPROVAL`，由人决定，Agent 不代替人签字。
- **安全转人工与安全停止**：依赖故障、连续多轮没有进展、规则冲突或步数预算耗尽时，建支持工单转人工（`ESCALATED`），或带原因码 `SAFE_STOP` 收尾，而不是把异常变成 HTTP 500。
- **结构化 Trace**：run 状态迁移、工具调用（含参数摘要、结果、风险等级）落库，事后可复盘“它为什么这么走”。

## 评测：先定“事后世界该长什么样”

评测不比对模型的话术，只比对**业务世界的最终状态**：退款行数、退货状态、工单、审计、终态原因码，都由判分器直接读数据库和 Java 权威接口得到。

数据集在 [`eval/datasets/dev/`](eval/datasets/dev/)，一个 YAML 描述一组场景，每条 case 长这样：

```yaml
cases:
  - scenarioId: us1-happy-refund      # 场景：在同一个世界（fixture）里问什么、期望什么
    caseId: refund-logistics-001      # 世界：FixtureCaseRegistry 认识的那个 fixture，reset 用它
    user: customer-001
    request: 我的包裹物流三天没动了，我要退款
    expect:
      terminalStatus: COMPLETED
      refundsForOrder: 1
      refundStatuses: [CREATED]
      recoveryReadRequired: false     # 机制断言：需要恢复读的场景必须真的读过
```

`scenarioId` 和 `caseId` 是两件事，填反会得到 reset 404——404 的含义是“registry 里没有这个 case”，不是“路由没注册”。

两个刻意的设计：

- **只断言结果会假通过**：一个什么都没做的 run 同样会留下“恰好一行或零行”。所以需要恢复读的 case 要额外断言“恢复读确实发生过”，用机制把结果钉住。
- **允许“两种都算对”**：叙述 / 投诉类句子没有唯一正确回答时，用 `intentIn` 列出可接受集合，而不是把模型的话术钉死。

现有数据集：

| 数据集 | 考什么 |
|---|---|
| `us1_logistics_refund.yaml` | 物流异常退款的三条判定线：照办、幂等、拒绝 |
| `us2_delivered_return.yaml` | 已签收订单只能退货，退款端点不得被调用 |
| `us3_ambiguous_order.yaml` / `us3_clue_narrowing.yaml` | 订单歧义与线索收窄时的追问，以及零写入 |
| `us4_approval.yaml` | 越界金额走人工审批 |
| `us5_failure_recovery.json` | 依赖故障、重复无进展、规则冲突、步数耗尽的安全收尾 |
| `us5_live_gate.yaml` | 跨服务 live gate：真实 HTTP 边界上的转人工工单与审计 |

跑一次评测（需要 PostgreSQL、Java 后端和 Agent 都在跑）：

```powershell
docker compose -f infra/docker-compose.yml up -d
cd commerce-backend; .\mvnw.cmd spring-boot:run "-Dspring-boot.run.profiles=dev,eval"
cd agent-service; uv run uvicorn app.main:app --host 127.0.0.1 --port 8700

# 另开一个终端，在仓库根目录
agent-service\.venv\Scripts\python.exe eval/runner.py --dataset eval/datasets/dev/us1_logistics_refund.yaml
```

需要真实模型的用例会按 `agent-service/.env` 的模型配置发起调用；`.env` 不进 git，仓库里没有任何 API Key。

## 目录结构

```text
commerce-backend/   # Java 业务后端（订单、物流、资格、退款、退货、审批、工单）
agent-service/      # Python Agent Service（理解、路由、Tool、Run/Trace 持久化）
web/                # React + TypeScript（Flow Playground：逐步观察主链）
eval/               # 数据集、判分器与评测用例
infra/              # PostgreSQL / Docker Compose
specs/              # Spec / Plan / Research / Tasks / Contracts
docs/               # 架构地图、学习协议、devlog
.specify/           # Spec Kit 项目配置
.agents/skills/     # Spec Kit 初始化生成的项目内 speckit-* 工具
```

## 规格与文档入口

- [`PROJECT_PROGRESS.md`](PROJECT_PROGRESS.md)：当前阶段、任务与下一步——**进度只看这一份**
- [`docs/PROJECT_ARCHITECTURE.md`](docs/PROJECT_ARCHITECTURE.md)：全项目架构与学习地图
- [`specs/002-commerce-after-sales-agent/spec.md`](specs/002-commerce-after-sales-agent/spec.md)：产品与功能规格
- [`specs/002-commerce-after-sales-agent/plan.md`](specs/002-commerce-after-sales-agent/plan.md)：实施计划与架构
- [`specs/002-commerce-after-sales-agent/tasks.md`](specs/002-commerce-after-sales-agent/tasks.md)：任务清单与逐条验收证据
- [`specs/002-commerce-after-sales-agent/contracts/`](specs/002-commerce-after-sales-agent/contracts/)：API / Tool / Error 契约
- [`docs/devlog/`](docs/devlog/)：每次开发的决策与踩坑记录

## 技术栈

- Java 21 + Spring Boot 4.1.1（Spotless / Palantir、SpotBugs、JaCoCo）
- Python 3.13 + FastAPI + LangGraph（ruff、mypy、pytest）
- React + TypeScript + Vite
- PostgreSQL 18 + Flyway
- Docker Compose

## 当前边界

本项目当前**不声称**：

- 已接入真实淘宝 / 京东 / ERP / 支付系统；
- 已达到任何生产级成功率、延迟、成本或安全指标；
- 已完成 RAG（尚未开工）、生产部署或全部 User Story；
- 官方 Benchmark 成绩：现有数据集是自建业务场景，不是任何公开榜单的复现。

范围纪律：MCP、Multi-Agent、Kafka、Kubernetes、装饰性 Dashboard 目前都不做，除非规格与 Gate 明确要求。
