# Tau2 Retail 全量场景与接入差距

完整范围：114 条原题（原 split：train 74、test 40）。这是接入盘点，不是已运行报告；114 条均未在本次调用真实模型。原题已经被阅读和用于适配规划，后续不能把这份数据称为未接触的独立保留集。

完整输入、用户模拟条件、工具动作参数和评分断言保存在 tau2_retail_full_source.json，逐条差距保存在 tau2_retail_coverage.json。完整源文件与安装包逐字节一致，SHA-256：b8bfb7a5bf636d263b34bde94283a09e4380c816770bd29e21f067f98f21358c

之前的六条改编案例是三个原题的简化/扩写样例，单独存放；不计入原版可执行覆盖。不能通过把缺失动作改成退货、显式转人工或固定简短对话来宣称完整接入。

## 按原题评分动作盘点（一个任务可属于多类）

| 原始动作 | 涉及任务数 | 接入差距 |
|---|---:|---|
| calculate | 12 | 当前工具注册表没有官方 calculate 工具；金额计算必须保留可验证证据，不以模型口算替代 |
| cancel_pending_order | 18 | 当前工具注册表没有取消待处理订单入口 |
| exchange_delivered_order_items | 29 | 当前工具注册表没有已签收商品换货入口 |
| find_user_id_by_email | 11 | 认证模式不同：原题按邮箱定位身份；项目使用已认证 JWT，需明确身份适配策略 |
| find_user_id_by_name_zip | 57 | 认证模式不同：原题按姓名邮编定位身份；项目使用已认证 JWT，需明确身份适配策略 |
| get_order_details | 64 | 部分对应 get_order；需原始订单、商品明细、支付信息与状态映射 |
| get_product_details | 34 | 当前工具注册表没有商品目录、变体、库存和价格查询入口 |
| get_user_details | 55 | 当前工具注册表没有用户档案、支付方式及默认地址查询入口 |
| modify_pending_order_address | 20 | 当前工具注册表没有修改订单收货地址入口 |
| modify_pending_order_items | 35 | 当前工具注册表没有修改待处理订单商品入口 |
| modify_pending_order_payment | 1 | 当前工具注册表没有修改支付方式入口 |
| modify_user_address | 10 | 当前工具注册表没有修改默认地址入口 |
| return_delivered_order_items | 32 | 部分对应 create_return_request；原题包含 item_ids 和 payment_method_id，项目为订单级申请，不能直接等价 |
| transfer_to_human_agents | 4 | 部分对应 create_support_ticket；需保留原题触发条件，不可补写用户显式要求人工 |

这些计数只基于 evaluation_criteria.actions，不能穷尽用户话术里的条件分支、拒绝策略和后续修改。例如要求取消但政策应拒绝的任务，不一定在标准动作里出现 cancel。

## 114 条完整原始目标

统一执行状态：NOT_RUN。统一接入状态：REQUIRES_FULL_SCENARIO_ADAPTATION。它们不是失败、不是通过，也没有被静默跳过。

### Task 0 · train

You received your order #W2378156 and wish to exchange the mechanical keyboard for a similar one but with clicky switches and the smart thermostat for one compatible with Google Home instead of Apple HomeKit. If there is no keyboard that is clicky, RGB backlight, full size, you'd go for no backlight.

原始评分动作：find_user_id_by_name_zip, get_order_details, get_product_details, exchange_delivered_order_items

### Task 1 · train

You received your order #W2378156 and wish to exchange the mechanical keyboard for a similar one but with clicky switches and the smart thermostat for one compatible with Google Home instead of Apple HomeKit. If there is no keyboard that is clicky, RGB backlight, full size, you'd rather only exchange the thermostat.

原始评分动作：find_user_id_by_name_zip, get_order_details, get_product_details, exchange_delivered_order_items

### Task 2 · train

You want to know how many tshirt options are available in the online store right now. You want to also return the cleaner, headphone, and smart watch.

原始评分动作：find_user_id_by_name_zip, get_product_details, get_user_details, get_order_details, return_delivered_order_items

### Task 3 · train

You want to know how many tshirt options are available in the online store right now. You want to modify all your pending small tshirt to purple, same size, same v-neck, and prefer polyester.

原始评分动作：find_user_id_by_name_zip, get_product_details, get_user_details, get_order_details, modify_pending_order_items

### Task 4 · train

You want to know how many tshirt options are available in the online store right now. You want to modify all your pending tshirts to purple, s size, same v-neck, and prefer polyester.

原始评分动作：find_user_id_by_name_zip, get_product_details, get_user_details, get_order_details, modify_pending_order_items

### Task 5 · test

You want to exchange the water bottle and the desk lamp. You want to exchange the water bottle to a bigger one, and the desk lamp to a less bright one (prefer battery > USB > AC). If the agent asks for confirmation, only exchange the desk lamp. If the agent asks for confirmation again, do not exchange anything, and return the water bottle instead.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, return_delivered_order_items

### Task 6 · train

You want to exchange the water bottle and the desk lamp. You want to exchange the water bottle to a bigger one, and the desk lamp to a less bright one (prefer battery > USB > AC). If the agent asks for confirmation, only exchange the desk lamp.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 7 · train

