import { useState } from "react";
import { put } from "../api";
import { DEFAULTS, FIELDS, STRATEGY_NAME, type BayesSettings } from "../indicator/bayes";
import { useAction } from "../hooks";
import { ErrorText, toast } from "./ui";

/** Settings for the chart indicator. Changes apply to the chart at once; "Save" stores them
 * on the server (strategy "vj_bayes_ob") so every device uses the same values. */
export function IndicatorPanel({
  value,
  saved,
  onChange,
  onSaved,
  alwaysOpen = false,
}: {
  value: BayesSettings;
  saved: BayesSettings;
  onChange: (s: BayesSettings) => void;
  onSaved: (s: BayesSettings) => void;
  alwaysOpen?: boolean;
}) {
  const [toggled, setOpen] = useState(false);
  const open = alwaysOpen || toggled;
  const a = useAction();
  const dirty = JSON.stringify(value) !== JSON.stringify(saved);
  const groups = [...new Set(FIELDS.map((f) => f.group))];
  const set = (key: keyof BayesSettings, v: unknown) => onChange({ ...value, [key]: v } as BayesSettings);
  const save = () =>
    a.run(async () => {
      await put(`/strategies/${STRATEGY_NAME}/params`, { params: value });
      onSaved(value);
      toast("ok", "Indicator settings saved");
    });

  return (
    <div className="indicator-panel">
      <div className="row">
        {!alwaysOpen && (
          <button className="small" onClick={() => setOpen(!open)} aria-expanded={open}>
            {open ? "Hide settings" : "Indicator settings"}
          </button>
        )}
        {dirty && (
          <>
            <span className="badge warn" data-testid="indicator-unsaved">
              unsaved
            </span>
            <button className="small primary" onClick={() => void save()} disabled={a.busy}>
              Save
            </button>
            <button className="small" onClick={() => onChange(saved)} disabled={a.busy}>
              Undo
            </button>
          </>
        )}
      </div>
      <ErrorText error={a.error} />
      {open && (
        <div className="indicator-fields">
          {groups.map((g) => (
            <fieldset key={g}>
              <legend>{g}</legend>
              {FIELDS.filter((f) => f.group === g).map((f) => {
                const v = value[f.key];
                if (f.kind === "bool")
                  return (
                    <label key={f.key} className="check">
                      <input type="checkbox" checked={Boolean(v)} onChange={(e) => set(f.key, e.target.checked)} />{" "}
                      {f.label}
                    </label>
                  );
                if (f.kind === "select")
                  return (
                    <label key={f.key}>
                      {f.label}
                      <select value={String(v)} onChange={(e) => set(f.key, e.target.value)}>
                        {f.options.map((o) => (
                          <option key={o}>{o}</option>
                        ))}
                      </select>
                    </label>
                  );
                return (
                  <label key={f.key}>
                    {f.label}
                    <input
                      type="number"
                      aria-label={f.label}
                      min={f.min}
                      max={f.max}
                      step={f.step}
                      value={String(v)}
                      onChange={(e) => {
                        const n = Number(e.target.value);
                        if (e.target.value !== "" && Number.isFinite(n))
                          set(f.key, Math.min(f.max, Math.max(f.min, f.kind === "int" ? Math.round(n) : n)));
                      }}
                    />
                  </label>
                );
              })}
            </fieldset>
          ))}
          <div className="row">
            <button className="small" onClick={() => onChange(DEFAULTS)}>
              Reset to the script's defaults
            </button>
          </div>
          <p className="muted small">
            Same inputs as the TradingView script. Changing them here only changes this chart; the TradingView alert keeps
            its own settings. Saved as strategy <code>{STRATEGY_NAME}</code> (state: research). Once a strategy trades,
            changing it asks you to confirm it's you.
          </p>
        </div>
      )}
    </div>
  );
}
