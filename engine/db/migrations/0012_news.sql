-- Market news (engine/agents/news): headlines from public RSS/Atom feeds that may move BTC /
-- ETH (crypto, forex / macro, major world events), scored by keywords. Only notable and major items are stored.
CREATE TABLE IF NOT EXISTS news_items (
    id            TEXT PRIMARY KEY,           -- sha1 of the link (or title)
    source        TEXT NOT NULL,
    topic         TEXT NOT NULL DEFAULT 'world' CHECK (topic IN ('crypto', 'forex', 'world')),
    title         TEXT NOT NULL,
    link          TEXT NOT NULL,
    summary       TEXT NOT NULL DEFAULT '',
    published_at  TIMESTAMPTZ NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    score         INT NOT NULL,
    level         TEXT NOT NULL CHECK (level IN ('notable', 'major')),
    terms         TEXT[] NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS news_items_published_idx ON news_items (published_at DESC);
