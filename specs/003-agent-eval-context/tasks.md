# Tasks: Agent Eval Context & Metering

**Input**: Design documents from `specs/003-agent-eval-context/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: 本 feature 以可复现 Eval / 计量验收为主，关键路径必须带自动化测试。

**Organization**: 按 User Story 分组；编号从 **T110** 起（接续 002 口头 Infra 序列，以本文件为准）。

## Format: `[ID] [P?] [Story] Description`

- **[P]**：可并行（不同文件、无未完成依赖）
- **[Story]**：US1…US5 对应 spec 用户故事
- 描述中含确切路径

---

## Phase 1: Setup

**Purpose**: 分支与文档入口对齐，不改业务代码

- [x] T110 Confirm branch tip vs `origin/dev/002-commerce-after-sales-mvp`；决定是否先合入 `feat/operator-run-read`（T096/T098）后再改计量 —— **2026-11-30 用户决定先合**：本地 dev fast-forward 至 `fbfa1b6`，本分支变基其上；尚未推送
- [ ] T111 [P] 在 `docs/devlog/YYYY-MM-DD.md` 记录 003 立项、四项拍板与代码缺口证据
- [ ] T112 [P] 更新 `eval/datasets/dev/manifest.json` 注释/索引说明：后续 case 形状见 `contracts/eval-case-shape.md`（尚不扩样本）

---

## Phase 2: Foundational

**Purpose**: 所有故事共用的计量与记录模型骨架（先能存，再接线）

**⚠️ CRITICAL**: US1 实现前完成本阶段

- [ ] T113 定义 `ModelCallRecord`（或等价）与写入接口于 `agent-service/app/trace/`（对齐 `data-model.md`）
- [ ] T114 [P] 若需新表/新列：Flyway migration 落在 `commerce-backend/src/main/resources/db/migration/`（仅 agent schema 变更时按既有 migration 归属执行）
- [ ] T115 [P] 扩展 `agent-service/app/llm/openai_compatible.py`：解析 provider `usage`，失败路径有类型化错误且不丢调用关联
- [ ] T116 单元测试：假 HTTP 响应带/不带 usage → `agent-service/tests/unit/test_openai_compatible_usage.py`

**Checkpoint**: client 能返回 usage；store 能写 ModelCallRecord（可先不接主链）

> **2026-11-30 收敛（T153）**：T113–T116 与 US1 的 T117–T120 由既有 `agent.llm_calls`（V010–V018）+ `on_usage` 接线 + `agent.v_run_cost` 取代，不再实现；现状见 `data-model.md` §3。T121–T123 仍有效。

---

## Phase 3: US1 — Metering & observability (P1) 🎯 MVP

**Goal**: 每次模型调用有脱敏摘要、token、耗时；Run 级 token 累加；可对齐工具时间线

**Independent Test**: 一条成功退款 Run，不看源码能复述模型调用次数与总 token

### Tests

- [ ] T117 [P] [US1] 单测：usage 累加到 run 投影列（`agent-service/tests/unit/`）
- [ ] T118 [P] [US1] 集成测：真库写入 ModelCallRecord 并可按 `run_id` 列出（`agent-service/tests/integration/`）

### Implementation

- [ ] T119 [US1] 在 `drive_graph` / 理解与证据路由调用点记录 ModelCallRecord（`agent-service/app/agent/`）
- [ ] T120 [US1] 成功调用后累加 `agent.agent_runs.input_tokens` / `output_tokens`（`agent-service/app/trace/store.py`）
- [ ] T121 [P] [US1] 可选：Langfuse generation 关联 `external_trace_id`（失败不得阻断主链）
- [ ] T122 [US1] 按 `contracts/metering-and-turns.md` 判断是否升 `agent-api` 版本；若对外暴露计量字段则同步契约与测试
- [ ] T123 [US1] 用 Flow Playground 或脚本跑 1 条 live 路径，按 `quickstart.md` P1 勾验收

**Checkpoint**: SC-001 可局部验证；MVP 可演示

---

## Phase 4: US2 — Scalable eval (P2)

**Goal**: 夹具实例隔离；Inspect 接入；repeat / 多轮 case 形状；infra 分桶；结果可 diff

**Independent Test**: 两世界串行各 3 次；互不串基线；infra 失败不计入通过率

### Tests

- [ ] T124 [P] [US2] Java：实例隔离 reset 不清理他实例订单/规则命名空间（`commerce-backend/.../fixture/` + 集成测）
- [ ] T125 [P] [US2] Python：scorer/result 聚合区分 `infrastructure`（`eval/tests/`）

### Implementation

- [ ] T126 [US2] 改造 `FixtureLoader` / registry：按 `instanceKey` 或资源 id 列表清理与播种（禁止默认可并行的整表删规则）
- [ ] T127 [US2] 扩展数据集形状（`turns` / `repeat` / `fixture.instanceKey`）于 `eval/datasets/dev/` 至少 2 个样例
- [ ] T128 [US2] 按 `contracts/eval-adapter.md` 实现 Inspect Task/Solver/Scorer：`FixtureEnv.reset` → `AgentUnderTest.run_attempt`（`/runs` + 可选 `/input`）→ `BusinessStateScorer`；隔离完成前强制串行 —— **2026-12-02 不做**（T163：本阶段不接 Inspect，见 `research.md` 决策 3 的修订）—— **2026-12-02 晚重新打开，代码已写、未验收**（再修订）：`eval/inspect_tasks/`（`mapping.py` 词汇翻译、`commerce.py` 组装 Task、`run.py` 入口，持有世界锁、`max_samples=1`），做成薄适配：Solver 调现有 `runner._attempt` 跑完整次尝试，Scorer 只翻译结论，没有按契约拆成 `FixtureEnv` / `AgentUnderTest` / `BusinessStateScorer` 三块；token 取自 `agent.v_run_cost`，作为第二个分数。证据：`eval/tests/test_inspect_adapter.py` 12 条（其中 5 条经真实 `inspect_ai.eval` 调用、Agent 用替身，1 条走完入口脚本 `main()`），`eval/tests` 共 79 passed。入口里有一处针对 0.3.294 的防护（`GIT_ENV`）：Inspect 记录 git 版本时按控制台代码页解码 `git status` 输出，本机有中文文件名且 `core.quotePath=false`，不加防护会在第一条用例前崩溃；有测试钉住，去掉防护该测试在本机失败。**未勾选的原因：没有在真实服务和真实模型上跑过任何一条用例**；模型打分未接
  - **2026-12-03 追加实现证据**：`eval/inspect_tasks/judge.py` 接入可选辅助回复评分，CLI 以 `--judge-model` 开启；读取 runner 已观察业务快照，独立记录 C/I/U，不注册汇总指标，不改业务门禁。新增离线用例尚因 Python 启动权限未执行；定点静态检查通过，真实模型未跑、未人工校准，T128 继续不勾。细节见 `docs/devlog/2026-12-03.md`。
- [ ] T129 [US2] 结果落盘 + `compare`（newly_passed / newly_failed / still_failing / flaky）
- [ ] T130 [US2] 扩样本至 ≥40 条（改写/边界/对抗；每条有业务期望）；稳定子集 `repeat: 3`
- [x] T131 [US2] 锁定 Inspect 依赖版本到可复现安装方式（`eval/` 或独立 `pyproject`，避免污染 agent-service 门禁范围前先写明） —— **2026-12-02 不做**（同 T128）—— **2026-12-02 晚已做**：`inspect-ai==0.3.294` 锁在 `agent-service/pyproject.toml` 的 `eval` 依赖组与 `uv.lock`（安装：`uv sync --group eval`）。放在这里而不是独立 `pyproject`，是因为评测一直用这个解释器跑并要读 Agent 的配置；它不是运行时依赖，默认 `uv sync` 不装。锁文件只新增包，原有包版本无一变化（`git diff -U0 -- uv.lock` 中 `-version` 行为 0）。CI 的数据集检查不装它，相关测试自动跳过

**Checkpoint**: SC-002 / SC-003；为 P3 提供回归网

---

## Phase 5: US3 — Conversation turns + intents (P3)

**Goal**: 有序 turns；五类意图；每轮重识别；中途改意图不误写资金

**Independent Test**: 先查物流再退货；等待补充时改查订单

### Tests

- [ ] T132 [P] [US3] `AgentState.turns` 与 `advance` 校验单测
- [ ] T133 [P] [US3] `/input` 追加 turn、超长 422、终态不可续聊
- [ ] T134 [US3] 路由：查询类意图禁止资金写 Tool

### Implementation

- [ ] T135 [US3] 扩展 `RequestIntent` 与理解 prompt（`request_understanding.py` / `openai_request_understanding.py`）
- [ ] T136 [US3] 状态与节点：turns 驱动 UNDERSTAND；`user_request` 降为最新文本或派生视图
- [ ] T137 [US3] 查询路径节点/路由：订单读、物流读，无写
- [ ] T138 [US3] 契约升版（intent / clarification 若有语义变更）+ 至少 5 条多轮 eval case
- [ ] T139 [US3] 回归：US2 数据集在意图扩展后重跑，记录 diff

**Checkpoint**: SC-004

---

## Phase 6: US4 — Compression (P4)

**Goal**: 超预算先裁剪后可选摘要；结构化事实不经模型重写；on/off 对比

**Independent Test**: 长对话集稳定通过集零回退；线索在被省略轮次里的用例仍落到同一单；token 按实测报告（SC-005 于 2026-12-02 修订，原为“token ≥30% 下降”）

### Tests

- [ ] T140 [P] [US4] 裁剪策略单测：保留最近 K 轮；工具投影白名单
- [ ] T141 [US4] 摘要允许列表：注入凭据/伪造退款成功必须拒绝

### Implementation

- [ ] T142 [US4] 按 `contracts/compression-policy.md` 实现 `agent-service/app/agent/compression.py`：① redact → ② project tools → ③ trim → ④ optional summarize；C 层字段禁止模型写回
- [ ] T143 [US4] 接线到驱动：超预算触发；失败 → 澄清或 SAFE_STOP
- [ ] T144 [US4] 压缩 on/off 对比集 + 报告（依赖 P1 token）
- [ ] T145 [US4] 更新 `quickstart.md` P4 命令与通过标准；单测覆盖 compression-policy §6 五条

**Checkpoint**: SC-005

---

## Phase 7: US5 — Bad-case closed loop (P5)

**Goal**: ≥10 条失败归因；单点修改；逐用例回归 diff

**Independent Test**: 改进记录含分类表 + 改前改后 diff

- [ ] T146 [US5] 从 P2/P3 失败中整理 ≥10 条：首错步骤、类别、证据（文档可放 `docs/devlog/` 或 `eval/reports/`）
- [ ] T147 [US5] 单点修改（prompt / 路由 / 工具边界 / 数据集之一）
- [ ] T148 [US5] 全量回归 + compare；确认目标类下降且无无解释新失败
- [ ] T149 [US5] 面试叙事一页：问题 → 证据 → 改动 → 数字（链到产物）

**Checkpoint**: SC-006

---

## Phase 8: Polish

- [ ] T150 [P] `PROJECT_PROGRESS.md` 收口本 feature 当前任务/Gate（不复制全部 tasks）
- [ ] T151 [P] 确认 `eval/` 是否纳入 ruff 范围或单独格式债任务（历史债不偷偷重排）
- [ ] T152 按 `quickstart.md` 通跑 P1–P5 验收清单

---

## Dependencies

```text
T110–T112 Setup
    → T113–T116 Foundational
        → US1 T117–T123  (MVP)
            → US2 T124–T131
                → US3 T132–T139
                    → US4 T140–T145
                        → US5 T146–T149
                            → Polish T150–T152
