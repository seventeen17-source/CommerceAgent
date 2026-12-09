# Tau2 Retail → CommerceAgent

完整原题范围与逐条接入差距见 [TAU2_FULL_COVERAGE.md](TAU2_FULL_COVERAGE.md)，包括本机版本全部 114 条原题。下面六条仅为早期简化样例，不代表原版可执行覆盖；完整来源另存 `tau2_retail_full_source.json`，不能直接传给现有项目格式的 `--dataset`。

这是 **CommerceAgent 的公开场景改编开发集**，不是原版 Tau2 Benchmark，也不是独立保留测试集。六条案例来自三个原始任务（46、48、50）；同源变体不能当作六个独立原始任务统计。

## 数据与边界

- `tau2_retail_adapted.json`：现有 `runner.load_cases` 可直接读取的 JSON（兼容 YAML loader）。
- `tau2_retail_source.json`：安装包中的三条完整原始记录快照；来源是 `inspect-evals==0.30.0` 的 `tau2/data/domains/retail/tasks.json`。
- 每条 `source` 保留原任务编号、原文件 SHA-256、快照 SHA-256、URL、保留目标和改编差异。完整 case 会进入 Inspect `metadata.case`。
- 登录身份改为项目测试用户；订单、商品、工具和业务政策按 Java 测试夹具执行。固定中文轮次替代模型用户模拟器，不额外调用用户模型。
- 未覆盖：商品级部分退货、换货、取消/恢复订单、支付方式选择、退款金额、到账时限、官方用户模拟器和完整政策遵循。不能将此集成绩与官方排行榜比较。
- 商品线索案例核对目标订单 order-101 的业务结果；现有 runner 不提供逐订单预期映射，尚不能据此声称所有其他订单都被证明零写入。
- 进度与验收见 `PROJECT_PROGRESS.md`；安装 Inspect Evals 本身不会替换 CommerceAgent 的模型或工具。

| 案例后缀 | 原任务 | 验证点 |
|---|---|---|
| 46-order-correction | 46 | 错号时零写，纠正后创建退货申请 |
| 48-defective-return | 48 | 已签收商品不好用，明确退货，禁止直接退款 |
| 48-product-clarification | 48 | 先追问商品，再按耳机线索办理目标订单 |
| 48-inquiry-no-action | 48 | 尚未决定退货，只查订单，零写入 |
| 50-human-request | 50 | 明确转人工，工单与审计均存在 |
| 50-human-after-question | 50 | 等待补充后要求人工，终止追问并交接 |

## 离线检查（不调用模型或业务服务）

在仓库根目录：

```powershell
& .\agent-service\.venv\Scripts\python.exe -m pytest eval/tests/test_public_retail_dataset.py -q
```

## 真实执行（仅在用户明确要求跑时）

依赖与原有任务级评测相同：数据库、带 eval profile 的 Java 后端和 Agent 服务。复用批次互斥锁与串行 fixture reset，不能与另一批共用数据库的评测重叠。

先跑一条：

```powershell
& .\agent-service\.venv\Scripts\python.exe eval/inspect_tasks/run.py --dataset eval/datasets/public/tau2_retail_adapted.json --case tau2-retail-48-defective-return --out eval/reports/tau2-retail-adapted-smoke.json
```

六条各一次：

```powershell
& .\agent-service\.venv\Scripts\python.exe eval/inspect_tasks/run.py --dataset eval/datasets/public/tau2_retail_adapted.json --out eval/reports/tau2-retail-adapted.json
```

如需辅助回复评价，显式追加 `--judge-from-agent-config`，会增加裁判调用。主评分仍来自业务事实；裁判不决定退款/退货资格。日志仍写入 `eval/reports/inspect`，用现有 Inspect View 打开新记录，案例 ID 以 `tau2-retail-` 开头。

## 来源与许可

原项目：[Sierra Research tau2-bench](https://github.com/sierra-research/tau2-bench)。Inspect 安装包 README 指向的参考修订为 `377cecff73b873e63430a0acfce00e0eff024855`；本次直接提取本机安装包记录，未另行证明其字节与上游该提交相同，因此可复现依据以安装包版本和内容哈希为准。

原始数据及改编保留 MIT 许可，见 `LICENSE.tau2.txt`。上游身份和订单号只是原始合成案例中的数据，不作为 CommerceAgent 的凭证或真实输入。
