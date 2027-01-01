import { put } from "../api";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, ErrorText, toast } from "./ui";

/** GET /bot/paper-quality (engine/analysis/paperquality.py). */
export interface PaperQualityBoard {
  on: boolean;
  best: { strategy: string; name: string }[];
  held: { strategy: string; name: string; n: number; saved: number; missed: number }[];
}

/** Bot > Overview: only the strategies that earned on old and new prices trade on paper. */
export function PaperQuality({ onChange }: { onChange?: () => void }) {
  const q = useQuery<PaperQualityBoard>("/bot/paper-quality", { pollMs: 60_000 });
  const a = useAction();
  const b = q.data;
  const flip = () =>
    a.run(async () => {
      await put("/bot/paper-quality", { on: !b?.on });
      toast("ok", b?.on ? "Every paper bot may trade again" : "Only the best two trade on paper now");
      q.reload();
      onChange?.();
    });
  return (
    <Card
      title="Quality trades only (paper)"
      actions={
        b && (
          <button type="button" className={b.on ? "" : "primary"} disabled={a.busy} onClick={() => void flip()}>
            {b.on ? "Turn off" : "Turn on"}
          </button>
        )
      }
    >
      <ErrorText error={q.error ?? a.error} />
      {b && (
        <div data-testid="paper-quality">
          <p>
            <Badge kind={b.on ? "ok" : ""}>{b.on ? "on" : "off"}</Badge>{" "}
            {b.on ? (
              <>
                Only <b>{b.best.map((x) => x.name).join(" and ")}</b> open paper trades. Expect one or two a week.
              </>
            ) : (
              "Every paper bot may trade."
            )}
          </p>
          {b.held.length > 0 && (
            <ul className="small">
              {b.held.map((h) => (
                <li key={h.strategy}>
                  {h.name}: {h.n} held back · {h.saved} would have hit the stop, {h.missed} the target
                </li>
              ))}
            </ul>
          )}
          <p className="muted small">
            These two earned on old and new prices; neither is proven. Live trading is not touched, and open paper trades
            keep their stops.
          </p>
        </div>
      )}
    </Card>
  );
}
