import { useState } from "react";
import {
  SOUND_LABELS,
  loadPrefs,
  play,
  savePrefs,
  type SoundKind,
  type SoundPrefs,
} from "../sounds";
import { Card } from "./ui";

/** Settings -> Alerts: sounds and vibration for order events, on this device. */
export function SoundSettings() {
  const [prefs, setPrefs] = useState<SoundPrefs>(loadPrefs);
  const change = (p: Partial<SoundPrefs>) => {
    const next = { ...prefs, ...p };
    savePrefs(next);
    setPrefs(next);
  };
  const canVibrate = typeof navigator !== "undefined" && "vibrate" in navigator;
  return (
    <Card title="Sounds & vibration (this device)">
      <p className="small muted">
        While TradeArena is open: orders placed, changed, cancelled and filled,
        positions closed (in profit or at a loss), rejected orders and the kill
        switch. Also for orders from the bot, Mattermost, TradingView and
        Delta's own app.
      </p>
      <div className="row">
        <label className="check">
          <input
            type="checkbox"
            checked={prefs.sound}
            onChange={(e) => change({ sound: e.target.checked })}
          />
          Sounds
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={prefs.vibrate}
            disabled={!canVibrate}
            onChange={(e) => change({ vibrate: e.target.checked })}
          />
          Vibration
        </label>
      </div>
      {!canVibrate && (
        <p className="small muted">
          This browser cannot vibrate (iPhones do not allow it); sounds still
          work.
        </p>
      )}
      <p className="small muted">
        Try them (turn the phone's silent mode off):
      </p>
      <div className="row wrap" data-testid="sound-tests">
        {(Object.keys(SOUND_LABELS) as SoundKind[]).map((k) => (
          <button key={k} className="small" onClick={() => play(k, prefs)}>
            {SOUND_LABELS[k]}
          </button>
        ))}
      </div>
    </Card>
  );
}
