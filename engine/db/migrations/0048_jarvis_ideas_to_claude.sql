-- The build list goes to Claude Code as one change: the ideas picked on the Jarvis screen
-- become a single jarvis_code_changes row (status 'sent' here, with its id). If that change is
-- rejected, cancelled or not made, its ideas go back on the list.
ALTER TABLE jarvis_ideas DROP CONSTRAINT IF EXISTS jarvis_ideas_status_check;
ALTER TABLE jarvis_ideas ADD CONSTRAINT jarvis_ideas_status_check
    CHECK (status IN ('open', 'done', 'dismissed', 'sent'));
ALTER TABLE jarvis_ideas ADD COLUMN IF NOT EXISTS code_change_id BIGINT;
