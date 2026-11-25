-- -----------------------------------------------------------------------------
-- V015 — 区分"没有响应"和"响应有问题"
--
-- 现状：一次传输失败被记成 `parse_error = 'MODEL_REQUEST_FAILED'`。这一句话同时覆盖了
-- 连接超时、连接被重置、429、502 —— 四种完全不同的处置方式挤在同一个字符串里：
--   超时    -> 退避重试
--   429     -> 降速 / 退避
--   5xx     -> 换实例 / 重试
--   连接失败 -> 检查网络与 DNS
-- 结果是"下次再遇到还是只能猜"。
--
-- 因此拆成两列，语义互斥：
--   * `transport_error` —— 请求没有拿到响应：TIMEOUT_* / CONNECT_ERROR / TRANSPORT_ERROR
--   * `http_status`     —— 拿到了响应，但状态码不是 2xx（429/500/503...）
-- `parse_error` 只保留"响应体读不出来"（MISSING_CONTENT / NOT_JSON / NOT_OBJECT）。
--
-- 为什么 http_status 单独一列而不是拼进字符串：它是一个能比较、能聚合的值。
-- "过去一小时 429 占比"这种问题，用字符串要正则，用整数是一行 SQL。
-- -----------------------------------------------------------------------------

ALTER TABLE agent.llm_calls
    ADD COLUMN transport_error TEXT,
    ADD COLUMN http_status     INTEGER CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599);

COMMENT ON COLUMN agent.llm_calls.transport_error IS
    'Why no usable response arrived: TIMEOUT_*, CONNECT_ERROR, TRANSPORT_ERROR. NULL when a response came.';
COMMENT ON COLUMN agent.llm_calls.http_status IS
    'Status code of a non-2xx response, when one arrived. NULL when the request never completed.';
