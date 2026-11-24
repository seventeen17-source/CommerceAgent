-- -----------------------------------------------------------------------------
-- V012 — 让一次失败的模型调用留下证据
--
-- 起因是一次真实 run：请求明显是退款，模型却判成 UNKNOWN，run 停在 WAITING_USER。
-- 之后重放同一 prompt 三次全部正确，于是"为什么那一次错"根本无法回答——库里只有终态，
-- 没有模型当时说的话。可诊断性的缺口不是"日志少"，是"证据没有落盘"。
--
-- 为什么存在这张表而不是单独建表：一次调用一行、一次读取就能拿到"花了多少 + 说了什么"，
-- 不需要再 join 一张同生命周期的表。代价是这张表会变大，所以 `raw_content` 必须跟
-- `agent_runs.state_json` 一样被终止 run 的保留策略回收（见 `compact_terminal_run`）。
--
-- 为什么截断而不是限长拒绝：模型输出可能很长（尤其是带推理的模型），而我们真正要看的是
-- "它把 intent 说成了什么"。截断保留前缀已经足够归因，并且 `content_truncated` 明确标记
-- "这不是全文"，避免以后有人拿截断文本当完整证据。原文长度记在 `content_chars`。
--
-- `parse_error` 只记录**我们这边**失败的那一类原因（缺 content、不是合法 JSON、不是对象）。
-- 语义校验失败（例如 intent 不在枚举里）发生在 Pydantic 层，那时 raw_content 已经落盘，
-- 归因靠读它，不靠一个可能被改写的错误码。
-- -----------------------------------------------------------------------------

ALTER TABLE agent.llm_calls
    ADD COLUMN raw_content       TEXT,
    ADD COLUMN content_chars     INTEGER CHECK (content_chars IS NULL OR content_chars >= 0),
    ADD COLUMN content_truncated BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN parse_error       TEXT;

COMMENT ON COLUMN agent.llm_calls.raw_content IS
    'Model message content as returned, truncated. NULL when the response never carried content.';
COMMENT ON COLUMN agent.llm_calls.parse_error IS
    'Our own failure to read the answer: MISSING_CONTENT / NOT_JSON / NOT_OBJECT / MODEL_REQUEST_FAILED.';
