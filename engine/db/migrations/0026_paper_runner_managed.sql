-- Strategy paper trades are now run by the strategy runner itself, through the same steps as a
-- live trade (entry, fill, stop, trailing, trend-flip / target / time exits); only the exchange
-- is simulated on 1m candles. The bot ledger keeps the record but leaves these rows alone.
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS runner_managed BOOLEAN NOT NULL DEFAULT FALSE;
