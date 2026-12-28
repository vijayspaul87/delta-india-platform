-- A login renewed on a phone whose connection dropped (api/auth.py, refresh): the refresh tokens
-- already swapped for a newer one that this device has not used yet. Its answer never arrived, so the
-- old token coming back is the same device trying again, not a stolen one. Emptied as soon as the new
-- login is used; from then on an old token ends the login, as before.
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS unconfirmed_refresh TEXT[] NOT NULL DEFAULT '{}';
