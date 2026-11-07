-- T096 (login): credential storage for the local login endpoint.
--
-- Nullable on purpose. A row without a hash simply cannot log in (the endpoint fails closed on NULL),
-- which is what external/IdP-provisioned principals look like here. Identity provisioning itself stays
-- outside this application: see `JwtProperties` and the notes in `SecurityConfig`.
ALTER TABLE commerce.users ADD COLUMN password_hash VARCHAR(100);

COMMENT ON COLUMN commerce.users.password_hash IS
    'BCrypt hash for the local/demo login endpoint; NULL means password login is unavailable for this principal.';
