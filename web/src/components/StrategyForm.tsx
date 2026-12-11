import { useState } from "react";
import { put } from "../api";
import { useAction } from "../hooks";
import { ErrorText, toast } from "./ui";

type Value = string | number | boolean | string[];

export interface SchemaField {
  key: string;
  label: string;
  kind: "int" | "float" | "bool" | "select" | "multi";
  group: string;
  min?: number;
  max?: number;
  step?: number;
  options?: (string | number)[];
  labels?: Record<string, string>;
  help?: string;
}

export interface StrategySchema {
  fields: SchemaField[];
  defaults: Record<string, Value>;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Settings that differ from what is saved (the form's "Save N changes"). */
export function changedKeys(fields: SchemaField[], saved: Record<string, unknown>, value: Record<string, unknown>) {
  return fields.filter((f) => !same(saved[f.key], value[f.key])).map((f) => f.key);
}

/** A strategy's settings form, built from the schema the server sends (fields, limits,
 * defaults), grouped like the Risk limits page. The server validates again on save. */
export function StrategyForm({
  name,
  schema,
  params,
  trading,
  onSaved,
}: {
  name: string;
  schema: StrategySchema;
  params: Record<string, unknown>;
  trading: boolean;
  onSaved: () => void;
}) {
  const saved: Record<string, unknown> = { ...schema.defaults, ...params };
  const [edits, setEdits] = useState<{ base: string; value: Record<string, unknown> } | null>(null);
  const baseKey = JSON.stringify(saved);
  const value = edits && edits.base === baseKey ? edits.value : saved;
  const a = useAction();
  const changed = changedKeys(schema.fields, saved, value);
  const set = (k: string, v: unknown) => setEdits({ base: baseKey, value: { ...value, [k]: v } });
  const save = () =>
    a.run(async () => {
      const body = Object.fromEntries(schema.fields.map((f) => [f.key, value[f.key]]));
      await put(`/strategies/${encodeURIComponent(name)}/params`, { params: body });
      toast("ok", `${name}: ${changed.length} setting${changed.length === 1 ? "" : "s"} saved`);
      setEdits(null);
      onSaved();
    });
  const groups = [...new Set(schema.fields.map((f) => f.group))];
  const label = (f: SchemaField, o: string | number) => f.labels?.[String(o)] ?? String(o);

  return (
    <div className="strategy-form" data-testid={`strategy-form-${name}`}>
      <div className="indicator-fields">
        {groups.map((g) => (
          <fieldset key={g}>
            <legend>{g}</legend>
            {schema.fields
              .filter((f) => f.group === g)
              .map((f) => {
                const v = value[f.key];
                const mark = changed.includes(f.key) ? " changed" : "";
                if (f.kind === "bool")
                  return (
                    <label key={f.key} className={`check${mark}`}>
                      <input type="checkbox" checked={Boolean(v)} onChange={(e) => set(f.key, e.target.checked)} />{" "}
                      {f.label}
                    </label>
                  );
                if (f.kind === "multi") {
                  const list = Array.isArray(v) ? (v as string[]) : [];
                  return (
                    <div key={f.key} className={mark}>
                      {(f.options ?? []).map((o) => (
                        <label key={String(o)} className="check">
                          <input
                            type="checkbox"
                            checked={list.includes(String(o))}
                            onChange={(e) =>
                              set(
                                f.key,
                                e.target.checked ? [...list, String(o)] : list.filter((x) => x !== String(o)),
                              )
                            }
                          />{" "}
                          {label(f, o)}
                        </label>
                      ))}
                    </div>
                  );
                }
                if (f.kind === "select")
                  return (
                    <label key={f.key} className={mark.trim()} title={f.help}>
                      {f.label}
                      <select
                        aria-label={f.label}
                        value={String(v)}
                        onChange={(e) => {
                          const o = (f.options ?? []).find((x) => String(x) === e.target.value);
                          set(f.key, o ?? e.target.value);
                        }}
                      >
                        {(f.options ?? []).map((o) => (
                          <option key={String(o)} value={String(o)}>
                            {label(f, o)}
                          </option>
                        ))}
                      </select>
                      {f.help && <span className="muted small">{f.help}</span>}
                    </label>
                  );
                return (
                  <label key={f.key} className={mark.trim()}>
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
                        if (e.target.value !== "" && Number.isFinite(n)) set(f.key, f.kind === "int" ? Math.round(n) : n);
                      }}
                    />
                  </label>
                );
              })}
          </fieldset>
        ))}
      </div>
      <ErrorText error={a.error} />
      <div className="row">
        <button className="primary" disabled={a.busy || changed.length === 0} onClick={() => void save()}>
          {changed.length ? `Save ${changed.length} change${changed.length === 1 ? "" : "s"}` : "No changes"}
        </button>
        {changed.length > 0 && (
          <button disabled={a.busy} onClick={() => setEdits(null)}>
            Undo
          </button>
        )}
        <button disabled={a.busy} onClick={() => setEdits({ base: baseKey, value: { ...schema.defaults } })}>
          Reset to defaults
        </button>
      </div>
      <p className="muted small">
        {trading
          ? "This strategy trades: saving asks you to confirm it's you."
          : "Not trading yet: saving needs no code. Once it trades (paper or live), changes ask you to confirm it's you."}
      </p>
    </div>
  );
}
