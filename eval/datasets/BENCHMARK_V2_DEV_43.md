# CommerceAgent v2 开发批次：43 条

这是旧 55 条 core 以外的扩集。五个数据集共 43 个不同 `scenarioId`，初始业务状态包括物流刚更新、规则明确拒绝、退款申请 `CREATED`/`PROCESSING`/`COMPLETED`/`REJECTED`、退货申请 `CREATED`、签收超过七日窗口、人工复核、审批及依赖故障。

43 条是**可执行规格**：首次全量运行（Repeat 1）已记录在 `PROJECT_PROGRESS.md`，Repeat 1 不构成稳定性结论。Inspect 的回复辅助评分与业务状态评分分开；退款申请状态 `COMPLETED` 也不能单独证明款项已经入账。

先编译并重启 Java `dev,eval` 后端，使新 fixture 生效；确认 Agent 和 PostgreSQL 已启动。共享 eval 数据库只运行一批，不并行重置。

```powershell
Set-Location 'E:\dddata\CommerceAgent'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\eval\run-v2-dev.ps1' -ValidateOnly
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\eval\run-v2-dev.ps1' -Repeat 1
```

脚本检查五个数据集哈希与 43 个 ID，顺序运行并在独立的时间戳目录存放 Inspect 汇总报告和 `score.json`；基础设施错误会阻止发布总分。稳定性复测可再运行 `-Repeat 3`，该次另建目录，与首轮结果分开。评分清单是 `benchmark_v2_dev_43.json`。

要同时收集回复辅助评分（不进通过率），加 `-Judge`：每条数据集会在报告旁多写一份 `<report>.reply-review.json`，批次结束合并成 `reply-review.json`，终端只列 `I` / `U` / 未评分的用例：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\eval\run-v2-dev.ps1' -Repeat 1 -Judge
```

脚本同时记录 Java/Agent 源码指纹、模型名和重复次数。后续优化前后比较时，把首次完整运行的目录传给 `-BaselineDir`；脚本要求 Java fixture、清单和重复次数一致，并由评分器逐条核对 43 个相同场景：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\eval\run-v2-dev.ps1' -Repeat 1 -BaselineDir 'E:\dddata\CommerceAgent\eval\reports\v2-dev-首次运行目录名'
```

[候选台账](commerce_v2_next_60_candidates.md) 原有 60 条规划索引，目前 11 条已落地，**余 49 条未实现**。写入后响应丢失需要服务端提交后、客户端收到响应前的真实传输故障；HTTP 503 属于明确的接口错误，不可冒充这一测试。
