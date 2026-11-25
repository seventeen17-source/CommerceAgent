-- -----------------------------------------------------------------------------
-- V017 — 记录"这次调用试了几次"
--
-- 加重试之后，一行调用可能对应多次网络请求。如果不记次数：
--   * 一次 429 重试成功，会被当成一次顺利调用——可用性看起来比实际好；
--   * 一次 3 秒的调用分不清是"模型慢"还是"重试了两次"；
--   * 成本里多出来的 token 也解释不了。
--
-- 两张表都加，因为评测和真实 run 都要能在同一条口径下比较。
-- 默认 1 表示"一次就成"，历史行不需要回填。
-- -----------------------------------------------------------------------------

ALTER TABLE agent.llm_calls
    ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1 CHECK (attempts >= 1);

ALTER TABLE agent.eval_calls
    ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1 CHECK (attempts >= 1);

COMMENT ON COLUMN agent.llm_calls.attempts IS
    'How many transport attempts this row cost. > 1 means a retry happened.';
COMMENT ON COLUMN agent.eval_calls.attempts IS
    'How many transport attempts this row cost. > 1 means a retry happened.';
