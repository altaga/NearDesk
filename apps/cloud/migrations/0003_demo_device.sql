-- A board its owner opens to read-only evaluators (the /judging path of the desk).
-- Only the owner can set it; judge sessions can reach nothing else.

ALTER TABLE devices ADD COLUMN demo INTEGER NOT NULL DEFAULT 0;
