-- Boards paired to a NEAR account, and the one-time codes used to pair them.
-- A board never accepts inbound connections: it dials out to the relay with
-- its device token. Only the hash of that token is stored here.

CREATE TABLE devices (
  id TEXT PRIMARY KEY,
  owner_account TEXT NOT NULL,
  name TEXT NOT NULL,
  board_id TEXT,
  hostname TEXT,
  token_hash TEXT UNIQUE,
  remote_enabled INTEGER NOT NULL DEFAULT 1,
  connected_at INTEGER,
  disconnected_at INTEGER,
  created_at INTEGER NOT NULL
);
CREATE INDEX devices_owner ON devices (owner_account);

CREATE TABLE pair_codes (
  code TEXT PRIMARY KEY,
  poll_hash TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  hostname TEXT,
  board_id TEXT,
  expires_at INTEGER NOT NULL,
  device_id TEXT
);
