-- -----------------------------------------------------------------------------
-- V014 — 把"我们发出去的东西"也记下来
--
-- 事故：用 PowerShell 发中文请求，body 在编码时被替换成 `?`，服务端收到 `???????????,???? order-001`，
-- 模型据此判 UNKNOWN。我们查了提示词、模型版本、供应商路由——因为库里只有模型的回答，没有我们的问题。
--
-- 三列合起来才能回答"输入有没有被破坏"：
--   * `request_sha256`   —— 两次调用是不是同一份输入（改名、顺序、任何字节差异都会变）；
--   * `request_chars`    —— JSON 文本的字符数；
--   * `request_utf8_bytes` —— JSON 文本按 UTF-8 编码后的字节数。
-- 后两者之比是最便宜的编码探测器：26 个中文字符在 UTF-8 下是 78 字节，被替换成 `?` 后是 26 字节。
-- 只存字符数看不出这件事，只存哈希也看不出——哈希只会说"不一样"，说不出"少了 52 个字节"。
--
-- 存的是**发送的原始字节**的哈希，不是重新序列化的结果：序列化两次再比哈希，等于用一把会自己变的尺子量。
-- -----------------------------------------------------------------------------

ALTER TABLE agent.llm_calls
    ADD COLUMN request_sha256     TEXT,
    ADD COLUMN request_chars      INTEGER CHECK (request_chars IS NULL OR request_chars >= 0),
    ADD COLUMN request_utf8_bytes INTEGER CHECK (request_utf8_bytes IS NULL OR request_utf8_bytes >= 0);

COMMENT ON COLUMN agent.llm_calls.request_sha256 IS
    'SHA-256 of the exact JSON bytes sent to the provider.';
COMMENT ON COLUMN agent.llm_calls.request_chars IS
    'Character count of the JSON text; compare with request_utf8_bytes to detect encoding damage.';
COMMENT ON COLUMN agent.llm_calls.request_utf8_bytes IS
    'UTF-8 byte count of the JSON text. Non-ASCII text must be strictly larger than the char count.';
