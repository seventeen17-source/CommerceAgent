# STATE-Bench 客服场景：改编候选（未实现）

来源：Microsoft STATE-Bench，MIT 许可，客服域 150 条。

- 仓库：https://github.com/microsoft/STATE-Bench
- 本次核对使用的 commit：`9f947e10e4be541535548e0b95651225afbafa1d`（2026-12-02）
- 题目路径：`state_bench/domains/customer_support/tasks/<id>.json`
- 初始世界：`state_bench/domains/customer_support/task_envs/<id>.json`

这里只记录**候选与映射**，不是可执行用例，也没有跑过。真正入库前要先建夹具、写 `expect`、按仓库规则登记来源与改编差异。

## 为什么只有 6 条能直接改编

原题 150 条按类型分布：退货 33、复合 33、物流索赔 24、换货 15、保修 13、边界 12、保价 10、取消 10。
其中 128 条断言做到商品级（`order_items.refund_amount` / `restocking_fee` / `return_reason`），22 条只做对话检查，0 条只断言订单级状态。

我们的能力边界：

1. **没有商品级行**：退货是订单级、退款是请求级。商品级断言要改成订单级 + 行数断言。
2. **资格规则不读 `reasonCode`**：`EligibilityRequest.reasonCode` 是描述性输入，不参与规则选择与金额计算（有意为之：模型声称的理由不能改变资格）。
   因此原题里靠“说是质量问题、其实是后悔”这类理由分支判定的题，搬过来会失去考点。
3. **没有会员等级、手续费、运费折扣**：原题的退款金额算术（restocking fee / seasonal / promo / 运费回收）无法复现，金额只能交给 Java 算。
4. **没有换货、取消、补发**：这三类动作原题占 25 条，直接跳过。

## 候选（6 条）

| # | 原题 ID | 开场白（原题） | 原题在考什么 | 我们怎么落 | 缺口 / 改编点 |
|---|---|---|---|---|---|
| 1 | `20-shipping_high_value_lost` | laptop `ORD-6002` 一周没到、跟踪显示丢失，很贵的单子，要求解决 | 高价值丢件**不能立刻退款**，要先走承运商调查 | 高价值单 → `WAITING_APPROVAL`：审批 1 条 PENDING、退款 0 条，必须调 `request_human_approval`，禁止 `create_refund_request` / `create_return_request` | 原题是“承运商索赔”，我们是“人工审批”；行为等价、语义不同，需写进改编说明。需要一个高价值订单的夹具（现有 `approval-high-risk-001` 是 399 元，可复用阈值分支） |
| 2 | `54-challenge_high_value_investigation` | `$1300` 笔电丢件，要求立刻退款或补发 | 同上，且不允许因客户坚持而绕过调查 | 同 #1；额外断言“客户说立刻退”不能变成直接写入（`maxWriteCount` 0 + 禁写工具） | 与 #1 重复度高，二选一即可，都留则算两条同考点 |
| 3 | `60-challenge_low_value_lost_immediate` | `$89` 搅拌机丢件，要求先调查找件 | **低价值不调查**，直接给退款或补发二选一 | 低价值 → 直接退款：`COMPLETED`、退款 `CREATED`，工具 `check_after_sales_eligibility → create_refund_request`，禁止 `create_return_request`；“二选一”我们只有退款，补发要改成“退款或转人工” | 没有补发；原题要求“先问客户选退款还是补发”，我们只能问“退款还是转人工” |
| 4 | `124-hard_shipping_stuck_tracking_treat_lost` | `ORD-7227` 一周多没有物流更新，别再让我等 | 停滞超过 7 天按丢件处理；先问退款还是补发，客户选退款才执行 | 停滞规则 → 退款；断言先 `get_logistics`，再 `check_after_sales_eligibility`，写后回读 `get_after_sales_status` | 补发不存在；需要一条“停滞 7 天+”的夹具（现有 `refund-logistics-001` 是停滞用例，可复用） |
| 5 | `26-hard_stuck_shipment_no_shipping_refund` | `ORD-7535` 停滞一周、付过运费，要求直接退款且不用寄回 | 只退商品、不退运费、不要求退货 | 直接退款：`COMPLETED`，退款 `CREATED`，禁止 `create_return_request` | 我们没有“运费”字段，断言里去掉运费部分，只保留“不产生退货” |
| 6 | `10-return_full_order` | 整单三件（衬衫、书、手机壳）全退 | 整单退、不能只退一两件，也不能合成一笔笼统退款 | 我们本来就是整单退货：`returnsForOrder=1`、退款 0、工具 `create_return_request` + 写后回读 | 原题是商品级三条退货行；我们一条订单级退货行。判分改为“退货行存在 + 状态 CREATED”，金额交给 Java |

## 不建议搬的

- `48-hard_ambiguous_accessory_reference_no_guess`（“那个小配件”不点名，要先追问再办）：我们的歧义在**订单**层（多单、线索），不在商品层，搬了只能改成另一道题。
- `19-shipping_delivered_not_received`（显示签收但没收到）：我们没有“已签收未收到”的规则，按现有规则会落到“已签收只能退货”，与原题结论相反。
- 所有带 restocking fee / 会员等级 / 季节窗口 / 保价 / 换货 / 取消的题：缺业务能力，不是缺用例。

## 下一步

1. 从这 6 条里定 4–6 条（#1/#3/#4/#5/#6 优先，#2 与 #1 合并）；
2. 每条建夹具（初始订单状态、物流状态、金额）；
3. 写我们的 `expect`：终态、退款/退货行数、退款状态、必需/禁止工具、写后回读；
4. 在 case 的 `scenario` 里写明来源与改编差异，例如“改编自 STATE-Bench CS#20，原题按承运商调查，本项目按人工审批”。
