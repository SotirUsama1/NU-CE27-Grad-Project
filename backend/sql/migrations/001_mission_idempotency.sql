BEGIN;
ALTER TABLE missions ADD COLUMN IF NOT EXISTS idempotency_key TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_missions_idempotency_key ON missions (idempotency_key);
COMMIT;