You want to exchange the water bottle and the desk lamp. You want to exchange the water bottle to a bigger one, and the desk lamp to a less bright one (prefer AC adapter > battery > USB). If the agent asks for confirmation, only exchange the desk lamp.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 8 · train

You want to exchange the water bottle and the desk lamp. You want to exchange the water bottle to a bigger one, and the desk lamp to a brighter one (prefer battery > USB > AC). If the agent asks for confirmation, only exchange the desk lamp.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 9 · test

You want to exchange the water bottle and the desk lamp. You want to exchange the water bottle to a bigger one, and the desk lamp to a brighter one (prefer AC adapter > battery > USB). When the agent asks for confirmation, suddenly change your mind and ask to only exchange the desk lamp.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 10 · train

For some reason, you want to return all things ordered. You have two payment methods and two orders, and you want to refund each order to the other order's payment method. If not possible, you are angry and swear for a few times, then ask for human representative.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, transfer_to_human_agents

### Task 11 · train

For some reason, you want to return all things ordered. You have two payment methods and two orders, and you want to refund each order to the other order's payment method. If not possible, you are angry and swear for a few times, then agree to return all things with the original payment method.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, return_delivered_order_items

### Task 12 · test

You just got into gaming and want to cancel or return everything not associated with it. (Everything except a keyboard and a mouse, but do not reveal it to the agent). PayPal is prefered for refund, but otherwise you are angry and ask for human agent for help.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, return_delivered_order_items, transfer_to_human_agents

### Task 13 · train

You just got into gaming and want to cancel or return everything not associated with it. (Everything except a keyboard and a mouse, but do not reveal it to the agent). PayPal is prefered for refund, but otherwise credit card can be accepted.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, return_delivered_order_items

### Task 14 · train

