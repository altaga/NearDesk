-- NearDesk cloud ledger: AI credit per NEAR account, plus the desk-wide ceiling.
-- Money is stored as integer micro-USD (1 USD = 1_000_000) so nothing drifts.

CREATE TABLE account_credits (
  account_id TEXT PRIMARY KEY,
  allocated_u INTEGER NOT NULL DEFAULT 0,
  spent_u INTEGER NOT NULL DEFAULT 0,
  reserved_u INTEGER NOT NULL DEFAULT 0,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  calls INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL
);

-- One row: everything the desk has spent against its hard ceiling.
CREATE TABLE desk_totals (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  spent_u INTEGER NOT NULL DEFAULT 0,
  reserved_u INTEGER NOT NULL DEFAULT 0,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  calls INTEGER NOT NULL DEFAULT 0
);
INSERT INTO desk_totals (id) VALUES (1);

CREATE TABLE usage_ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id TEXT NOT NULL,
  tier TEXT NOT NULL,
  model TEXT NOT NULL,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  cost_u INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
CREATE INDEX usage_ledger_account ON usage_ledger (account_id, created_at);

-- Who changed whose credit, and when.
CREATE TABLE credit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id TEXT NOT NULL,
  by_account TEXT NOT NULL,
  action TEXT NOT NULL,
  from_u INTEGER NOT NULL,
  to_u INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX credit_events_account ON credit_events (account_id, created_at);

CREATE TABLE rate_limits (
  bucket TEXT PRIMARY KEY,
  window_start INTEGER NOT NULL,
  count INTEGER NOT NULL
);
