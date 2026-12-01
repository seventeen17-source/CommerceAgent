# eval — 跑批入口

两条跑批线，互不依赖：

| 入口 | 断言什么 | 需要 |
|---|---|---|
| `eval/runner.py` | 业务状态（"恰好一行退款"） | 起 PostgreSQL + Java + Agent，按各数据集的 `fixture` 建世界 |
| `eval/stability/understanding.py` | **模型结构化输出**（意图、线索） | 只要模型凭据；不写业务数据 |

## 为什么有第二条

有些失败到不了业务状态：模型返回的是合法 JSON，但字段判错，图直接停在 `WAITING_USER`。
业务状态断言永远看不到这种错，只能直接断言模型的输出——并且要**重复跑**，因为单次通过
证明不了任何事（1/1 不是 100% 可靠）。

## 怎么跑

用**项目自己的解释器**（3.13）：应用里用了 `type X = ...` 这类 3.12+ 语法，3.11 会在
import 阶段抛 SyntaxError。

```powershell
# 工作区里已有的虚拟环境
$python = "E:\dddata\CommerceAgent\agent-service\.venv\Scripts\python.exe"

# 单进程：看单次的真实延迟
& $python eval/stability/understanding.py --repeat 10 --workers 1

# 并发：看吞吐和拐点
& $python eval/stability/understanding.py --case infra-refund-logistics-explicit --repeat 20 --workers 8

# 受共享配额限制（需要 Redis 与 redis 包）
& $python eval/stability/understanding.py --repeat 20 --workers 8 --qps 2
```

模型凭据读 `agent-service/.env` 的 `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME`。

## 两个容易踩的坑

1. **不要用系统 `python`（3.11）**：会得到一条明确的版本提示，而不是一堆无关的 import 错误。
2. **`redis` 只有 `--qps` 才需要**：限流器是惰性导入的，普通跑批不需要装它。
3. **不要用 shell 字符串发中文**（PowerShell 会静默替换成 `?`）：仓库根 `AGENTS.md` 第 11 节。
4. **`runner.py` 同一个库只能一批一批跑**：`FixtureLoader.reset` 只有一个共享世界（整表删规则 /
   审批 / 工单，再播种当前用例），两批交叠会互删对方的数据，失败看起来像 Agent 判断错。
   `runner.py` 整批持有会话级 advisory lock `commerceagent-eval-world`（`eval/world_lock.py`），
   第二批直接以 `[infrastructure]`、退出码 2 拒绝。手动调 reset（Flow Playground、curl）不受这把锁约束，
   跑批期间不要手动 reset。要真正并发跑任务级用例，需要每个 worker 一个独立数据库（tasks T166）。

5. **库地址不要配成 `localhost`**：这台机器上它先解析到 `::1`，每次建连等满超时，一个 run 会从
   几秒变成一分半。默认值已是 `127.0.0.1`；只有在 `.env` 或环境变量里自己改回 `localhost` 才会复现。
6. **模型服务没回答不算 Agent 失败**：run 以 `SAFE_STOP / MODEL_UNAVAILABLE` 结束时记为
   `infrastructure`。任务级基线是 `eval/baselines/task-level.json`。

## 任务级：重复跑与对比

```powershell
# 每个场景跑 3 次，结果落盘（需要 PostgreSQL + Java(dev,eval) + Agent 都在跑）
& $python eval/runner.py --dataset eval/datasets/dev/task_level.yaml --repeat 3 --out eval/reports/after.json

# 和上一次逐条对比：新失败 / 新通过 / 一直失败 / 时好时坏
& $python eval/tools/gate.py --baseline eval/reports/before.json --current eval/reports/after.json
```

`infrastructure`（reset 失败、服务拒绝连接）不计入通过率的分母。

## 产出

- 控制台：通过率、p50/p95、重试、限流等待、平均 token
- `--out <path>`：JSON 报告；默认落在 `eval/reports/`，该目录不入库（每次跑出来的证据，不沉淀成契约）
