# Contract Notes: Eval Case Shape

评测用例与结果的逻辑契约。物理文件可继续用 YAML/JSON；跑批入口原定为 Inspect AI Task，2026-12-02 起改为仓库自己的 `eval/runner.py`（`research.md` 决策 3 的修订），同日晚又加了 Inspect AI 作为第二个入口（再修订）；两个入口读同一份用例，判分语义不变。

## 1. Case document

最小字段：

```yaml
cases:
  - caseId: refund-logistics-001
    scenarioId: us1-happy-paraphrase-01   # 可选，稳定对外名
    datasetVersion: v1
    user: customer-001                      # 或由实例化模板生成
    fixture:
      template: refund-logistics-001
      instanceKey: "{{attempt}}"            # 用于隔离资源 id；可空=兼容旧固定世界
    turns:
      - "我的订单物流不动了，要退款"
    repeat: 3
    expect:
      refundsForOrder: 1
      refundStatuses: [CREATED]
      # 机制断言沿用 002 runner 已有键名
```

多轮：

```yaml
    turns:
      - "帮我看看 order-001 到哪了"
      - "那我要退货"
    expect:
      returnsForOrder: 1
      writeToolForbiddenBeforeTurn: 2   # 语义：第二轮完成前禁止资金写；实现时可拆成阶段断言
```

## 2. Attempt result

每条 attempt 至少产出：

| 字段 | 说明 |
|---|---|
| `caseId` / `scenarioId` | 用例 |
| `attempt` | 从 1 起 |
| `kind` | `pass` \| `fail` \| `infrastructure` |
| `detail` / `reasons` | 人类可读 |
| `runId` | 若已创建 |
| `tokenTotals` | 可选 |

聚合：按 `kind` 计数；`infrastructure` 不得并入模型通过率分母（与现 `runner.py` 退出码 2 口径一致）。

## 3. Compare two result sets

输入：baseline 结果、candidate 结果（同 `datasetVersion` 或显式声明可比）。

输出每用例一类：

- `newly_passed`
- `newly_failed`
- `still_failing`
- `flaky`（同版本多 attempt 既有 pass 又有 fail）
- `unchanged_pass`

## 4. Fixture isolation rule

- Reset 只能清理本 `instanceKey`（或显式资源 id 列表）相关业务行
- 不得再依赖“删除全部 `after_sales_rules` + 固定全局 order 列表”作为默认可并行策略
- 抢锁 / 重置 404 / 后端非 eval profile → `infrastructure`

## 5. Scorer authority

- 主 oracle：`commerce.*` 权威状态（refund / return / approval / support ticket）
- 机制断言：`agent.tool_executions` 与 terminal reason
- LLM Judge：本 feature 不做资金/资格裁判
