-- The kill switch remembers that a flatten was asked for, so Execution can do it (and retry it)
-- from the database even when the one bus message is lost. Jarvis's kill sets the switch only.
ALTER TABLE kill_switch ADD COLUMN IF NOT EXISTS flatten_wanted BOOLEAN NOT NULL DEFAULT FALSE;
