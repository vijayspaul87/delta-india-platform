import { useState } from "react";
import {
  post,
  type DeployCommit,
  type DeployRequest,
  type DeployStatus,
} from "../api";
import { Badge, Card, Empty, ErrorText, Modal, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";

const CI_KIND: Record<string, string> = {
  success: "ok",
  failure: "critical",
  pending: "important",
};
const STATUS_KIND: Record<DeployRequest["status"], string> = {
  pending: "info",
  waiting_flat: "important",
  running: "important",
  done: "ok",
  failed: "critical",
  rolled_back: "critical",
  cancelled: "",
};
const short = (sha: string | null | undefined) => (sha ?? "").slice(0, 7);

/** Which commits a deploy of `target` brings in (pending is newest first). */
export function includedCommits(
  pending: DeployCommit[],
  target: string,
): DeployCommit[] {
  const i = pending.findIndex((c) => c.sha === target);
  return i < 0 ? [] : pending.slice(i);
}

function Ci({ ci }: { ci?: string }) {
  return <Badge kind={CI_KIND[ci ?? ""]}>CI {ci ?? "unknown"}</Badge>;
}

export function Deployments() {
  const q = useQuery<DeployStatus>("/deploy", { pollMs: 5000 });
  const [asking, setAsking] = useState<{
    kind: "deploy" | "rollback";
    c: DeployCommit;
  } | null>(null);
  const [logOf, setLogOf] = useState<DeployRequest | null>(null);
  const a = useAction();
  const st = q.data?.state;
  const open = q.data?.requests.find((r) =>
    ["pending", "waiting_flat", "running"].includes(r.status),
  );
  const cancel = (r: DeployRequest) =>
    a.run(async () => {
      await post(`/deploy/${r.id}/cancel`);
      toast("ok", "Deploy cancelled");
      q.reload();
    });
  const blocked = (c: DeployCommit) =>
    !!open || !st?.deployer_alive || (st.require_ci && c.ci !== "success");
  return (
    <div className="grid">
      <Card title="Server version">
        <ErrorText error={q.error ?? a.error} />
        {q.data && !st && (
          <Empty>
            The server's deployer has not reported yet (see SERVER_RUNBOOK,
            "Deploying from the app").
          </Empty>
        )}
        {st && (
          <dl>
            <dt>Running</dt>
            <dd>
              <code>{short(st.head)}</code> {st.recent[0]?.subject}
            </dd>
            <dt>Deployer</dt>
            <dd>
              {st.deployer_alive ? (
                <Badge kind="ok">online</Badge>
              ) : (
                <Badge kind="critical">offline</Badge>
              )}{" "}
              checked {time(st.checked_at)}
              {st.fetch_error && (
                <span className="error">
                  {" "}
                  · git fetch failed: {st.fetch_error}
                </span>
              )}
            </dd>
            <dt>Open positions</dt>
            <dd>{q.data?.open_positions ?? 0}</dd>
          </dl>
        )}
        {open && (
          <p>
            <Badge kind={STATUS_KIND[open.status]}>
              {open.status.replace("_", " ")}
            </Badge>{" "}
            {open.kind} <code>{short(open.target)}</code> requested{" "}
            {time(open.requested_at)}{" "}
            {open.status !== "running" && (
              <button
                className="small"
                onClick={() => void cancel(open)}
                disabled={a.busy}
              >
                Cancel
              </button>
            )}
          </p>
        )}
      </Card>
      {st && (
        <Card title={`Available updates (${st.pending.length})`}>
          {st.pending.length ? (
            <ul className="list">
              {st.pending.map((c, i) => (
                <li key={c.sha}>
                  <code>{short(c.sha)}</code> <b>{c.subject}</b>{" "}
                  <Ci ci={c.ci} />{" "}
                  <span className="muted small">{time(c.date)}</span>{" "}
                  <button
                    className={i === 0 ? "small primary" : "small"}
                    disabled={blocked(c)}
                    onClick={() => setAsking({ kind: "deploy", c })}
                  >
                    Deploy{i === 0 ? " latest" : " up to here"}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>The server runs the latest commit on main.</Empty>
          )}
        </Card>
      )}
      {st && st.recent.length > 1 && (
        <Card title="Roll back">
          <ul className="list">
            {st.recent.slice(1, 8).map((c) => (
              <li key={c.sha}>
                <code>{short(c.sha)}</code> {c.subject}{" "}
                <span className="muted small">{time(c.date)}</span>{" "}
                <button
                  className="small"
                  disabled={!!open || !st.deployer_alive}
                  onClick={() => setAsking({ kind: "rollback", c })}
                >
                  Roll back to this
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card title="History">
        {q.data?.requests.length ? (
          <table>
            <thead>
              <tr>
                <th>When</th>
                <th>What</th>
                <th>Result</th>
                <th>By</th>
              </tr>
            </thead>
            <tbody>
              {q.data.requests.map((r) => (
                <tr key={r.id}>
                  <td>{time(r.requested_at)}</td>
                  <td>
                    {r.kind} <code>{short(r.previous)}</code>→
                    <code>{short(r.target)}</code>
                    {r.when_flat && (
                      <span className="muted small"> (when flat)</span>
                    )}
                  </td>
                  <td>
                    <Badge kind={STATUS_KIND[r.status]}>
                      {r.status.replace("_", " ")}
                    </Badge>{" "}
                    <span className="small">{r.message}</span>
                    {r.log && (
                      <button className="small link" onClick={() => setLogOf(r)}>
                        Log
                      </button>
                    )}
                  </td>
                  <td className="small">{requester(r.requested_by)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>No deploys yet.</Empty>
        )}
      </Card>
      {asking && st && (
        <Confirm
          kind={asking.kind}
          commit={asking.c}
          included={
            asking.kind === "deploy"
              ? includedCommits(st.pending, asking.c.sha)
              : []
          }
          openPositions={q.data?.open_positions ?? 0}
          onClose={() => setAsking(null)}
          onDone={() => {
            setAsking(null);
            q.reload();
          }}
        />
      )}
      {logOf && (
        <Modal title={`Deploy #${logOf.id} log`} onClose={() => setLogOf(null)}>
          <pre className="log">{logOf.log}</pre>
          <button onClick={() => setLogOf(null)}>Close</button>
        </Modal>
      )}
    </div>
  );
}

function Confirm({
  kind,
  commit,
  included,
  openPositions,
  onClose,
  onDone,
}: {
  kind: "deploy" | "rollback";
  commit: DeployCommit;
  included: DeployCommit[];
  openPositions: number;
  onClose: () => void;
  onDone: () => void;
}) {
  const [typed, setTyped] = useState("");
  const [whenFlat, setWhenFlat] = useState(openPositions > 0);
  const a = useAction();
  const go = () =>
    a.run(async () => {
      await post("/deploy", {
        kind,
        target: commit.sha,
        when_flat: whenFlat,
        confirm: typed,
      });
      toast(
        "ok",
        whenFlat
          ? "Deploy queued: it starts when you are flat"
          : "Deploy queued: it starts within a minute",
      );
      onDone();
    });
  return (
    <Modal
      title={
        kind === "deploy"
          ? `Deploy ${short(commit.sha)}?`
          : `Roll back to ${short(commit.sha)}?`
      }
      danger
      onClose={onClose}
    >
      {included.length > 0 && (
        <>
          <p>This deploys {included.length} commit(s):</p>
          <ul className="list small">
            {included.map((c) => (
              <li key={c.sha}>
                <code>{short(c.sha)}</code> {c.subject} <Ci ci={c.ci} />
              </li>
            ))}
          </ul>
        </>
      )}
      {kind === "rollback" && (
        <p>
          The server goes back to “{commit.subject}”. Database changes are not
          undone.
        </p>
      )}
      <p className="muted">
        Every service is rebuilt and restarted (about 1-3 minutes without the
        app, agents or alerts). If anything is unhealthy afterwards, the server
        goes back to the current version on its own.
      </p>
      {openPositions > 0 && (
        <p className="error">
          {openPositions} position(s) open. Brackets stay on the exchange, but
          nothing manages them during the restart.
        </p>
      )}
      <label className="row">
        <input
          type="checkbox"
          checked={whenFlat}
          onChange={(e) => setWhenFlat(e.target.checked)}
        />{" "}
        Deploy only when flat (no open positions)
      </label>
      <label>
        Type DEPLOY to confirm
        <input
          aria-label="Type DEPLOY"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          autoComplete="off"
        />
      </label>
      <div className="row">
        <button
          className="danger"
          disabled={typed !== "DEPLOY" || a.busy}
          onClick={() => void go()}
        >
          {kind === "deploy" ? "Deploy" : "Roll back"}
        </button>
        <button onClick={onClose}>Cancel</button>
      </div>
      <ErrorText error={a.error} />
    </Modal>
  );
}

/** "user:vijay" -> "vijay"; "mattermost:<user id>" -> "Mattermost" (the id means nothing to people). */
export function requester(by: string): string {
  if (by.startsWith("mattermost:")) return "Mattermost";
  if (by.startsWith("server:")) return `${by.slice(7)} (terminal)`;
  return by.replace(/^user:/, "");
}
