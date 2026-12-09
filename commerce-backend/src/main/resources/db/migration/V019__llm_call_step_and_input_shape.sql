-- -----------------------------------------------------------------------------
-- V019 — 模型调用补上“第几步”和“给模型看了什么形状的输入”
--
-- 1) step_index
-- V010 当时不加这一列，理由是“还没有按 step 聚合的消费方，先造一个填不准的列不如不造”。
-- 现在消费方有了：要把一次 run 的模型调用和工具调用排成一条时间线。只按 `created_at` 排，
-- 同一步内的先后、以及两张表各自写入的时刻差，都会让顺序变成猜的。
-- 填得准的条件也有了：节点进入时先扣一步（`spend_one_step`），随后才调用模型，所以
-- “这次调用发生在第几步”在调用点是确定的值，和 `agent.tool_executions.step_index` 是同一个计数。
--
-- 不加 UNIQUE (run_id, step_index)：一次调用一行，而一个步骤将来可能调用不止一次模型；
-- 工具表的唯一约束表达的是“一步一次工具调用”，那不是模型侧的事实。
-- 允许 NULL：本迁移之前的行没有这个事实，回填一个猜出来的序号比空着更糟。
--
-- 2) 输入的形状，而不是输入的原文
-- `request_sha256` 只能回答“两次输入是否相同”，回答不了“哪里不同”。这里补四个不含任何
-- 用户文字的量：
--   * `system_prompt_sha256` —— 提示词版本。两次调用结果不同，先看这个是否变了；
--   * `user_prompt_chars`    —— 用户侧内容的字符数；
--   * `turns_shown` / `turns_omitted` —— 这次给模型看了几轮、因压缩省略了几轮。
-- 不存提示词原文：它含用户原话，而 `agent.*` 的保留策略只清 `raw_content`；多存一份原文
-- 就多一处要脱敏、要清理、会泄漏的地方。排查“模型为什么这么答”所需的是形状和版本，原话
-- 仍在 run 的 turns 里，受同一套保留策略管。
-- `turns_*` 只有理解请求的调用才有；证据路由的输入不是对话，留 NULL。
-- -----------------------------------------------------------------------------

ALTER TABLE agent.llm_calls
    ADD COLUMN step_index           INTEGER CHECK (step_index IS NULL OR step_index >= 1),
    ADD COLUMN system_prompt_sha256 TEXT
        CHECK (system_prompt_sha256 IS NULL OR system_prompt_sha256 ~ '^[0-9a-f]{64}$'),
    ADD COLUMN user_prompt_chars    INTEGER CHECK (user_prompt_chars IS NULL OR user_prompt_chars >= 0),
    ADD COLUMN turns_shown          INTEGER CHECK (turns_shown IS NULL OR turns_shown >= 1),
    ADD COLUMN turns_omitted        INTEGER CHECK (turns_omitted IS NULL OR turns_omitted >= 0),
    ADD CONSTRAINT chk_llm_calls_turns_pairing
        CHECK ((turns_shown IS NULL) = (turns_omitted IS NULL));

COMMENT ON COLUMN agent.llm_calls.step_index IS
    'Run step during which the call was made; the same counter as agent.tool_executions.step_index.';
COMMENT ON COLUMN agent.llm_calls.system_prompt_sha256 IS
    'SHA-256 of the system prompt text: which prompt version this call used.';
COMMENT ON COLUMN agent.llm_calls.user_prompt_chars IS
    'Character count of the user-side prompt. No customer text is stored.';
COMMENT ON COLUMN agent.llm_calls.turns_shown IS
    'Customer turns the model was shown. Set only for request understanding.';
COMMENT ON COLUMN agent.llm_calls.turns_omitted IS
    'Oldest customer turns left out by context compression. Set only for request understanding.';

-- 一条 run 的模型调用与工具调用排在一起。step_index 为空的旧行排在最后，再按时间排，
-- 这样旧数据仍可读，只是不再假装有步骤顺序。
CREATE VIEW agent.v_run_timeline AS
SELECT run_id,
       step_index,
       'MODEL'::text                                   AS kind,
       purpose::text                                   AS name,
       coalesce(transport_error, parse_error, 'OK')    AS outcome,
       latency_ms,
       created_at
FROM agent.llm_calls
UNION ALL
SELECT run_id,
       step_index,
       'TOOL'::text                                    AS kind,
       tool_name::text                                 AS name,
       status::text                                    AS outcome,
       latency_ms,
       created_at
FROM agent.tool_executions;
