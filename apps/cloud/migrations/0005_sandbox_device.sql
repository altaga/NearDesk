-- The throwaway board behind the desk's /judges path. Visitors get a full desk on it, and on nothing else.
-- Only a desk administrator can set it; a sandbox board is never also a read-only demo board.

ALTER TABLE devices ADD COLUMN sandbox INTEGER NOT NULL DEFAULT 0;
