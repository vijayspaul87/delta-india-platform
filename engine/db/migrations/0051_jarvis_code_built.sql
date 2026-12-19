-- A Jarvis code change built elsewhere (a Claude session committed it to main with a
-- "Jarvis-Change: #N" line): status 'built', so it is never sent to Claude a second time.
ALTER TABLE jarvis_code_changes DROP CONSTRAINT IF EXISTS jarvis_code_changes_status_check;
ALTER TABLE jarvis_code_changes ADD CONSTRAINT jarvis_code_changes_status_check CHECK (status IN (
    'proposed', 'sent', 'pr', 'ready', 'ci_failed', 'merged', 'deploying', 'deployed',
    'deploy_failed', 'rejected', 'cancelled', 'failed', 'built'));