```

- US2 的夹具改造与 Inspect 骨架可在 US1 后期并行，但 **对比验收依赖 US1 token**
- US4 强依赖 US1 + US3
- US5 强依赖 US2 结果产物

## Parallel examples

```text
# Foundational
T114 migration || T115 client usage parse
T116 tests after T115

# US1
T117 || T118 tests
T121 Langfuse optional || T120 run token accumulate
```

## MVP

1. Setup + Foundational  
2. US1 计量（T117–T123）  
3. **停下验收** 再进 US2  

## Notes

- 不把 LLM Judge 当资金 oracle  
- 独立 harness 仓 / Multi-Agent / SaaS 不在本 tasks  
- Java 改动必须走 Spotless → 定点测 → `mvnw.cmd clean verify`

---

## Phase 9: Convergence

**Assessed 2026-11-30 against `dev/002-commerce-after-sales-mvp` @ `40f321b`**（已含 `feat/agent-llm-metering`：`agent.llm_calls` / `eval_calls` / `v_run_cost`、`eval/stability/`、`eval/tools/gate.py`、`task_level*.yaml`）。T113–T121 的计量设计写于该分支合入之前，以下任务以现有代码为准收敛；被取代的自写实现存档于分支 `archive/003-own-model-metering`。

- [x] T153 把 `data-model.md` §3 与 `contracts/metering-and-turns.md` 从 `agent.model_calls` / `ModelCallRecord` 改为描述既有 `agent.llm_calls`（V010–V018）与 `on_usage` 接线；在本文件注明 T113–T116、T118–T120 由其取代 per plan: storage decision, FR-001 (contradicts)
- [x] T154 `FixtureLoader.reset` 对 `audit_logs` / `approval_requests` / `support_tickets` / `after_sales_rules` 整表删除，改为按实例资源清理与播种 per FR-005 (missing) —— **2026-11-30 决定走方案 C**：不按实例改名空间（规则表全局按品类匹配，隔离规则要改 Java 生产匹配逻辑），改为把“一库一批”变成硬约束：`eval/world_lock.py` 会话级 advisory lock，`runner.py` 整批持有，第二批以 infrastructure / 退出码 2 拒绝；`eval/tests/test_world_lock.py` 4 passed；真实双进程演练通过。真正并发见 T166
- [x] T155 在 `AgentState` 中以有序 turns 保存对话，`/input` 追加 turn per FR-008 —— 证据：`AgentState.turns` + `append_user_turn`，`user_request` 必须等于各轮拼接（`turns_and_request_agree`）；`tests/unit/test_runs_wiring.py`、`tests/integration/test_run_api.py`
- [ ] T156 `RequestIntent` 目前只有 `REFUND_REQUEST` / `UNKNOWN`，扩展为退款、退货、物流查询、订单查询、未知 per FR-010 (partial：`LOGISTICS_INQUIRY` / `ORDER_INQUIRY` 已加并接线，只读、不进资格判定；**2026-12-01 新增 `AFTER_SALES_INQUIRY`**（问 / 催退款退货进度，只读一次 `get_after_sales_status`，守卫只对该意图放行），`tests/unit/test_multi_turn_intent.py` + `test_evidence_routing.py`，多轮 `mt-after-sales-inquiry` / `mt-withdraw-then-progress` 各 3/3；**退货未单列**——退货今天走 `REFUND_REQUEST`，退款还是退货由 Java 资格判定决定，单列不改变行为但会使已标注的理解数据集失效，留到标注口径确定后再做)
- [x] T157 每个用户 turn 重新理解意图；中途改意图在下一决策边界生效且不完成新意图未授权的资金写 per FR-009, FR-011 —— 证据：`render_conversation` / `effective_intent` / `keep_facts_drop_authorisation`；`tests/unit/test_multi_turn_intent.py`（29）；`mt-withdraw-then-logistics`、`mt-withdraw-only` 各 3/3
- [x] T158 实现 `agent-service/app/agent/compression.py`（redact → project tools → trim → optional summarize，结构化事实只做确定性投影）并接入驱动 per FR-012, FR-013 —— **2026-12-01**：采用“存全量、只压送给模型的视图”，不接摘要模型，**默认关闭**（`CONTEXT_COMPRESSION_ENABLED`），形状见 `contracts/compression-policy.md` §7。调用链：`Settings.context_compression` → `runs.py` → `wiring.build_agent_graph` → `GraphDeps.compression` → `understand` 节点。证据：`tests/unit/test_compression.py`（35）；pytest 765 passed、7 skipped。**开启后的真实模型评测未跑**，属 T159
- [x] T159 同一长上下文数据集上做压缩 on/off 对比，报告 token 与业务通过率 per FR-014, SC-005 (partial) —— **2026-12-02 完成对比**：改写后的数据集 5 条 × 3 次，关 15/15、开 15/15，逐条 5 条 `still_passing`；输入 token 合计 97620 对 96004（少 1.7%），被裁剪的第 5、6 轮理解调用各少约 5%；开启时两条线索用例 6/6 靠 run 记住的线索确认到同一单。**SC-005 同日修订**（用户决定，见 `spec.md` Clarifications）：原文“至少低 30%”实测达不到（固定系统提示词占输入的绝大部分），改为“不降低通过率 + 线索用例仍落到同一单，token 按实测报告”；按修订后的标准，这次对比的三项都成立，样本是 5 条 × 3 次。**不得对外写“压缩节省 30%”或任何高于实测的数字**；报告 `eval/reports/longctx-v2-{off,on}.json`，分析见 `docs/devlog/2026-12-02.md`。以下为此前的过程记录 —— **2026-12-01**：数据集 `eval/datasets/dev/task_level_longcontext.yaml`（5 条）已写，默认预算下必触发省略由 `tests/unit/test_compression.py::TestLongContextDataset` 钉住；首次对比已跑（5 条 × 1 次，`AGENT_MAX_STEPS=40`）：关 3/5、开 5/5；被裁剪的理解调用输入 token 少 5%–7%，run 合计持平（31712 vs 31770）。样本只有 1 次，且通过率差别来自理解提示词的一个弱点被遮住而非压缩本身，**SC-005 不可据此宣称**；报告 `eval/reports/longctx-{off,on}.json`，分析见 `docs/devlog/2026-12-01.md`。**同日 22:15 改写 A 组两条用例**（去掉“先收回、后又要退”，第一轮只给线索），`TestLongContextDataset` 仍通过；2026-12-02 改写的两条在压缩关闭时各跑 1 次，2/2（`docs/devlog/2026-12-02.md`）；压缩开启与全量对比未跑，上面的 3/5、5/5 是旧用例的数字
- [x] T160 `eval/tools/gate.py` 只判通过率掉幅与“由过转挂”，补逐用例四分类 newly_passed / newly_failed / still_failing / flaky per FR-015, SC-003 (partial) —— **2026-12-01**：新增 `classify`（另含 still_passing / added / removed）与 `--diff-out`；只报告、不改变门禁判定；`eval/tests/test_gate.py` +4。仅适用于产出 `cases[{scenarioId, passed, total}]` 报告的入口（`stability/understanding.py`、`stability/tool_choice.py`），任务级 `runner.py` 见 T167
- [x] T161 `task_level_multiturn.yaml` 仅 3 个场景且都是“先澄清再继续”，补到 ≥5 个并含中途改意图 per SC-004 —— 证据：现 5 个多轮场景，其中 2 个中途改意图；`--repeat 3` 全部 3/3
- [ ] T162 `task_level.yaml` 39 个场景无物流查询 / 订单查询用例，T156 后补齐 per SC-002 (partial：任务级 `mt-logistics-inquiry`、`mt-order-inquiry` 各 1 条，放在 `task_level_multiturn.yaml`；理解层已按新意图重标 5 条并新增 `infra_understanding_inquiry.yaml` 22 条，口径写在该文件头部；任务级覆盖面仍薄)
- [x] T163 `eval/` 内无 `inspect_ai` 引用；基于既有 runner / distributed / gate 重新判断 Inspect 适配是否仍值得做，结论写回 `research.md` per plan: eval framework decision (partial) —— **2026-12-02 结论：本阶段不接**（用户确认）。重复跑、多轮、基础设施分桶、逐用例对比已由自有 runner / gate 提供；并发调度在“一库一批”下用不上。结论与重新打开的条件写在 `research.md` 决策 3 的修订；`spec.md`（Clarifications、Assumptions）、`plan.md`、`quickstart.md`、`contracts/eval-adapter.md`、`contracts/eval-case-shape.md` 同步；T128 / T131 标为不做。Inspect 当前版本的能力未对照官方文档核对。搜索：`rg -i "inspect_ai|inspect_tasks" eval agent-service` 无匹配 —— **2026-12-02 晚被用户推翻**：结论改为“接一层薄适配作为第二个入口，现有 runner / gate 不迁移”，写在 `research.md` 决策 3 的再修订；实现与验收状态见 T128、T131
- [x] T164 `agent.llm_calls` 无步骤序号（只能按 `created_at` 对齐工具时间线），输入侧只存 `request_sha256` 而非脱敏摘要；判断是否满足“可对齐时间线 + 脱敏输入摘要”，不满足则补 per FR-001 (partial) —— **2026-12-02 判断：两项都不满足，已补**。`V019__llm_call_step_and_input_shape.sql`：`step_index`（与 `tool_executions.step_index` 同一计数）、`system_prompt_sha256`、`user_prompt_chars`、`turns_shown` / `turns_omitted`，另加视图 `agent.v_run_timeline`；不存提示词原文。写入链：`understand` / `decide_evidence` 节点用 `llm_call_site(...)` 声明调用点 → `RunSession.record_llm_call` 读 `current_llm_call_site()` → `PostgresRunStore.record_llm_call(site=)`；提示词哈希与字符数由 `OpenAICompatibleJsonClient` 在每次上报时盖上（失败调用同样有）。证据：`tests/unit/test_llm_call_site.py`（8）、`test_openai_compatible_model.py` +2、`tests/integration/test_trace_store.py::test_llm_calls_and_tool_calls_line_up_by_step`；pytest 845 passed 12 skipped，ruff / mypy 通过；Java `clean verify` 236 tests BUILD SUCCESS。**未做**：真实模型上的 run 没有跑过，新列在真实 run 里的取值未观察；V019 之前的行这些列为空；运营读 Trace 的接口与页面没有展示新列
- [ ] T165 核对 `docs/devlog/2026-11-25.md` 的 prompt 前后对比是否满足“单点修改 + 逐用例 diff”；不满足则按 T146–T149 补一轮 per SC-006 (partial)
- [x] T167 任务级 `eval/runner.py` 没有 `--repeat` 与 `--out`（只打印控制台），补上并产出与 `gate.py` 同形状的报告，任务级用例才能进四分类 diff 与 flaky 统计 per FR-006, FR-015, SC-003 (missing) —— **2026-12-01**：`eval/task_report.py` + `--repeat` / `--out`；infrastructure 不计入分母；`eval/tests` 67 passed；真实全量 39×3 见 `docs/devlog/2026-12-01.md`
- [x] T168 **2026-12-01 完成**：`understand` / `decide_evidence` 接住 `ModelClientError` → `SAFE_STOP / MODEL_UNAVAILABLE`（`ModelConfigurationError` 仍然抛出）；runner 把这种结局记为 infrastructure。原始发现：模型调用失败（`DEADLINE_BUDGET_EXCEEDED` / `HTTP_503`）从 `understand` / 证据路由一路抛成 `POST /runs` 的 HTTP 500（`rg "DEADLINE_BUDGET|ModelClientError" app/api/runs.py app/agent/nodes.py app/agent/runtime.py` 无匹配）；应落成有类型的终态而不是未处理异常 per FR-002, Constitution: failure recovery (contradicts)
- [x] T169 **2026-12-01 完成**：默认值改为 `127.0.0.1`（`postgres_host` 与 `commerce_api_base_url`）。原始发现：`Settings.postgres_host` 默认 `localhost`，本机先解析到 `::1`，每次建连等满超时（实测 10.03s vs `127.0.0.1` 0.01s），单个 run 从约 8s 变成约 97s；决定默认值或 `.env` 的永久修法 per FR-002 (partial)
- [x] T170 **2026-12-01 完成**：订单无法确认（`ORDER_UNRESOLVED`）时 `finalMessage` 只说“处理已在安全边界内停止”，用户无从行动。用户决定：明确提示并结束本次对话（不在同一 run 内重填）。`PostgresRunStore.terminal_reason_code` + `_view_of`，不存在与越权同一句话；`MODEL_UNAVAILABLE` 同机制给出“稍后重试”。`finalMessage` 为自由文本，不升 `agent-api` 版本。新增真越权用例 `tl-order-owned-by-another-customer` per FR-002 (partial)
- [x] T171（2026-12-01，`POST /runs` 部分；`/input` 未单独限制，见末尾）`POST /runs` 与 `/input` 无任何频率限制（`rg -i "rate.?limit|throttle|slowapi|429" agent-service/app commerce-backend/src/main` 只命中模型客户端对上游 429 的处理与一句“没有限流”的注释）；每次尝试真实调用模型，可被刷量消耗费用。按用户限制单位时间内的 run 数 per Constitution: safety (missing)
  - **证据**：`Settings.agent_runs_per_minute`（默认 30）、`PostgresRunStore.count_runs_started_since`、`runs.py::_refuse_if_over_rate`（身份校验之后、建 run 与调模型之前）；超限 429 `RUN_RATE_LIMITED` + `Retry-After: 60`。`agent-api` 0.2.4 → 0.2.5。`test_run_api.py::test_a_user_over_their_allowance_is_refused_before_anything_runs`；pytest 676 passed 7 skipped。Live（上限设为 2）：第 3、4 个请求 429，新增 run 0、新增模型调用 0，耗时 0.02s；默认上限下任务级全量 40/40 通过、无 429。
  - **未做**：`/input` 没有单独限制（每个 run 的续写次数受步数预算约束；2026-12-01 起为每轮 `agent_max_steps`、整个 run 不超过 `agent_max_total_steps`）；按 IP / 登录接口的限制不在本任务内；并发下可能超出上限若干个（软限制）。
- [ ] T172 追问多次仍无结果时转人工，而不是问到步数上限为止（用户决定，2026-12-01）per Constitution: failure recovery (missing)
  - **已做（代码与单元测试）**：连续无进展上限 `AgentState.max_clarifications`（`AGENT_MAX_CLARIFICATIONS`，默认 3）与累计上限 `max_total_clarifications`（`AGENT_MAX_TOTAL_CLARIFICATIONS`，默认 6）；进展由 `state.py::clarification_gap` 按确定性事实判定，记账在 `append_user_turn`；`routing.py::follow_ups_without_progress` / `ask_or_hand_off` / `clarification_handoff_due`；`escalate_or_safe_stop` 建工单后 `ESCALATED`，工单未确认则 `SAFE_STOP / CLARIFICATION_EXHAUSTED`。Java 与契约未动。`tests/unit/test_clarification_handoff.py`；pytest 813 passed 11 skipped。
  - **真实验证（2026-12-01，1 次）**：`eval/datasets/dev/task_level_handoff.yaml` 3/3，报告 `eval/reports/handoff.json`；工单行、审计行、零写均由 Java 侧核对。
  - **未验收**：只跑 1 次；“有进展清零”“累计 6 次兜底”“工单建失败”三条路径只有单元测试。
  - **顾客主动要人工（代码与单元测试，2026-12-01）**：理解事实 `asksForHuman` → `AgentState.human_requested` → `routing.conversation_handoff_reason` → 工单原因码 `CUSTOMER_REQUESTED_HUMAN`；已发出写请求的 run 不理会。`task_level_handoff.yaml` 新增 3 条，**真实模型上未跑**；理解提示词已变，理解层旧数字不可比、未重跑。
- [ ] T173 转人工后接手的人读不到顾客说过的话（工单只带 run 编号，运营读 run 的接口不返回对话，`ESCALATED` 的内容 7 天后清理）per Constitution: HITL (missing)
  - **已做**：`GET /agent/operations/runs/{runId}/conversation`（仅 `SUPPORT`、仅 `ESCALATED`，否则 403 / 409 `CONVERSATION_NOT_AVAILABLE`）；`RetentionPolicy.escalated_state_hours` 30 天；`agent-api` 0.2.5 → 0.2.6。`test_operations_runs.py`、`test_trace_lifecycle.py`；pytest 821 passed 11 skipped；真实服务上四种角色 / 状态各读一次，结果与预期一致。
  - **追问留存与页面入口（2026-12-01）**：`AskedQuestion` / `AgentState.questions_asked`（在 `append_user_turn` 记账），接口多返回 `questions`（并入未发布的 0.2.6，未另升版）；`web/src/features/support/`（`HandoffConversation.tsx`、`conversation.ts`）与 `App.tsx` 第四个页签。pytest 834 passed 12 skipped；web 30 passed。
  - **真实服务与页面（2026-12-01）**：接口以客服身份读过 4 个转人工 run，均带 `questions`；页面经 `localhost:5173` 点过 4 条路径：客服读转人工 run（4 条消息与 3 次追问交错、候选订单列出）、已完成的 run（409 提示）、不存在的 run（404 提示）、顾客身份（403 提示）。点的过程中修掉一处：改 Run ID 后上一次读到的对话或提示仍留在页面上；web 31 passed。
  - **未验收**：过了保留期的 run 在页面上的显示只有组件测试；读取没有审计；没有工单列表，run 编号仍需从别处取得；保留期清理的 SQL 未连库验证。
- [ ] T166 （延期，需要时再做）每个 eval worker 一个独立数据库：PostgreSQL 模板库克隆 + 每 worker 一套 Java 进程，任务级用例才能真正并发 per FR-005 (partial)
