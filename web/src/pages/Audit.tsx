import { Fragment, useState } from "react";
import { qs, type AuditRow } from "../api";
import { Card, Empty, ErrorText } from "../components/ui";
import { time } from "../format";
import { useDebounced, useQuery } from "../hooks";

export function Audit() {
  const [action, setAction] = useState("");
  const debounced = useDebounced(action, 400);
  const q = useQuery<AuditRow[]>(`/audit${qs({ action: debounced, limit: 500 })}`);
  const [open, setOpen] = useState<number | null>(null);
  return (
    <Card title="Audit log">
      <p className="muted">Append-only: every change, login and export. Click a row for details.</p>
      <div className="row">
        <input aria-label="Action prefix" placeholder="action prefix, e.g. api. or auth." value={action} onChange={(e) => setAction(e.target.value)} />
        <button onClick={q.reload}>Refresh</button>
      </div>
      <ErrorText error={q.error} />
      {q.data?.length ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Actor</th>
                <th>Action</th>
                <th>Target</th>
                <th>IP</th>
              </tr>
            </thead>
            <tbody>
              {q.data.map((r) => (
                <Fragment key={r.id}>
                  <tr className="clickable" onClick={() => setOpen(open === r.id ? null : r.id)}>
                    <td className="small">{time(r.ts)}</td>
                    <td>{r.actor}</td>
                    <td>{r.action}</td>
                    <td className="small mono">{r.target ?? ""}</td>
                    <td className="small">{String(r.details?.ip ?? "")}</td>
                  </tr>
                  {open === r.id && (
                    <tr>
                      <td colSpan={5}>
                        <pre className="mono small">{JSON.stringify({ before: r.before, after: r.after, details: r.details }, null, 2)}</pre>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>No entries.</Empty>
      )}
    </Card>
  );
}
