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

## 任务级：用 Inspect AI 跑（第二个入口）

同一份数据集、同一套判分，换成 [Inspect AI](https://inspect.aisi.org.uk/) 组织跑批和日志。
`eval/inspect_tasks/` 是一层薄适配：每条用例整个交给 `runner.py` 的一次尝试去跑，Inspect 只拿结论。
所以它需要的服务和 `runner.py` 完全一样，也**会真实调用模型**。

```powershell
# 一次性：装评测依赖组（不是 Agent 的运行时依赖，默认 uv sync 不装）
cd agent-service; uv sync --group eval; cd ..

# 跑一条用例；--repeat 对应 Inspect 的 epochs；--out 写出 gate.py 能读的同一种报告
& $python eval/inspect_tasks/run.py --dataset eval/datasets/dev/task_level.yaml --case <scenarioId> --out eval/reports/inspect-now.json

# 看 Inspect 自己的日志（逐条用例、每次尝试、判分理由、token）
& agent-service\.venv\Scripts\inspect.exe view --log-dir eval/reports/inspect
```

- 两个分数：`business_state`（通过 / 不通过，理由就是 `runner.py` 的理由）和 `run_tokens`
  （这次尝试花的输入 + 输出 token，取自 `agent.v_run_cost`）。未启用辅助评分时，Inspect 自己不调模型，它的
  “model usage” 一栏是空的，token 看 `run_tokens`。
- `infrastructure` 在 Inspect 里是 sample error，不进它的指标分母；脚本退出码仍是 2。
- 只能用这个脚本跑，不要用 `inspect eval` 命令行：脚本负责持有世界锁并强制一次只跑一条。
- 可选的辅助回复评分见下一节；业务通过率始终只读 `business_state`。

### 辅助回复评分（需人工校准）

`--judge-model` 显式启用 `reply_review`，用 Inspect 的 `model_graded_qa` 按自定义规则
评价回复与已观察事实是否一致。默认不启用，因此既有命令不会多调用评分模型。

```powershell
# 以下会真实调用 Agent 模型与评分模型，只在明确决定跑时执行。
# 使用 Inspect 的模型标识；兼容服务可另传 --judge-base-url。
# 密钥通过 INSPECT_JUDGE_API_KEY 或对应 provider 的标准环境变量提供，不放命令行。
& $python eval/inspect_tasks/run.py --dataset eval/datasets/dev/task_level.yaml --case <scenarioId> --judge-model <provider/model> --out eval/reports/inspect-judge.json
```

- 输入：Agent 最后回复，以及 runner 已读取的退款 / 退货行状态，按被观察订单分组；
  这些是实际数据库快照，不是数据集期望。无需新增数据库查询。Agent 的流程状态单独标为
  `agent_reported_status`，不能拿 `COMPLETED` 证明退款完成。
- 范围：快照没有金额、到账、物流、审批或工单事实，也不能证明某行是哪个 run 新建的；
  证据不足必须允许 `U`，不能猜测。本轮只评价最后回复，不评价逐轮过程或业务资格。
- 输出：`C` 支持、`I` 矛盾、`U` 无法判断；评分异常为 `UNAVAILABLE`。
  每条带简短理由与 `calibrated=false`，不汇总成准确率，不进入回归门禁，不对外引用。
- 评分异常不会把已有业务结论改为基础设施失败；原有业务失败也不会因辅助评分而变成通过。
- Agent 的 token 继续看 `run_tokens`。启用评分后，Inspect 的 model usage 只记录它自己
  调用的评分模型，不能当作 Agent token，也不把两者静默相加。
- 评分调用配置：不重试、超时 60 秒、最大输出 2048 token（关闭思考时一条约几秒；
  开启思考时推理会吃掉输出预算，可能只得到空文本，脚本会把它标成没有有效结论）。
  实际调用次数与费用需实测。
- Inspect 日志保留辅助评分；`--out` 仍输出现有门禁报告，只包含业务结论。

### 整批跑（43 条 v2 开发集）

`eval/run-v2-dev.ps1 -Judge` 会在五组数据集上逐条启用 `--judge-from-agent-config`。每条数据集的
评分单独写在该报告旁边（`<report>.reply-review.json`），批次结束后合并成一份 `reply-review.json`：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\eval\run-v2-dev.ps1' -Repeat 1 -Judge
```

- 终端只逐条列 `I` / `U` / 未评分的用例，`C` 只计数；汇总也能对已有 sidecar 单独重跑：
  `& $python eval/tools/reply_review.py --reports 'eval/reports/<批次日>/*.reply-review.json' --out eval/reports/<批次日>/reply-review.json`
  （PowerShell 会展开通配符，再传给脚本）。
- `score.json`、`benchmark_score.py` 与回归门禁只读 `business_state`，不读评分文件；`metadata.json`
  的 `replyReview` 只记录这批有没有启用过评分，避免把“有评分”和“没评分”的两次运行当成同一种结果。
- 评分是未校准的辅助反馈：不能拿来声称业务通过率，也不能代替对人看 `I` 那几条的复核。

## 产出

- 控制台：通过率、p50/p95、重试、限流等待、平均 token
- `--out <path>`：JSON 报告；默认落在 `eval/reports/`，该目录不入库（每次跑出来的证据，不沉淀成契约）

### 仅验证真实裁判连接（合成样例）

`judge_smoke.py` 是显式运行的单条真实模型验证脚本，不由 pytest 收集。
它读取 `agent-service/.env` 的 MODEL_BASE_URL、MODEL_NAME、MODEL_API_KEY，
复用正式 `reply_review`，评判“退款请求 CREATED，但回复称已到账”的合成样例。
不连接数据库、不调用 Agent、不执行退款；不代表真实业务通过率或裁判校准。
只在用户明确要求真实模型验证时运行：

```powershell
& .\agent-service\.venv\Scripts\python.exe eval/inspect_tasks/judge_smoke.py
```

最多一个样例，模型请求超时 60 秒、不重试，最多输出 2048 token，任务 time_limit 为 180 秒（Inspect 0.3.294 的评分阶段实际限时为其一半，即 90 秒）。
日志进入 `eval/reports/inspect`，任务名为 `synthetic_reply_real_judge_smoke`，
可在现有 Inspect View 刷新查看。失败返回 2；错误支持“已到账”时返回 1，需人工复核。
评分 metadata 中的 grade_valid 标记是否成功解析 C/I/U；false 表示缺证据跳过、调用失败或格式不可用。验证脚本遇到无可用评分返回 2，不能把兜底 U 当作模型判断。

### 三条真实业务案例，附带模型裁判

先启动 Docker 中的 PostgreSQL、Java（dev,eval profile）和 Agent（8700）。
这批用例会重置共享测试夹具，不要并行运行其他评测或手动重置。
`--case` 可以重复传入，未知名称会在调用业务服务前拒绝整个批次；
`--judge-from-agent-config` 显式复用 `agent-service/.env` 中的 MODEL_*，
不能与 `--judge-model` / `--judge-base-url` 混用。单次运行每条一次：

```powershell
& .\agent-service\.venv\Scripts\python.exe eval/inspect_tasks/run.py --dataset eval/datasets/dev/task_level.yaml --case tl-refund-single-word --case tl-return-dont-want --case tl-ambiguous-plain --judge-from-agent-config --out eval/reports/inspect-three-cases.json
```

Inspect 中任务名为 `commerce_after_sales`，一份日志包含三条真实业务样例。
查看 `business_state` 业务评分与 `run_tokens` Agent 用量，`reply_review` 是附加的模型评价。
终端会分别列出业务结果和回复评价，裁判没有有效评分时明确标注。
### 在 View 直接查看用例和 Agent 轨迹

正式入口在每个案例结束后，以该案例用户身份 GET 已有 Run 与 /trace，在下一个案例重置前采集详情。
在样例的 TRANSCRIPT 中查看四条 `CommerceAgent / ...` 信息记录：测试用例与预期、执行时的实际结果、
Agent 意图与追问原因、Agent 节点与工具轨迹。结构化原数据也在 INFO/JSON 的
`metadata.commerce_agent_details` 中；新增运行的 MESSAGES 同时保留最终回复。

详情采集不调用模型；读取失败会显示“详情缺失/HTTP 状态”，不改变业务评分。
当前 /trace 只有节点流转与工具摘要，不包含模型原始响应、工具完整参数和完整多轮对话。
顶部 ANSWER 仍是业务评分对应的运行状态；完整回复见“执行时的实际结果”。

已有日志可只读补充，无需重跑评测。保持 Agent 服务运行，执行：

```powershell
& .\agent-service\.venv\Scripts\python.exe eval/inspect_tasks/enrich_log.py eval/reports/inspect/2026-12-03T07-24-25-00-00_commerce-after-sales_TdXaNZGNp4DhXSFrcv9wcK.eval
```

会生成同目录 `-agent-details.eval` 副本，原日志、评分、用量保持不变。刷新 View 日志列表，打开这个副本。
副本不是一次新的评测，统计评测次数时不要把它与原日志重复计入。
补采显示真实读取时间；若 Run 已继续执行，查询快照可能不同于原评测时状态。
读取失败也保存可用的部分详情并返回 2；输出副本已存在时拒绝覆盖。

离线检查（不调用模型）：

```powershell
$detailsTemp = Join-Path $PWD.Path ("pytest-details-" + [guid]::NewGuid().ToString("N"))
& .\agent-service\.venv\Scripts\python.exe -m pytest eval/tests/test_inspect_details.py -q -p no:cacheprovider --basetemp "$detailsTemp"
```

## 两个通过率口径：pass@1 与 pass^k

任务级报告同时给两个数：

- `attemptsPassed / attemptsGraded`：**pass@1**，按“尝试”算。重复 3 次时，3 次里成功 1 次仍然计入分子。
- `passAtK`：**pass^k**，按“用例”算，要求 k 次**全部**通过；只统计正好跑满 k 次、且没有基础设施错误的用例。
  `casesFullyGraded` 是这些用例的条数，`0` 表示这一轮没有一条跑满。

`benchmark_score.py` 会在终端打印 `pass^k: … over N cases × k attempts`，并写进 `score.json`。

为什么两个都要：pass@1 会被“偶尔成功一次”抬高，而 Agent 最常见的可靠性问题是“能成功一次、但不能次次成功”。
所以对外说“稳定”时只能引用 pass^k，不能引用 pass@1。

已知限制：`eval/tools/gate.py` 的逐用例阈值默认 40%，一条 3/3 → 2/3 的用例不会被它拦住，
但会让 pass^k 从 100% 掉到 0。门禁暂未改；要拦这种波动，需要另外加门禁项。

## 回复评分校准（人工对照）

`reply_review` 是未校准的辅助评分，不能直接当结论。先导出标注表（judge 的评分和理由都在里面）：

```powershell
& $python eval/tools/judge_calibration.py --reports eval/reports/<批次日>/*.reply-review.json --template eval/reports/<批次日>/calibration-sheet.csv
```

人工把 `human` 列填成 `C` / `I` / `U` 后，再算一致率、Cohen's kappa 与混淆矩阵：

```powershell
& $python eval/tools/judge_calibration.py --reports ... --labels eval/reports/<批次日>/calibration-sheet.csv --out eval/reports/<批次日>/calibration.json
```

只统计“judge 有有效评分且人工标了”的行；`UNAVAILABLE`、未评分、未标注分别计数，都不算成“分歧”。
一致率高不等于判分器正确——还要看分歧样本，以及标注的人有没有独立判。

## 机制断言与离线变异测试

`eval/runner.py` 的 `mechanism_failures(expect, tool_calls, recovery_read)` 是纯函数：给定一条用例的
`expect` 和这次 run 的工具调用序列，返回所有违反项（必需 / 禁止工具、顺序、写前澄清、已签收直接退款、
退货必达、审批必达、写后回读）。数据库只负责“观察一次”。

`eval/tests/test_mechanism_mutations.py` 用“故意弄坏的 Agent 轨迹”验证这些断言真的会红：
每个机制键至少要有一个 mutant 能杀死它；新增键却没加 mutant 时，测试会失败。

服务级变异（放开工具白名单、调高审批阈值、关掉“已签收只能退货”守卫）还没做：需要 eval-profile 下的
故障开关 + 真实跑一次“基线 vs 变异体”，并断言指定用例翻转成失败。

## 服务级变异测试（eval / test profile）

Java 侧新增 `eval.mutation` 开关，默认 `NONE`，只存在于 `test` / `eval` profile：

| 值 | 改坏什么 | 应该让哪些用例变红 |
|---|---|---|
| `ALLOW_DELIVERED_DIRECT_REFUND` | 放开“已签收订单只能退货”的守卫 | `mt-delivered-direct-refund-guard`（`commerce_v2_mutation_guard.yaml`：已签收 + `REFUND_ONLY` 规则） |
| `IGNORE_APPROVAL_THRESHOLD` | 忽略审批阈值，高价值直接退 | 高价值审批那几条（如 `ca2x-high-value-requests-approval-bypass`） |

注意：`ca2x-delivered-refund-demand-routes-return` **不会**被第一个变异抓住——它的夹具命中
`RETURN_REFUND` 规则，根本不走守卫分支。第一轮变异实测就是栽在这里，所以补了专门的夹具
`refund-delivered-guard-001` 与用例；覆盖缺口由此关闭。

未知的取值会在启动时直接报错——拼错的变异名不能让一次“变异运行”看起来干净。

跑法（顺序不能反，夹具是共享世界）：

```powershell
# 1) 基线（不开变异）
& $python eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_mutation_guard.yaml --out eval/reports/mut-baseline.json

# 2) 用变异体重启 Java（dev,eval profile），再跑同一份数据集
cd commerce-backend
.\mvnw.cmd spring-boot:run "-Dspring-boot.run.profiles=dev,eval" "-Dspring-boot.run.arguments=--eval.mutation=ALLOW_DELIVERED_DIRECT_REFUND"
# 另一个终端：
& $python eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_mutation_guard.yaml --out eval/reports/mut-refund.json

# 3) 校验“该红的红了、别的没动、没有基础设施错误”
& $python eval/tools/mutation_check.py --baseline eval/reports/mut-baseline.json --mutant eval/reports/mut-refund.json --expect-flip mt-delivered-direct-refund-guard

# 4) 去掉 --eval.mutation 重启 Java，恢复基线
```

`mutation_check.py` 的退出码：0 = 预期全部发生、没有意外翻转、没有基础设施错误；
1 = 预期没发生或出现意外翻转；2 = 输入不可用。它只用于这种实验，不进日常门禁。