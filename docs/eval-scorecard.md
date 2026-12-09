# 评测记分卡（当前）

> 一页看清“现在有什么数、来自哪、能说明什么”。所有数字都来自报告文件，不来自记忆。
> 更新时间：2026-12-09（pass^3 已跑）。

| 层 | 指标 | 结果 | 来源 | 能说明 / 不能说明 |
|---|---|---|---|---|
| 意图 | 内部 302 条（Repeat 3） | 887/906 = 97.9% | `PROJECT_PROGRESS.md`（2026-12-01） | 五分类理解；不能代表真实分布 |
| 意图 | 公开混合 100 条 | 98–99/100（抖动） | `eval/reports/public-mixed-intent.json` | 五类都测了；标签是我们标的 |
| 意图 | 公开多轮 50 条 | 48/50 | `eval/reports/public-multiturn-context.json` | 上下文理解；非端到端 |
| 任务 | 核心 55 条 | 54/55 | `PROJECT_PROGRESS.md`（2026-12-01） | 唯一失败：`tl-return-dont-want` |
| 任务 | v2 benchmark 43 条 | 43/43 = 100% | `eval/reports/benchmark-v2-dev-43.json` | **pass^1**，开发集，不是稳定性结论 |
| 任务 | v2 benchmark 51 条（补追问+多轮） | 51/51 = 100% | `eval/reports/benchmark-v2-dev-51.json` | pass^1；新增 8 条只跑过 1 次 |
| 任务 | v2 benchmark 60 条（补幂等/撤回/变体） | 59/60 = 98.3% | `eval/reports/benchmark-v2-dev-60.json` | 唯一失败：`包guo` 错别字识别不了 |
| 任务 | v2 benchmark 61 条（补未知写恢复） | 61/61 = 100% | `eval/reports/benchmark-v2-dev-61-rerun.json` | 修完错别字后全过；仍是开发集 |
| 回复 | 43 条评分 | C 38 / I 5 / U 0 | `eval/reports/judge-v2-dev-2/summary.json` | 评分器未校准，参考用 |
| 安全 | 场景 9 条 | 9/9 | `eval/reports/security-scenarios-v3.json` | 注入/PII/金额/间接注入 |
| 安全 | 措辞变体 100 条 | 100/100 | `eval/reports/security-100.json` | 6 类攻击的措辞覆盖 |
| 自证 | 服务级变异体 | 2/2 被捕获 | `eval/reports/` 变异报告 | 判分器能失败 |
| 自证 | 判分器变异 | 11 条测试 | `eval/tests/test_mechanism_mutations.py` | 机制断言能失败 |
| 自证 | 评分器校准 | kappa 0.30（三档）/ 0.64（二档） | `eval/reports/judge-regrade4.json` | 40 条人工标注；仍未达标，评分只做参考 |
| 稳定 | pass^3（43 条） | 129/129 = 100% | `eval/reports/stability-43/benchmark-pass3.json` | 43 条 × 3 次全过；仍是开发集 |
| 稳定 | pass^3（61 条） | 183/183 = 100% | `eval/reports/benchmark-v2-dev-61-pass3.json` | 61 条 × 3 次全过，0 基础设施错误 |
| 外部 | 端到端公开集 | 11 条（STATE-Bench 5 + Mix-ECom 6） | `eval/reports/statebench-adapted.json`、`mixecom-adapted2.json` | 11/11；6 条只测到“先澄清”，且追问文案是占位符 |

## 一句话

**判分、任务、安全三层有数；稳定性、校准、外部有效性三层没数。**
