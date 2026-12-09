# v2 开发批次：29 条可运行规格 + 60 条后续候选

29 条可运行规格来自 `benchmark_v2_dev_29.json` 的三个数据集：首批 7 条、跨分支 18 条、已有 `CREATED` 退款申请的 4 条。所有样本由 runner 分别重置共享 fixture；切勿并行运行。只有此前那条“明确不要申请退货”保护用例已单独实跑，这不是完整 29 条的成绩。

另外 [60 条候选](commerce_v2_next_60_candidates.md) 是需新 fixture / 故障注入的详细场景，**尚不能直接运行，也不计入分数**。它们覆盖原数据缺失的售后状态、时限边界、写后响应丢失、并发等；不得用同义问法或旧 fixture 伪造这些状态。

Java `dev,eval` 服务需重新编译并重启，以加载新加的 `refund-existing-created-001` fixture。之后执行：

```powershell
Set-Location 'E:\dddata\CommerceAgent'
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_novel_batch.json --out eval/reports/v2-novel-7.json
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_expansion_01.yaml --out eval/reports/v2-expansion-18.json
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_existing_refund.yaml --out eval/reports/v2-existing-4.json
& '.\agent-service\.venv\Scripts\python.exe' eval/tools/benchmark_score.py --manifest eval/datasets/benchmark_v2_dev_29.json --reports eval/reports/v2-novel-7.json eval/reports/v2-expansion-18.json eval/reports/v2-existing-4.json --out eval/reports/v2-dev-29-score.json
```

各组必须顺序执行。最后一步检查输入文件哈希、场景 ID、报告完整性和基础设施错误；有基础设施错误则不产生可比较的汇总分。首次运行前，这 29 条仍应称“可运行规格”，不要称已验证通过或优化后的基准。
