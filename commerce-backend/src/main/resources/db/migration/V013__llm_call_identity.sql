-- -----------------------------------------------------------------------------
-- V013 — 记下"这次到底是哪个模型回答的"
--
-- 起因：`MODEL_NAME` 只能写 `deepseek-flash`。试过 `deepseek-flash-1017` 和
-- `deepseek-v4-flash-1017`，供应商都返回 400 —— 版本号在**我们这边无法表达**。但供应商的响应里
-- 自带 `id` 与 `system_fingerprint`，它们才是"同一个别名背后换了模型"的可判定证据。
--
-- 为什么存两列而不是一列：
--   * `provider_response_id` 是一次请求的身份（供应商侧可追溯），排查单次异常用；
--   * `system_fingerprint` 是**模型构建**的身份，同别名换版本时它会变、同一版本内它不变。
-- 只有后者能回答"两次失败之间模型有没有被换过"，前者回答"那一次请求是哪一条"。
--
-- 为什么允许 NULL：不是所有供应商都返回这两个字段（本地桩就不会）。写 0 或空串会把
-- "供应商没给"和"给了空值"混成一种，成本表已经踩过这个坑（见 V010 的 usage_source）。
-- -----------------------------------------------------------------------------

ALTER TABLE agent.llm_calls
    ADD COLUMN provider_response_id TEXT,
    ADD COLUMN system_fingerprint   TEXT;

COMMENT ON COLUMN agent.llm_calls.provider_response_id IS
    'Provider-assigned identity of this request, e.g. the response id. NULL when not returned.';
COMMENT ON COLUMN agent.llm_calls.system_fingerprint IS
    'Provider-reported model build fingerprint. Changes when an alias starts serving a new model.';
