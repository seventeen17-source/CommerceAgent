# Quickstart: Agent Eval Context & Metering

本文件是验证指南，不是实现说明书。进度与当前 Phase 以仓库根目录 `PROJECT_PROGRESS.md` 为准。

## Prerequisites

1. PostgreSQL：`infra/docker-compose.yml` 中 `postgres` 已 healthy（宿主 `127.0.0.1:5432`）
2. Java 以 **dev,eval** profile 启动（重置路由只在该 profile）
3. Agent 服务已配置模型 key；本机 Agent 端口以当前文档/脚本为准（历史曾统一为 **8700**）
4. 代理：本机 git/网络常用 `127.0.0.1:7897`（旧配置可能仍写 7892）

## Baseline pin

```powershell
git fetch --all --prune
git branch --show-current
git rev-parse HEAD
git rev-parse origin/dev/002-commerce-after-sales-mvp
```

实现前确认 feature 分支相对集成线的关系；计量接线不要落在过期 tip 上。

## Validation map (by phase)

### P1 — Metering

1. 跑一条已知 US1 成功路径（或现有 live 数据集中的一条）
2. 查该 `run_id`：每次模型调用均有 token / latency / 脱敏摘要
3. `agent.agent_runs.input_tokens` / `output_tokens` 非零（成功调用后）
4. 不打开源码，只凭观测记录复述因果链

### P2 — Scalable eval

1. 两个不同 fixture 世界的 case 先后 reset+run，互不串基线
2. `repeat: 3` 的 case 产出 3 条 attempt
3. 人为关掉 eval profile 或重置口，确认结果为 `infrastructure` 且不计入通过率
4. ~~Inspect 入口能跑通至少 1 个 CommerceAgent sample~~ —— 2026-12-02 起不适用：本阶段不接 Inspect（`research.md` 决策 3 的修订），评测入口是 `eval/runner.py` 与 `eval/tools/gate.py`。2026-12-02 晚再修订：这一条重新适用，入口是 `eval/inspect_tasks/run.py`（用法见 `eval/README.md`）；是否已在真实服务上跑通，见 `tasks.md` 的 T128

### P3 — Turns + intents

1. 多轮：先查物流 → 再退货；第一轮无资金写，第二轮走退货或合法拒绝/审批
2. 等待用户补充时改意图为只查订单：不再完成退款写
3. 超长 `/input` → 明确 422，库中无截断后的“假完整”请求

### P4 — Compression

1. 同一长对话集：compression off vs on
2. 稳定通过集无回退；线索在被省略轮次里的用例仍落到同一单；token 按实测报告（不设最低节省比例，SC-005 于 2026-12-02 修订）
3. 抽查送入摘要模型的内容：无凭据、无未验证资金成功断言

### P5 — Closed loop

1. ≥10 条失败归因表（首错步骤 + 类别 + 证据）
2. 单点修改后的逐用例 diff

## Related docs

- [spec.md](./spec.md)
- [plan.md](./plan.md)
- [research.md](./research.md)
- [data-model.md](./data-model.md)
- [contracts/metering-and-turns.md](./contracts/metering-and-turns.md)
- [contracts/eval-case-shape.md](./contracts/eval-case-shape.md)
- [contracts/eval-adapter.md](./contracts/eval-adapter.md)
- [contracts/compression-policy.md](./contracts/compression-policy.md)
- [tasks.md](./tasks.md)
