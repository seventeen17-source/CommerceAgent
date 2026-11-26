-- Evidence for the eval path that already exists on the production path (V012).
--
-- llm_calls has recorded content_chars / content_truncated since V012; eval_calls could not, so
-- "did the recorded output get cut at the 2000-character cap?" had to be inferred from
-- length(raw_content) = 2000. That inference cannot tell a reply of exactly 2000 characters from
-- a truncated one.

ALTER TABLE agent.eval_calls
    ADD COLUMN IF NOT EXISTS content_chars integer,
    ADD COLUMN IF NOT EXISTS content_truncated boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN agent.eval_calls.content_chars IS
    'Characters the provider returned before the 2000-character recording cap; NULL when no response.';
COMMENT ON COLUMN agent.eval_calls.content_truncated IS
    'True when raw_content was cut at the cap. Distinguishes a short-but-exact reply from a truncated one.';
