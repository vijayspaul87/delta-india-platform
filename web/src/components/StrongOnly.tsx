import type { AlertRoute } from "../alertRoute";
import { put } from "../api";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, ErrorText, toast } from "./ui";

/** Settings > Alerts: only STRONG and PROBABLE buys and sells to the phone and Mattermost, or every idea. */
export function StrongOnly() {
  const q = useQuery<AlertRoute>("/push/route", { topics: ["alerts"] });
  const a = useAction();
  const r = q.data;
  const flip = () =>
    a.run(async () => {
      await put("/push/route", { strong_only: !r?.strong_only });
      toast("ok", r?.strong_only ? "Every trade idea is sent again" : "Only STRONG and PROBABLE are sent now");
      q.reload();
    });
  return (
    <Card
      title="Only STRONG and PROBABLE alerts"
      actions={
        r && (
          <button type="button" className={r.strong_only ? "" : "primary"} disabled={a.busy} onClick={() => void flip()}>
            {r.strong_only ? "Turn off" : "Turn on"}
          </button>
        )
      }
    >
      <ErrorText error={q.error ?? a.error} />
      {r && (
        <div data-testid="strong-only">
          <p>
            <Badge kind={r.strong_only ? "ok" : ""}>{r.strong_only ? "on" : "off"}</Badge>{" "}
            {r.strong_only
              ? "Your phone and Mattermost get only STRONG and PROBABLE buys and sells, and how they ended. Weaker ideas stay in the app."
              : "Every trade idea goes to Mattermost, and the important ones to your phone."}
          </p>
          <p className="small">
            {r.last_sent ? (
              <>
                Last one sent: <b>{r.last_sent.title}</b> <span className="muted">{time(r.last_sent.ts)}</span>
              </>
            ) : (
              "None was sent yet."
            )}
          </p>
          {r.kept.length > 0 && (
            <p className="small">Kept in the app in 7 days: {r.kept.map((k) => `${k.name} ${k.n}`).join(", ")}.</p>
          )}
          <p className="muted small">Fills, stops, the kill switch, risk, price and news alerts always go out.</p>
        </div>
      )}
    </Card>
  );
}
