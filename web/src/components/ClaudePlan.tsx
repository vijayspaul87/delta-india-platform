import { useState } from "react";
import { post } from "../api";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, ErrorText, toast } from "./ui";

/** Settings -> Claude plan: run the app's AI (Jarvis, reviews, the analyst, the market
 * journal) on the owner's Claude Pro/Max plan, connected from here (a phone is enough). The
 * server runs Claude Code's sign-in and keeps the token in its .env; it never comes here
 * (api/routes/claudeplan.py, engine/scripts/claudeconnect.py). */
interface PlanRequest {
  id: number;
  status: "pending" | "starting" | "link" | "code" | "saving" | "done" | "failed" | "cancelled";
  url: string | null;
  message: string | null;
  requested_at: string;
  finished_at: string | null;
}
export interface PlanState {
  backend: string;
  plan_on: boolean;
  api_key: boolean;
  connected_at: string | null;
  renew_by: string | null;
  deployer_alive: boolean;
  request: PlanRequest | null;
}

const OPEN = ["pending", "starting", "link", "code", "saving"];

export function ClaudePlan() {
  const q = useQuery<PlanState>("/claude-plan", { pollMs: 3000 });
  const [code, setCode] = useState("");
  const a = useAction();
  const st = q.data;
  const req = st?.request;
  const open = req && OPEN.includes(req.status) ? req : null;
  const start = () =>
    a.run(async () => {
      await post("/claude-plan/connect");
      q.reload();
    });
  const send = (r: PlanRequest) =>
    a.run(async () => {
      await post(`/claude-plan/${r.id}/code`, { code: code.trim() });
      setCode("");
      toast("ok", "Code sent: the server is checking it");
      q.reload();
    });
  const cancel = (r: PlanRequest) =>
    a.run(async () => {
      await post(`/claude-plan/${r.id}/cancel`);
      q.reload();
    });
  return (
    <div className="grid">
      <Card title="Claude plan (AI)">
        {st && (
          <p data-testid="plan-backend">
            The AI runs on:{" "}
            <Badge kind={st.plan_on ? "ok" : st.api_key ? undefined : "critical"}>
              {st.backend}
            </Badge>
          </p>
        )}
        {st?.connected_at && (
          <p className="muted">
            Connected {time(st.connected_at)}. The sign-in lasts a year: connect again
            before {time(st.renew_by!)}.
          </p>
        )}
        <p className="muted">
          Use your Claude Pro/Max plan instead of a paid API key for Jarvis, the trade
          reviews, the analyst and the market journal. Sign in with the Claude account that
          has the plan. The server keeps the sign-in to itself: it is never shown here.
        </p>
        {st && !st.deployer_alive && (
          <p className="error">
            The server's deployer is not reporting (Settings → Deployments): it runs the
            sign-in, so connecting will wait until it is back.
          </p>
        )}
        {open && (open.status === "pending" || open.status === "starting") && (
          <p data-testid="plan-wait">
            <Badge>working</Badge> {open.message ?? "Waiting for the server"}{" "}
            <button className="small" disabled={a.busy} onClick={() => void cancel(open)}>
              Cancel
            </button>
          </p>
        )}
        {open?.status === "link" && open.url && (
          <div data-testid="plan-link">
            <p>
              <b>1.</b>{" "}
              <a className="button primary" href={open.url} target="_blank" rel="noreferrer noopener">
                Open the Claude sign-in
              </a>{" "}
              and sign in. It shows a code at the end.
            </p>
            <label>
              <b>2.</b> Paste that code here
              <input
                aria-label="Sign-in code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                autoComplete="off"
                autoCapitalize="off"
                spellCheck={false}
              />
            </label>
            <div className="row">
              <button
                className="primary"
                disabled={code.trim().length < 8 || a.busy}
                onClick={() => void send(open)}
              >
                Connect
              </button>
              <button disabled={a.busy} onClick={() => void cancel(open)}>
                Cancel
              </button>
            </div>
          </div>
        )}
        {open && (open.status === "code" || open.status === "saving") && (
          <p data-testid="plan-wait">
            <Badge>working</Badge> {open.message ?? "Checking the code"}
          </p>
        )}
        {!open && req?.status === "done" && (
          <p data-testid="plan-done">
            <Badge kind="ok">connected</Badge> {req.message}
          </p>
        )}
        {!open && req?.status === "failed" && !st?.plan_on && (
          <p className="error" data-testid="plan-failed">
            Last try failed: {req.message}
          </p>
        )}
        {!open && (
          <button className="primary" disabled={a.busy || !st} onClick={() => void start()}>
            {st?.plan_on || req?.status === "done" ? "Connect again" : "Connect Claude plan"}
          </button>
        )}
        <ErrorText error={a.error ?? q.error} />
      </Card>
    </div>
  );
}
