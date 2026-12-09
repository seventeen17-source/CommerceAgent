# CommerceAgent

企业电商售后执行与异常处置 Agent。

> **进度、当前任务、下一步和阻塞的唯一入口是 [`PROJECT_PROGRESS.md`](PROJECT_PROGRESS.md)**。本文件只描述已经稳定下来的能力、入口和边界，不抄进度——抄一份就多一份会过期的说法。
>
> 当前主线是 **Agent Infra：评测 / 上下文 / 计量**，规格见 [`specs/003-agent-eval-context/`](specs/003-agent-eval-context/)。
>
> 仓库里的通过率、时延、成本、成功率等数字，没有可复现的评测产物之前都只是目标，不是已达成结果；已有数字只写在评测报告和 `PROJECT_PROGRESS.md` 里，因为换模型或改提示词后它们就会过期。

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

- **意图理解**：模型只负责听懂诉求、建议下一个要查的证据；订单归属、售后资格、金额与状态迁移都由 Java 确定性计算，模型的建议还要过 allowlist 和当前状态复核。
- **安全写入**：退款 / 退货写请求先落 write-ahead intent，再带幂等 key 发出；结果未知时先读权威状态，不盲重试；写后按同一个 key 读回校验，才算成功。
- **失败收尾与转人工**：越界金额走人工审批；连续追问没有进展、或顾客明确要求人工时建工单转人工；无法安全继续时以 `SAFE_STOP` 收尾并留下原因码，而不是把模型异常变成 HTTP 500。
- **多轮对话**：每条用户消息单独存一轮；每轮重新判断意图，改主意时丢掉上一轮的资金授权、保留已查到的订单事实；上下文压缩默认关闭。
- **评测**：任务级数据集可重复跑并出报告，门禁逐条与基线比对；另有一层 Inspect AI 薄适配作为第二个入口（负责跑批、日志、汇总），业务判分仍由数据库事实决定。
- **观测**：模型调用与工具调用都落库并排成时间线，运营可只读查看 run、trace，以及转人工 run 的对话。

“代码写完”和“在真实服务 + 真实模型上验收过”是两件事：各能力的验收状态以 `PROJECT_PROGRESS.md` 和 [`specs/003-agent-eval-context/tasks.md`](specs/003-agent-eval-context/tasks.md) 为准。

## 本机跑起来

| 组件 | 地址 | 起步 |
|---|---|---|
| PostgreSQL / Redis | `127.0.0.1:5432` | `docker compose -f infra/docker-compose.yml up -d` |
| Java 业务后端 | `127.0.0.1:8080` | `cd commerce-backend; .\mvnw.cmd spring-boot:run "-Dspring-boot.run.profiles=dev,eval"` |
| Python Agent | `127.0.0.1:8700` | `cd agent-service; uv run uvicorn app.main:app --host 127.0.0.1 --port 8700` |
| Web（Flow Playground） | `http://localhost:5173` | `cd web; npm.cmd run dev` |
| Inspect View（评测日志） | 默认 `7575` | `agent-service\.venv\Scripts\inspect.exe view --log-dir eval/reports/inspect` |

- 前端命令一律用 `npm.cmd`；dev server 只监听 IPv6，页面用 `localhost` 而不是 `127.0.0.1`。
- Python 集成测试连 `127.0.0.1:5432`，不要写 `localhost`（会先解析到 `::1`，每次连接等满超时）。
- 本机 HTTP 代理端口是 **7897**：git 的全局与仓库级配置都已指向 `http://127.0.0.1:7897`（2026-12-03 对齐，旧的 7890 / 7892 作废）。代理没启动时 `fetch` / `push` 会报 `Failed to connect to 127.0.0.1 port 7897`，先确认代理在监听，不要去改 remote 或凭据。
- 真实模型评测只有用户明确说“跑”才跑；跑之前确认 8700 上不是旧进程，否则测的是旧代码。

## 项目总架构入口

如果你想从一张总图理解整个项目，包括 Web、React、TypeScript、Vite、npm、Python、FastAPI、LangGraph、Java、Spring Boot、PostgreSQL、Docker、Eval 之间的关系和完整请求链路，先看：

- [`docs/PROJECT_ARCHITECTURE.md`](docs/PROJECT_ARCHITECTURE.md)：**CommerceAgent 全项目架构与学习地图**
- [`PROJECT_PROGRESS.md`](PROJECT_PROGRESS.md)：当前做到哪一阶段、下一步做什么

## 仓库结构

```text
commerce-backend/   # Java 业务后端
agent-service/      # Python Agent Service
web/                # React + TypeScript Web（Flow Playground）
eval/               # 评测数据集、runner、门禁与 Inspect 入口
infra/              # PostgreSQL / Docker Compose
specs/              # Spec / Plan / Research / Tasks / Contracts
.specify/           # Spec Kit 项目配置
.agents/skills/     # Spec Kit 初始化生成的项目内 speckit-* 工具
```

### `specs/001-agent-career-project`

回答：**为什么最终选择 CommerceAgent？**

包含招聘市场调研、能力地图、项目候选、Fatal Gate、评分、Red Team 和最终选题依据。

### `specs/002-commerce-after-sales-agent`

回答：**CommerceAgent 具体怎么做？**

主要入口：

- [`spec.md`](specs/002-commerce-after-sales-agent/spec.md)：项目 PRO / 功能规格
- [`plan.md`](specs/002-commerce-after-sales-agent/plan.md)：实施计划与架构
- [`research.md`](specs/002-commerce-after-sales-agent/research.md)：技术决策
- [`data-model.md`](specs/002-commerce-after-sales-agent/data-model.md)：数据模型与状态规则
- [`quickstart.md`](specs/002-commerce-after-sales-agent/quickstart.md)：验收路径与 Agent Value Gate
- [`contracts/`](specs/002-commerce-after-sales-agent/contracts/)：API / Tool / Error 契约
- [`tasks.md`](specs/002-commerce-after-sales-agent/tasks.md)：实现任务清单

### `specs/003-agent-eval-context`

回答：**Agent 怎么被大规模、可重复地评测？多轮对话、中途改主意、上下文压缩怎么算对？**

主要入口：

- [`spec.md`](specs/003-agent-eval-context/spec.md)：评测 / 上下文 / 计量的功能规格与验收标准
- [`plan.md`](specs/003-agent-eval-context/plan.md)：技术方案
- [`research.md`](specs/003-agent-eval-context/research.md)：技术决策与再修订记录
- [`contracts/`](specs/003-agent-eval-context/contracts/)：评测适配、用例形状、压缩策略、计量与轮次契约
- [`tasks.md`](specs/003-agent-eval-context/tasks.md)：任务清单与逐条验收证据

## 计划技术栈

- Java 21 + Spring Boot 4.1.1
- Python 3.13 + FastAPI + LangGraph
- React + TypeScript + Vite
- PostgreSQL
- Docker Compose
- JUnit / Testcontainers / pytest

## 当前边界与不做的部分

本项目当前**不声称**：

- 已接入真实淘宝 / 京东 / ERP / 支付系统；
- 已达到任何生产级成功率、延迟、成本或安全指标；
- RAG 只有词法检索基线，不是完整的检索增强方案；
- 已完成生产部署、全部 User Story 或官方 Benchmark 成绩（公开数据集只做适配，改动过的用例不等同原版，自建集也不能算公开集成绩）。

范围纪律：MCP、Multi-Agent、Kafka、Kubernetes、装饰性 Dashboard 目前都不做，除非规格与 Gate 明确要求。
