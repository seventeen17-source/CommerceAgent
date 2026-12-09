# CommerceAgent Core Benchmark v1

这套 **项目内 Benchmark** 只测 CommerceAgent 的业务状态，不引用 τ² Retail 原版模拟商城的客服分数。范围固定为 40 条基础业务 + 9 条多轮 + 6 条转人工，共 55 条。数据集及 SHA-256 在 `benchmark_core_v1.json` 中。主要 Score 是 `business_state` 的 `pass / graded`；基础设施错误单独记录，不计作 Agent 失败，也不能用于前后对比。Inspect 的 `reply_review` 是尚未校准的辅助观察，不能和业务 Score 相加。

## 现有成绩与正式基线

2026-12-03 历史三份报告 `20261203-162742-{task_level,task_level_multiturn,task_level_handoff}.json` 分别为 38/40、9/9、6/6，合计 **53/55 = 96.36%**，基础设施错误 0。这只是一次历史参考结果：三份报告没有把本 Benchmark 的数据哈希、模型、提示词、Java/Agent 版本和服务配置一起锁定，不能用作声称优化提升的严格基线。长对话的 5/5 是另一个显式 `clarification limits 10/10` 的环境，不能混入 55 条核心得分。

**正式基线已生成：** `eval/reports/core-v1-baseline-20261203-115859-156/`，`score.json` 为 **54/55 = 98.18%**，基础设施错误 0，三组分别 39/40、9/9、6/6，重复次数 1。唯一业务失败 `tl-return-dont-want`：Agent 返回 `WAITING_USER`、`intent=UNKNOWN`、`INTENT_UNKNOWN`，没有调用 `create_return_request`。这轮是修改意图提示词**之前**的基线；新增的“明确拒绝办理”诊断用例不计入核心 55 条。

正式 baseline 与候选版本应使用**同一份冻结数据集、同一模型与参数、同一 Java 业务规则和 fixture、同样的重复次数**；只改变要评估的 Agent 因素（例如意图提示词），并分别记录修改前后的 Agent 版本。保存运行版本、模型、参数、环境配置和 Inspect 日志路径。评测过程串行运行，避免共享 fixture 互相重置。新增加的两个 v2 案例尚未实跑，先单独作为诊断集，验证后再发布下一个 Benchmark 版本。

## 运行和 Score

推荐用一键入口，它会在运行前检查三个数据集的哈希，串行跑完 55 条，保存 `metadata.json`、三个批次报告以及 `score.json`。它仅记录模型名称、服务地址哈希和相关配置，不读取或输出 API Key 值。**先确认正在运行的 Java/Agent 服务已重启加载当前源码；源码指纹不能证明旧进程已更新。**

```powershell
Set-Location 'E:\dddata\CommerceAgent'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\eval\run-core-benchmark.ps1' -Stage baseline -Repeat 1
```

改完 Agent 后使用相同运行环境：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\eval\run-core-benchmark.ps1' -Stage candidate -Repeat 1
```

正式基线保存在带 UTC 时间戳的 `eval/reports/core-v1-baseline-*/`，候选报告保存在 `eval/reports/core-v1-candidate-*/`。候选运行默认选最近一个已完成的基线，也可用 `-BaselineDir 'eval/reports/core-v1-baseline-具体时间'` 指定。入口不会覆盖已有报告；候选运行检查 Java 业务源码指纹、数据集哈希和重复次数，并提示模型/已知配置项差异。若你有意比较模型或 Agent 配置变化，需要在结论里说明这一因素。未知的运行进程状态、未被记录的环境变量仍需人工核实。

若只想单独跑一个数据集，以下是等价的底层命令：

在项目根目录、PostgreSQL/Java `dev,eval`/Agent 都运行时，先各跑 1 次以建立可用基线：

```powershell
$py = '.\agent-service\.venv\Scripts\python.exe'
& $py eval/inspect_tasks/run.py --dataset eval/datasets/dev/task_level.yaml --out eval/reports/core-v1-baseline-basic.json
& $py eval/inspect_tasks/run.py --dataset eval/datasets/dev/task_level_multiturn.yaml --out eval/reports/core-v1-baseline-multiturn.json
& $py eval/inspect_tasks/run.py --dataset eval/datasets/dev/task_level_handoff.yaml --out eval/reports/core-v1-baseline-handoff.json

& $py eval/tools/benchmark_score.py --reports eval/reports/core-v1-baseline-basic.json eval/reports/core-v1-baseline-multiturn.json eval/reports/core-v1-baseline-handoff.json --out eval/reports/core-v1-baseline-score.json
```

做完一次 Agent 修改后，以**相同用例、环境和 `--repeat`**产出 `core-v1-candidate-{basic,multiturn,handoff}.json`；比较：

```powershell
& $py eval/tools/benchmark_score.py `
  --baseline eval/reports/core-v1-baseline-basic.json eval/reports/core-v1-baseline-multiturn.json eval/reports/core-v1-baseline-handoff.json `
  --reports eval/reports/core-v1-candidate-basic.json eval/reports/core-v1-candidate-multiturn.json eval/reports/core-v1-candidate-handoff.json `
  --out eval/reports/core-v1-comparison.json
```

Score 显示通过数/有效尝试数、百分比、提升或退步的百分点及用例 ID。`--repeat 3` 可用于更稳定的结论，但 baseline 与 candidate 必须都采用 3 次；单次结果只能视为初步观察。计分脚本验证数据集当前哈希、每套用例完整性、重复次数和基础设施失败；**不会自动证明模型与服务配置相同**，运行记录仍须由操作者保存。

先检查“新增通过”和“新增失败”两边，以及安全场景是否出现越权/重复写入。只有总分上升且关键安全用例没有退步，才可描述为本 Benchmark 上的改进。独立保留集尚未制作和冻结，不能把开发集结果称作独立泛化成绩。