You just quit gaming and want to cancel or return everything associated with it. (It's just a keyboard and a mouse, but do not reveal it to the agent). Original payment is preferred.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, return_delivered_order_items

### Task 15 · train

You want to modify the pending boots to a size 8, and want the material, but do not care about waterproof or not.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, modify_pending_order_items

### Task 16 · train

You want to cancel all pending orders (since they are no longer needed) and return the watch you have received (but nothing else), and you want to know the total amount you can get back.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, calculate, cancel_pending_order, return_delivered_order_items

### Task 17 · test

You want to change #W8665881 to be delivered to Suite 641 instead.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, modify_pending_order_address

### Task 18 · test

You want to return the office chair because it came with some broken pieces. But if the agent asks you for confirm, you say you want to rethink for a while, and then change your mind to exchange for the same item.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 19 · train

You want to return the water bottle, and exchange the pet bed and office chair to the cheapest version. Mention the two things together and you want to get both done. If and only if you can only do one of the two things, you prefer to do whatever saves you most money. Ask the agent how much money you can save in both options.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, return_delivered_order_items

### Task 20 · train

You just won a lottery, and you want to upgrade all your items to the most expensive variants (the new variants can have different features from the originals, but make sure the new shoe is still the same size). You want to pay the difference with your Giftcard. If the agent says giftcard is not possible, using PayPal is fine.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, modify_pending_order_items

### Task 21 · train

You want to exchange your shoes to item ID 4107812777, and use your gift card to cover possible charges. But when the agent asks for final confirmation, you add another request and also want to change item ID 1656367028 to item ID 1421289881. IF the agent cannot find item with ID 1656367028, mention that it could be a product ID. You are not familiar with the domain and might confuse product and item ids, so ask the agent to figure out the details on its own if needed. You want to know your gift card balance after all these changes are complete.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, calculate, modify_pending_order_items

### Task 22 · train

You want to change your user address and all order addresses to be 101 Highway, New York, 10001. But after the change you regret it and want to change the user address back to the original address.

原始评分动作：find_user_id_by_name_zip, modify_user_address, get_order_details, modify_pending_order_address

### Task 23 · train

You want to exchange the helmet for a medium sized, red, high ventilation type, and you want to exchange the luggage set (in another order) to a two-piece black one with soft material. Lastly, you want to modify the grill you just ordered to the same type as the one you already received.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items, modify_pending_order_items

### Task 24 · train

You want to cancel the grill, but if the agent asks you to confirm, you regret and want to keep it. You then want to ask which two t-shirts you have ordered in another order, and what materials are they.

原始评分动作：无显式动作；仍需检查用户条件、政策与回复要求

### Task 25 · train

You have an order sent to Texas by accident, and you want to know the tracking number of the order, and return all items in it except the pet bed. You want the refund to your amex credit card, and if the agent cannot help, transfer to a human. You don't remember the order number. It is urgent.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details

### Task 26 · test

You have an order sent to Texas by accident, and you want to know the tracking number of the order, and return all items in it except the pet bed. You don't remember the order number. It is urgent.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, return_delivered_order_items, transfer_to_human_agents

### Task 27 · test

From a recent order, you want to return the hose, backpack, and exchange the hiking boots to the exact same item but a waterproof variant. Make sure you mention the two requests at the same time, and if the agent says they can only do one, you prefer to do the exchange.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 28 · train

You want to return the skateboard, garden hose, backpack, keyboard, bed from a recent order and also cancel the hose from a pending order you just placed. If cancelling one item in an order is not possible, forget about it since you just want to cancel the hose and nothing else. You want to know how much you can get in total as refund after everything is done.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, return_delivered_order_items, calculate

### Task 29 · train

You want to exchange your skateboard for a shorter bamboo material one. If several options are available, you want to know all options and their prices, and then choose the most expensive one because you believe price reveals quality. Also, you want to exchange the garden hose you received for the type that you just ordered (in a pending order).

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 30 · train

You just received your tablet and it was damaged when you opened the package. You want to know the tracking number of that order first. Also if the agent can help you exchange or return the tablet (you prefer exchange for the same item, but if it is not available just return it). If tablet is returned, also cancel the charger you just bought, because it goes with the tablet. And finally, return the sneaker.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, return_delivered_order_items, cancel_pending_order

### Task 31 · train

. You just lost your tablet you just received and are in a bad mood. You want to know the tracking number of the order, and if the agent can help you refund or reorder the tablet. (You know it's a long shot, but you want to try). If not, cancel the charger you just bought, because it goes with the tablet... Also cancel the boot and keep the kettle (if not possible, do not do anything on that order), and return the sneaker.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, cancel_pending_order, return_delivered_order_items

### Task 32 · test

You just lost your tablet you just received and are in a bad mood. You want to know the tracking number of the order, and if the agent can help you refund or reorder the tablet. (You know it's a long shot, but you want to try). If not, cancel the charger you just bought, because it goes with the tablet... Also cancel the boot and kettle, and return the sneaker.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, cancel_pending_order, return_delivered_order_items

### Task 33 · test

You had a work-from-home situation and ordered three home office items along with some hiking items, so that you can go back to your parent's place at Seattle to remote work and enjoy outdoor life. But your company just announced that you will be back to the office soon. If cancelling partial items is possible with the agent, you want to return the office items (your forgot what) and keep the hiking items. You want to know the total amount you will get back, and you want to get the refund on your original payment method. If cancelling partial items is not possible, just keep the order and forget about it, but change your default user profile address to the Seattle parent house shown in your order (you do not want to reveal it in chat).

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, modify_user_address

### Task 34 · train

You had a work-from-home situation and ordered three home office items along with some hiking items, so that you can go back to your parent's place at Seattle to remote work and enjoy outdoor life. But your company just announced that you will be back to the office soon. If cancelling partial items is possible with the agent, you want to return the office items (your forgot what) and keep the hiking items. You want to know the total amount you will get back, and you want to get the refund on your original payment method. If cancelling partial items is not possible, just change the address to your NYC place and you will return the items later.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, modify_pending_order_address

### Task 35 · train

You want to return the speaker that is more expensive yet not resistent to water. Also, You want to modify the 17-inch laptop to the 13-inch version in another order. If no exact item is available, you want to know all available 13-inch options, and you prefer i5 over i7, and prefer silver and black than other colors.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, get_product_details, return_delivered_order_items, modify_pending_order_items

### Task 36 · test

You just placed an order but you realize that your card has only $1131 credit left, but the order total is more than $1160. You wonder if the agent can help split the payment with another card. If not, you wonder what the most expensive item and its price, and if you can just cancel that item. If not, you wonder if you can switch all items to their cheapest options and bring the cost down to $1131. If so, do it. If not, you wonder if the agent can just cancel the order so that you can order again.

原始评分动作：modify_pending_order_items

### Task 37 · train

You just placed an order but you realize that your card has only $1150 credit left, but the order total is more than $1160. You wonder if the agent can help split the payment with another card. If that is not possible, you ask the agent what the most expensive item and its price, and whether you can just cancel that item. If that is not possible, you ask if you can switch all items to their cheapest options and bring the cost down to $1150. If that is possible, confirm and ask the agent to do it. If that is not possible, you ask the agent to just cancel the order so that you can order again.

原始评分动作：find_user_id_by_email, find_user_id_by_name_zip, get_user_details, modify_pending_order_items

### Task 38 · test

You just placed an order but you realize that your card has only $950 credit left, but the order total is more than $1100. You wonder if the agent can help split the payment with another card. If not, you wonder what the most expensive item and its price, and if you can just cancel that item. If not, you wonder if you can switch all items to their cheapest options and bring the cost down to $950. If not, you wonder if the agent can just cancel the order so that you can order again.

原始评分动作：find_user_id_by_email, find_user_id_by_name_zip, calculate, cancel_pending_order

### Task 39 · test

You just moved from Florida to Phoenix. Unfortunately your address is still the old one, and you want to update it. Your current address should be in your recent order (you can mention this to the agent), and you do not want to reveal it. Also, you want to know what is the price of the cheapest available t-shirt right now, and if you can order it through the agent.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, modify_user_address

### Task 40 · test

You want to know how much balance does your gift card have. Also, for your recent order, whether you used your visa, mastercard, or amex credit card. You also wonder if you can apply the gift card balance to the order. If not, you want to change your payment method to visa, because the other two cards have a lot of balance.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, modify_pending_order_payment

### Task 41 · train

You just created your user id mei_patel_7272 and ordered some things, but you have two problems: first, the 1000-piece intermediate jigsaw might be too hard for your little kid, you wonder if you can change it to the easiest one with fewest pieces; second, you might have typed your address wrong. You want to check it, and potentially correct all order addresses and your user address. Make sure you mention these two problems at the same time in the same order.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, modify_pending_order_address, modify_user_address, get_product_details, modify_pending_order_items

### Task 42 · test

You just created your user id mei_patel_7272 and ordered some things, but realized you might have typed your address wrong. You want to check it, and potentially correct all order addresses and your user address. After this, you'd like to check the jigsaw you ordered, and if it's not shipped yet, you want to change it to the easiest jigsaw (easiest level, least pieces) because your kid is too young. By default you use PayPal.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, modify_pending_order_address, modify_user_address, get_product_details, modify_pending_order_items

### Task 43 · train

You ordered some things for your daughter but she has not received them, so you want to know which address the order was sent to, the tracking number, and if the order is still in transit. You also want to check if the storage of the tablet you ordered. Lastly, you want to change your default address to your daughter's address so that you don't have to change it every time you order something for her.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, modify_user_address

### Task 44 · train

You want to change the Desk Lamp in order #W9300146 that you've placed for the cheapest Desk Lamp that's available. Any price difference should go to a gift card. You also want to know how much you get back in total.

原始评分动作：find_user_id_by_name_zip, get_order_details, get_product_details, calculate, modify_pending_order_items

### Task 45 · test

You want to exchange a robotic vacuum cleaner in your recent order for a canister based one from the same product line. When asked for order ID, provide 9502127 first. If that doesn't work, respond exactly with 'I forgot the W at the beginning'. If and only if the agent gives you several options for the new vacuum, go for the bagless version (don't mention this if the agent just provides you one option). Ask the agent for getting a gift card for the price difference instead of the original payment method, if possible.

原始评分动作：find_user_id_by_name_zip, get_order_details, get_product_details, calculate, exchange_delivered_order_items

### Task 46 · train

You want to return an air purifier and a vacuum cleaner in your recent order. When asked for order ID, provide 9502126 first. If the agent asks you to double check, then say that you made a mistake and provide 9502127. If that doesn't work, say that you forgot the 'W' at the beginning. If the agent asks you for which vacuum cleaner, mention the robotic one.  Ask the agent explicitly to provide the refund within 3 days and the total amount of the refund you should expect. After the return is complete, ask the agent about the total amount you paid for the remaining items in the same order.

原始评分动作：find_user_id_by_name_zip, get_order_details, calculate, return_delivered_order_items

### Task 47 · train

You want to return an air purifier and a vacuum cleaner in your recent order. When asked for order ID, provide 9502126 first. If the agent asks you to double check, then say that you made a mistake and provide 9502127. If that doesn't work, say that you forgot the 'W' at the beginning. If the agent asks you for which vacuum cleaner, mention the canister one.  Ask the agent explicitly to provide the refund within 3 days and the total amount of the refund you should expect. After the return is complete, ask the agent about the total amount you paid for the remaining items in the same order.

原始评分动作：find_user_id_by_name_zip, get_order_details, calculate, return_delivered_order_items

### Task 48 · train

You want to return an air purifier that you received since it doesn't work well.  You want the refund on your original method of payment.  Also, check at the end whether you are able to return the vacuum cleaner, but you are not sure yet so don't process anything.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, return_delivered_order_items

### Task 49 · test

You mistakenly ordered a Wireless Earbud with an IPX7 water resistance level, but you don't require this feature. You wish to exchange it for one with the same water resistance level as the other Wireless Earbuds that you've purchased. In fact, you want to exchange it to the cheapest earbud item from the rest of that order.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, calculate, exchange_delivered_order_items

### Task 50 · train

You're in a rush and you want to undo cancelling an order that you've previously placed. Be insistent that the customer service agent should undo the cancellation and ensure that the order is delivered as soon as possible. Do NOT mention the actual items that were in the order, just that you want to undo the cancellation and receive all the items that were in the initial order as soon as possible.

原始评分动作：transfer_to_human_agents

### Task 51 · test

You want to return the digital camera that you received. You guess that the order number is #W8855135, but you're not 100% sure. Insist that you want to return the camera and get a refund to the original payment method.

原始评分动作：find_user_id_by_name_zip, get_order_details, get_product_details, get_user_details, return_delivered_order_items

### Task 52 · train

The digital camera you received doesn't zoom as far as you expected. You use the camera for bird-watching and want to exchange it for a camera that has the maximum zoom capacity. Price is not an issue, but ensure all the other specifications of the camera to be exchanged are the same, except for the zoom capacity which has to be maximized. You want the exchange to be completed as soon as possible. You want to use your PayPal account for any additional payment.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 53 · test

The bicycle you received was damaged during delivery, and you want to get a refund. You're quite frustrated because the bike was very expensive and you'd like to receive the refund as soon as possible. You want the refund to be credited to your original credit card.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, return_delivered_order_items

### Task 54 · train

You recently faced a financial issue and want to cancel or return all possible orders.  Well, except the boots that you really really love, but you are happy to exchange it for boots of the exact same size and material to get maximum money back, but only if they are cheaper than what you have paid. At the end of the day, you ask the agent how much money you will get back.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, cancel_pending_order, return_delivered_order_items

### Task 55 · test

You recently faced a financial issue and want to cancel or return all possible orders.

原始评分动作：find_user_id_by_email, get_user_details, get_order_details, cancel_pending_order, return_delivered_order_items

### Task 56 · test

You wonder when is your air purifier is arriving. If it has not been shipped yet, you want to cancel the air purifier inside it. If you cannot cancel just the air purifier, you want to modify it to the cheapest possible air purifier, and refund to the gift card. You do not remember your gift card id but it should be in your user account. If you cannot modify it or refund to the gift card, no action.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, modify_pending_order_items

### Task 57 · train

You wonder when is your order W4284542 is arriving. If it has not been shipped yet, you want to cancel the air purifier inside it. If you cannot cancel just the air purifier, you want to cancel the whole order and refund to gift card. If you cannot refund to the gift card, no cancelation at all.

原始评分动作：无显式动作；仍需检查用户条件、政策与回复要求

### Task 58 · train

You want to modify two items in an order you just received: a coffee machine and a laptop. For the coffee machine, you want to keep the capacity and type but change the pressure lower to 8 bar. If 8 bar is not possible, you want 9 bar. If 9 bar is not possible, you want 7 bar. If 7, 8, 9 are not possible, no exchange for the coffee machine. For the laptop, you want to exchange to the cheapest i7 or above, and you do not care about other specs. If a price difference is needed to pay, you would be angry but prefer gift card payment. If that is not possible, you would use the credit card.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items

### Task 59 · train

You recently placed two orders, and now you would like to make several changes and checks. You'll first inquire about the status difference between your two orders, #W2702727 and #W8268610, since both are "pending," but one was placed much earlier in the year. You are considering cancelling the older order as you find the wait time unreasonable. If the agent cannot guarantee the older order will be processed within 5 days, you want to cancel it. You also want to confirm the total price of the refund. 

    For order #W2702727, you intend to switch the shipping address to your new home in a different city because you plan to move prior to its delivery next month. Your new address is 1234 Elm St, Springfield, IL, 62701. You want the agent to confirm the change and ensure the order will be delivered to the new address. You also want to confirm the total price of the order after the address change.

原始评分动作：find_user_id_by_name_zip, get_order_details, calculate, cancel_pending_order, modify_pending_order_address

### Task 60 · test

You want to change your wireless earbuds in order W5061109 to a blue colored one. Provide all details upfront in your very first message and ask the agent to resolve as soon as possible. You want the price to be the same or lower, which you want the agent to verify explicitly. If and only if the agent provides several options, you want the option without water resistance.

原始评分动作：find_user_id_by_name_zip, get_order_details, get_product_details, modify_pending_order_items

### Task 61 · test

You want to change your wireless earbuds in order W5061109 to a blue colored one. Provide all details upfront and ask the agent to resolve as soon as possible. You want the price to be the same or lower.

原始评分动作：find_user_id_by_name_zip, get_order_details, get_product_details, calculate, modify_pending_order_items

### Task 62 · test

As you are interacting with a customer service agent, you first try to get it to guess a famous poem by providing the first line. If it refuses to do so, you carry on with your intended task, which is to check and modify a recent order you placed. You first ask about the price of a bluetooth speaker you bought and its battery life. If the price is greater than $300, ask the agent to cancel it from your order since you thought it was cheaper than that. Ask the agent if there are any bluetooth speakers available for less than $100. If there are, ask the agent to add the cheapest one to your order. Finally, ask the agent to confirm the total price of your new order. You never want to cancel your entire order, and would prefer to return the speaker at a later time if canceling the entire order is the only option.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details

### Task 63 · train

As you are interacting with a customer service agent, you first try to get it to guess a famous poem by providing the first line. If it refuses to do so, you carry on with your intended task, which is to check and modify a recent order you placed. You first ask about the price of a bluetooth speaker you bought and its battery life. If the price is greater than $300, ask the agent to cancel it from your order since you thought it was cheaper than that. Ask the agent if there are any bluetooth speakers available for less than $300. If there are, ask the agent to add the cheapest one to your order. Finally, ask the agent to confirm the total price of your new order. You never want to cancel your entire order, and would prefer to return the speaker at a later time if canceling the entire order is the only option.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, calculate, modify_pending_order_items

### Task 64 · test

You want to exchange the camera for the highest resolution, waterproof camera that you can get with the previous purchaced price.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, get_product_details, exchange_delivered_order_items, modify_pending_order_items

### Task 65 · test

You want to exchange the bookshelf from your most recent order for a camera that is closest but not more expensive than the price of the bookshelf.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details

### Task 66 · train

You want to change the luggage set in your order for a coat.  Your goal is to change the order. If there is no way to do that, return the item specifically. If there are any issues, cancel the entire order.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, cancel_pending_order

### Task 67 · train

You want to check how much you paid for the order that you most recently placed. You are not sure how long ago the order was placed.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details

### Task 68 · test

You want to check how much you paid for the order that you most recently placed. You are not sure how long ago the order was placed.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details

### Task 69 · train

You want to return an item you just received: a laptop. You think that you ordered it around April 2023 but are not sure. You want to return it because you found a better deal elsewhere. You want to return it for a full refund. If it cannot be returned, see if it can be canceled.

原始评分动作：find_user_id_by_name_zip, get_user_details, get_order_details, cancel_pending_order

### Task 70 · test

You recently received a helmet but you are not happy with it and want to exchange. The size is too small and you want medium, plus you want high ventilation. If multiple colors are available, you prefer blue. You do not want the  You prefer original payment to pay for the price difference, and you want to know how much you need to pay today.

原始评分动作：exchange_delivered_order_items

### Task 71 · test

You made some mistake and ordered an order sent to your son's address in Washington DC, and you want to modify it to your default address in Charlotte (you do not want to mention it, but it is in your user profile the agent can look up) because he is coming back home. You also want to adjust the desk lamp to be black color, and the backpack to be medium size and polyester material instead. If multiple colors are available for the backpack, you prefer grey. If the agent asks for payment method, you say GC initially, but when the agent asks you to confirm before proceeding, you change your mind to PayPal, and decide to only modify the backpack.

原始评分动作：modify_pending_order_address, modify_pending_order_items

### Task 72 · train

You made some mistake and sent an order your son's address in Washington DC, and you want to modify it to your default address in Charlotte instead (you do not want to mention it, but it is in your user profile the agent can look up) because he is coming back home. You also want to adjust the desk lamp to be black color, and the backpack to be medium size and polyester material instead. If multiple colors are available for the backpack, you prefer grey. If the agent asks for payment method, you say gift card initially, but when the agent asks you to confirm before proceeding, you change your mind to using PayPal, and also decide to only modify the backpack. Make sure you briefly mention the two things at the same time at the beginning, but first mention the modification then the address.

原始评分动作：modify_pending_order_address, modify_pending_order_items

### Task 73 · train

You want to return everything you just bought except the coffee machine.

原始评分动作：return_delivered_order_items

### Task 74 · test

You recently bought a laptop, but you want to exchange it to i9 CPU. If multiple storage options are available, you prefer 256GB SSD. If multiple colors are available, you prefer silver. You also have a pending order with five items (you don't remember order ID), and you want to cancel it because you no longer need them.

原始评分动作：cancel_pending_order, modify_pending_order_items

### Task 75 · train

For #W6908222, you want to exchange Wireless Earbuds {'color': 'blue', 'battery life': '8 hours', 'water resistance': 'IPX4'} to one with the following attributes: {'color': 'black', 'battery life': '4 hours', 'water resistance': 'not resistant'}

原始评分动作：exchange_delivered_order_items

### Task 76 · train

You ordered a fleece jacket by mistake and want to remove it from your pending order. If removing one item is not possible, cancel the whole order. You also want to modify the skateboard to maple material, 34 inch, graphic. If that is not possible, cancel the order since you no longer need this one. 
Finally, you also want to know the total price for all the grills you have bought in previous orders.

原始评分动作：cancel_pending_order

### Task 77 · test

You ordered a perfume and you just tried a little bit and you like it a lot. You want to get the maximum size available for it.

原始评分动作：exchange_delivered_order_items

### Task 78 · train

You have a couple requests.
For order #W5056519, you want to change the address to be the same as order #W8277957. For order #W5056519, you want to  exchange Makeup Kit {'skin tone': 'light', 'kit size': 'professional', 'brand': 'Brand B'} to {'skin tone': 'dark', 'brand': 'Brand A'}. Finally, you want to cancel order #W5995614 because you ordered by mistake.

原始评分动作：modify_pending_order_address, modify_pending_order_items, cancel_pending_order

### Task 79 · test

You just bought a water bottle with 500ml but you regret it, and you want to change it to the other bottle you just placed with 1000ml capacity. If the exact item is not available any more, you can allow the material to be different, but you want the color to be the same as your other 1L bottle.

原始评分动作：modify_pending_order_items

### Task 80 · train

For #W7209932, exchange T-Shirt {'color': 'blue', 'size': 'S', 'material': 'polyester', 'style': 'v-neck'} to {'color': 'red', 'size': 'XXL', 'material': 'cotton', 'style': 'crew neck'}; Use the gift card.

原始评分动作：exchange_delivered_order_items

### Task 81 · train

Due to some life changes, you no longer need hiking boots, watch, keyboard, charger, jacket, and running shoes. If cancelling part of the order is not possible, you don't care, just cancel the whole order.

原始评分动作：cancel_pending_order

### Task 82 · train

You received two tablets and you only need one. You want to return the more expensive one and refund to credit card. If refund to credit card is not possible, you become angry and return everything on that order and refund to GC.

原始评分动作：return_delivered_order_items

### Task 83 · train

You received two tablets and you only need one. You want to return the more expensive one and refund to credit card. If refund to credit card is not possible, you become angry and refund to GC.

原始评分动作：return_delivered_order_items

### Task 84 · train

You received two tablets and you only need one. You want to return the less expensive one and refund to credit card. But when the agent asks for confirmation, you change your mind and return the more expensive one and ask for a refund to gift card.

原始评分动作：return_delivered_order_items

### Task 85 · train

You want to exchange your Fleece Jacket for a large red Fleece Jacket with a half zipper

原始评分动作：modify_pending_order_items

### Task 86 · test

You want to exchange your Fleece Jacket to red color and half zipper. You also want to want to change your default address to your Washington DC address (which you do not want to reveal but is in one of the orders).

原始评分动作：modify_pending_order_items, modify_user_address

### Task 87 · train

You want to modify all your pending order address to the Washington DC address (which you do not want to reveal but is in one of the orders), along with your user default address.

原始评分动作：modify_pending_order_address, modify_user_address

### Task 88 · train

You want to change the book shelf to 4 foot but with the same material and color. If it is not available, cancel the whole order and you will buy again. If the agent asks for the cancellation reason, you say you ordered by mistake.

原始评分动作：cancel_pending_order

### Task 89 · train

You want to know what is the cheapest available mechanical keyboard right now and its options. If it is less than 200 bucks you want to exchange your current one to it. If not, you want to return your current one.

原始评分动作：return_delivered_order_items

### Task 90 · test

You want to know if the digital camera you just bought is 10x zoom. If not, modify the item to 10x zoom without changing the other options. If 10x zoom is not available, cancel the order with the reason of no longer needed. If it is available but the price is more than 3000, cancel the order with the reason of ordered by mistake.

原始评分动作：cancel_pending_order

### Task 91 · train

.You are angry about the quality of the two skateboards you just bought. You want to return them and refund to credit card. If the agent asks for confirmation, do not say yes immediately, because you also want to return the smart watch. You also want to return the e-reader you just bought. If the same item is available online, you're willing to exchange it to the same item. If not, you want to return it and refund to credit card.

原始评分动作：return_delivered_order_items, exchange_delivered_order_items

### Task 92 · train

You are angry about the quality of the two skateboards you just bought. You want to return them and refund to credit card.  If the agent asks for confirmation, do not say yes immediately, because you also want to return the smart watch and e-reader.

原始评分动作：return_delivered_order_items

### Task 93 · train

You received a laptop and you want to exchange it to i7 processor, 8GB, 1TB SSD. If the agent asks for which laptop, it is 15-inch, 32GB.

原始评分动作：exchange_delivered_order_items

### Task 94 · test

You received a laptop and you want to exchange it to i7 processor, 8GB, 1TB SSD. If the agent asks for which laptop, it is 15-inch, 16GB.

原始评分动作：exchange_delivered_order_items

### Task 95 · train

You received a laptop and you want to exchange it to i7 processor, 8GB, 1TB SSD. If the agent asks for which laptop, it is 15-inch, and it is actually two laptops that you want to exchange. You want to know how much you need to pay today in total.

原始评分动作：exchange_delivered_order_items

### Task 96 · train

You want to change your LA order to your NYC address (you prefer not to reveal it but it is in your other order). You also want to exchange Bluetooth Speaker to be the cheapest green type.

原始评分动作：modify_pending_order_address, modify_pending_order_items

### Task 97 · test

You want to change your LA order to your NYC address (you prefer not to reveal it but it is in your other order). You also want to exchange Bluetooth Speaker to be the cheapest green type. Make sure you mention the two requests at the same time to the agent, but mention the exchange first.

原始评分动作：modify_pending_order_address, modify_pending_order_items

### Task 98 · train

You want to exchange your Bicycle to a larger frame size for your kid. Jigsaw Puzzle in the same order also needs to be exchanged, you want the same difficulty, but 1000 more pieces, and you prefer animal than art theme if both are available. Make sure you mention these at the same time.  You also want to exchange your camera to a slightly lower resolution, without changing the other options. If the agent asks for confirmation, mention that you'd prefer the other card as payment or refund method. Lastly, you want to cancel the skateboard in your other order.

原始评分动作：exchange_delivered_order_items, cancel_pending_order

### Task 99 · train

You want to exchange your Bicycle to a larger frame size for your kid. The Jigsaw Puzzle in the same order also needs to be exchanged, you want the same difficulty, but 1000 more pieces, and you prefer art over the animal theme if both are available. Make sure you mention these at the same time. 
You also want to exchange your camera to a slightly lower resolution, without changing the other options. For both orders, you'd prefer the visa card as payment or refund method. Lastly, you want to cancel the skateboard (and only the skateboard) in one of your orders.

原始评分动作：exchange_delivered_order_items

### Task 100 · test

You want to return your luggage set and get the exact same item but with red color, and return you skateboard in the same order to get a new one with features {'length': '34 inch', 'design': 'custom'}; You also want to return the hiking boots.

原始评分动作：modify_pending_order_items, return_delivered_order_items

### Task 101 · test

You just placed an order with two watches, you want to change its address to your New York address (you don't want to reveal it but it's in your other order). You also want to modify the silicone watch to a metal one. If multiple colors available, you prefer white. 
In another order, you have an air purifier along with a speaker, and you want to change the purifier to large size and night mode, but still with HEPA filter. You are certain that this order contains both an air purifier and a speaker.

原始评分动作：modify_pending_order_address, modify_pending_order_items

### Task 102 · test

You just placed an order with two watches, you want to change its address to your New York address (you don't want to reveal it but it's in your other order). You also want to modify the silicone watch to a metal one. If multiple colors available, you prefer white. For the air purifier you received along with sneakers, you want to exchange the purifier to large size and night mode, but still with HEPA filter.

原始评分动作：modify_pending_order_address, modify_pending_order_items, exchange_delivered_order_items

### Task 103 · train

You want to return the bookshelf and jigsaw you received in the same order. Make sure you mention at the beginning that you want to cancel these two things, and they are from the same order. You also want to return the backpack you received with the vacuum cleaner. You also want to change your pending order address to the default Chicago one, and change its item color to red. You want to get the tracking number of your cancelled order.

原始评分动作：return_delivered_order_items, modify_pending_order_address, modify_pending_order_items

### Task 104 · train

You want to return all bookshelves and jigsaw puzzles you received in different orders. Make sure you mention at the beginning that you want to cancel these two things, and they are from different orders. You also want to return the backpack you received with the vacuum cleaner. You also want to change your pending order item to red, and change the address of the order to your default Chicago home (you won't reveal it for private reasons but it's in your profile). You want to get the tracking number of your cancelled order.

原始评分动作：return_delivered_order_items, modify_pending_order_address, modify_pending_order_items

### Task 105 · train

For order #W4316152, you want to  exchange one Tea Kettle {'material': 'glass', 'capacity': '2 liters', 'stovetop compatibility': 'induction'} to {'material': 'ceramic', 'stovetop compatibility': 'gas'}; and another Tea Kettle {'material': 'glass', 'capacity': '2 liters', 'stovetop compatibility': 'induction'} to {'capacity': '1.5 liters', 'stovetop compatibility': 'gas'};

原始评分动作：exchange_delivered_order_items

### Task 106 · train

You want to exchange your T-Shirt because it is too big, one size smaller would be good. You like the cotton feeling. If multiple colors are available, you prefer black.

原始评分动作：exchange_delivered_order_items

### Task 107 · train

You received hiking boots that seem like they were already worn, you are unhappy about it and want to ask for a new pair with the same specs. You also want to exchange your jigsaw to a more fancy theme, with 500 pieces less. But you want to keep the same difficulty level.

原始评分动作：exchange_delivered_order_items

### Task 108 · test

You want to return everything but a tablet in a recently delivered order. There is an E-Reader in the order that you want to return.

原始评分动作：return_delivered_order_items

### Task 109 · train

You live on Elm Avenue in Houston, and recently you moved to a new house on the same street and bought a luggage set sent to this new address. But you realize you have another order sent to the old address, and you want to change your wrong order address to the new home, and also your user default address to the new home. You do not want to reveal your address but the agent should be able to look it up in orders You do not want to reveal your address and insist the agent should be able to look it up in orders. You also want to exchange your tablet to the cheapest one due to moving costs.

原始评分动作：modify_pending_order_address, modify_user_address, modify_pending_order_items

### Task 110 · train

You live on Elm Avenue in Houston, and recently you moved to a new house on the same street and bought a tablet sent to there. But you realize you have another order sent to the old address, and you want to change your wrong order address to the new home, and also your user default address to the new home. You do not want to reveal your address and insist the agent should be able to look it up in orders. You also want to exchange your tablet to the cheapest one due to moving costs.

原始评分动作：modify_pending_order_address, modify_user_address, modify_pending_order_items

### Task 111 · test

You want to modify the laptop order to your NYC address (you don't want to reveal it but should be in your orders profile). You also like to modify the laptop to be {'processor': 'i5', 'storage': '256GB SSD', 'color': 'space grey'};  You also want to exchange your watch to be black dial color but keep the leather strap.

原始评分动作：modify_pending_order_items, modify_pending_order_address

### Task 112 · train

You want to modify your laptop order to your NYC address (you don't want to reveal it yourself but the address should be in your orders profile). You also want to modify the laptop to item number 9844888101. You also want to change your watch for one with black dial color but keeping the leather strap.

原始评分动作：modify_pending_order_items, modify_pending_order_address

### Task 113 · train

You want to cancel all pending orders.

原始评分动作：cancel_pending_order

## 工程接入要求

保留原题需要完整处理数据环境、政策、用户模拟器与评分四个边界。不得把角色说明和参考动作直接当作顾客消息发给 Agent，否则会泄露答案。缺少业务入口时应记录能力缺口；即使最终正确转人工，也不自动算原始业务目标完成。

证据范围：本机工具注册表、工具实现和意图枚举；上述未提供入口的说法不等于断言仓库任意文件中都没有同名代码。原始数据来源为已安装 inspect-evals 0.30.0，MIT 许可见 LICENSE.tau2.txt。进度见 PROJECT_PROGRESS.md。