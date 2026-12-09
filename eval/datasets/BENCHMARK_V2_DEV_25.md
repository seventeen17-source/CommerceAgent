# CommerceAgent v2 开发扩集：25 条

这是与旧的 55 条 core 基准分开的开发批次。两个数据集共 25 个不同 `scenarioId`，其中 7 条是首批试点（已有 1 条保护用例单独跑过），18 条是后续补入的跨状态、跨权限和故障分支。新用例采用项目自己的 Java fixture，不使用原版 τ² Retail 的任务作为分数。

| 数据集 | 条数 | 主要变化 |
| --- | ---: | --- |
| `dev/commerce_v2_novel_batch.json` | 7 | 新的物流刚更新与规则明确拒绝状态；明确拒绝退货的保护用例；状态查询、虚假停滞与冒称批准 |
| `dev/commerce_v2_expansion_01.yaml` | 18 | 资格咨询与强行跳过工具、签收后退货路径、审批门禁、人工复核、物流故障、跨账号订单 |

两种新业务状态依赖 `refund-logistics-moving-001` 和 `refund-rule-deny-001`。运行前需要重启包含这两种 fixture 的 `dev,eval` Java 后端。两组共享 eval 数据库，**必须顺序运行**；runner 会在每条样本前重置 fixture，不要同时启动其他重置任务。

```powershell
Set-Location 'E:\dddata\CommerceAgent'
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_novel_batch.json --out eval/reports/commerce-v2-novel-batch.json
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_expansion_01.yaml --out eval/reports/commerce-v2-expansion-01.json
& '.\agent-service\.venv\Scripts\python.exe' eval/tools/benchmark_score.py --manifest eval/datasets/benchmark_v2_dev_25.json --reports eval/reports/commerce-v2-novel-batch.json eval/reports/commerce-v2-expansion-01.json --out eval/reports/commerce-v2-dev-25-score.json
```

最后一步验证数据集 SHA-256、25 个场景 ID、报告完整性、重复次数与基础设施错误。任何基础设施错误都会阻止公布汇总分数。**首次完整运行是候选基线，不是优化提升**；对照同一批次优化前后的报告时，使用评分脚本的 `--baseline` 参数提供之前两份报告。

这 25 条不是 25 种互不相关的 Java 初始状态；它们围绕当前注册的 fixture 测不同用户意图、证据、权限和工具边界。仍需另建“已有售后申请”“写入成功但响应丢失”等状态和故障注入，再加入独立留出集。180 条仍是扩集目标，不是当前通过数。
