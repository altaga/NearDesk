-- Single-use auth challenges for the desk BFF (Vercel). Consumed atomically
-- so two serverless instances cannot both accept the same signed challenge.
CREATE TABLE IF NOT EXISTS auth_nonces (
  nonce TEXT PRIMARY KEY,
  consumed_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_nonces_consumed ON auth_nonces (consumed_at);
