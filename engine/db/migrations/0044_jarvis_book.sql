-- Jarvis's paper book is bot_trades with strategy 'jarvis' (paper only). This table grades
-- its second opinions: the verdict it gave on a bot trade when it opened, scored when the
-- trade closes (AGREE right on a win, DISAGREE right on a loss, CAUTION not scored).
CREATE TABLE IF NOT EXISTS jarvis_verdicts (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    task_id     BIGINT REFERENCES jarvis_tasks (id) ON DELETE SET NULL,
    trade_id    BIGINT NOT NULL UNIQUE,
    symbol      TEXT NOT NULL,
    strategy    TEXT NOT NULL,
    verdict     TEXT NOT NULL CHECK (verdict IN ('AGREE', 'CAUTION', 'DISAGREE'))
);
CREATE INDEX IF NOT EXISTS jarvis_verdicts_ts ON jarvis_verdicts (ts);
