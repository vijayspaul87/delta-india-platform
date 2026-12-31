import { useState } from "react";
import { put } from "../api";
import { confirmRecord, okConfirm, type ConfirmBoard } from "../confirmTest";
import { useAction } from "../hooks";

/** RSI level and candle limit of the paper confirmation test, in the chart's Indicators menu. */
export function ConfirmSettings({ board, onSaved }: { board: ConfirmBoard; onSaved: () => void }) {
  const [rsi, setRsi] = useState(String(board.settings.rsi));
  const [candles, setCandles] = useState(String(board.settings.candles));
  const { busy, error, run } = useAction();
  const ok = okConfirm(Number(rsi || NaN), Number(candles || NaN));
  const same = Number(rsi) === board.settings.rsi && Number(candles) === board.settings.candles;
  return (
    <form
      className="confirm-settings"
      data-testid="confirm-settings"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          await put("/market/confirm-settings", { rsi: Number(rsi), candles: Number(candles) });
          onSaved();
        });
      }}
    >
      <b>🧪 Confirmation (paper only)</b>
      <label>
        BUY: RSI over (SELL under {100 - (Number(rsi) || 60)})
        <input type="number" min={50} max={80} step="any" value={rsi} onChange={(e) => setRsi(e.target.value)} />
      </label>
      <label>
        Cancel after (candles)
        <input type="number" min={5} max={200} step={1} value={candles} onChange={(e) => setCandles(e.target.value)} />
      </label>
      <button type="submit" className="small" disabled={busy || !ok || same}>
        Save
      </button>
      {!ok && <p className="neg small">RSI 50 to 80, candles 5 to 200.</p>}
      {error && <p className="neg small">{error}</p>}
      <p className="muted small">Changes count from the next signal. {confirmRecord(board.record)}</p>
    </form>
  );
}
