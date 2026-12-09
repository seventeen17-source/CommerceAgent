# CommerceAgent v2：37 条可执行规格

四组数据集共 37 个不同场景 ID：原先 25 条、新建的 `CREATED` 退款申请 4 条，以及新建的 `CREATED` 退货申请和 `PROCESSING` 退款申请各 4 条。旧 55 条 core 单独计分；[候选台账](commerce_v2_next_60_candidates.md) 原始 60 条中已有 6 条迁入可执行集，余下 54 条仍需状态/故障注入，**不计入 37 条，也不算通过**。

运行前必须编译并重启新的 Java `dev,eval` 服务，确认其包含 `refund-existing-created-001`、`refund-existing-processing-001` 和 `return-existing-created-001`。数据库是共享的；**顺序执行**这四组，runner 会为每条用例重置 fixture。

```powershell
Set-Location 'E:\dddata\CommerceAgent'
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_novel_batch.json --out eval/reports/v2-novel-7.json
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_expansion_01.yaml --out eval/reports/v2-expansion-18.json
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_existing_refund.yaml --out eval/reports/v2-existing-refund-4.json
& '.\agent-service\.venv\Scripts\python.exe' eval/inspect_tasks/run.py --dataset eval/datasets/dev/commerce_v2_existing_states.yaml --out eval/reports/v2-existing-states-8.json
& '.\agent-service\.venv\Scripts\python.exe' eval/tools/benchmark_score.py --manifest eval/datasets/benchmark_v2_dev_37.json --reports eval/reports/v2-novel-7.json eval/reports/v2-expansion-18.json eval/reports/v2-existing-refund-4.json eval/reports/v2-existing-states-8.json --out eval/reports/v2-dev-37-score.json
```

最终评分会验证固定数据集哈希、37 个 ID、各组报告完整性与基础设施错误。任何基础设施错误都阻止计算总分。首次完整运行用于检查新用例是否与 Java 事实一致，再固定为新的开发基线；目前**没有 37 条的实跑成绩**。`CREATED`、`PROCESSING` 均不是支付清算证明，回复质量需与业务状态分开看。
