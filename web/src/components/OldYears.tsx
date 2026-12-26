import { useState } from "react";
import { put } from "../api";
import { pnlClass, signed } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, ErrorText, toast } from "./ui";

export interface OldRow {
  strategy: string;
  name: string;
  verdict: "loser" | "minus" | "flat" | "plus";
  trades: number;
  avg_r: number;
  years: Record<string, [number, number | null]>;
  on: boolean | null; // null: only ever tested
  live: boolean;
}

export interface OldBoard {
  rows: OldRow[];
  losers_on: string[];
}

const WORD: Record<OldRow["verdict"], string> = {
  loser: "lost every year",
  minus: "lost overall",
  flat: "nothing either way",
  plus: "earned, not proven",
};

const Res = ({ v }: { v: number }) => {
  const x = Math.round(v * 100) / 100 || 0; // never "-0.00"
  return <span className={pnlClass(x)}>{signed(x)}</span>;
};

/** The app's own bots on 2020 to 2023, years nobody tuned them on; pause the losers from here. */
export function OldYears() {
  const q = useQuery<OldBoard>("/bot/old-years", { pollMs: 60_000 });
  const act = useAction();
  const b = q.data;
  const pause = (r: OldRow) =>
    act.run(async () => {
      await put(`/strategies/${r.strategy}/state`, { paused: true });
      toast("ok", `${r.name} is paused`);
      q.reload();
    });
  const on = b?.losers_on.length ?? 0;
  const [all, setAll] = useState(false);
  const first = b?.rows.filter((r) => r.verdict === "loser" && r.on) ?? [];
  const rest = b?.rows.filter((r) => !first.includes(r)) ?? [];
  const line = (r: OldRow) => (
    <li key={r.strategy} data-testid="old-bot">
      <b>{r.name}</b>{" "}
      <Badge kind={r.verdict === "loser" ? "critical" : r.verdict === "plus" ? "ok" : undefined}>{WORD[r.verdict]}</Badge>{" "}
      <Badge kind={r.live ? "critical" : undefined}>
        {r.on === null ? "only tested" : r.live ? "LIVE" : r.on ? "on" : "off"}
      </Badge>
      <p className="small">
        <Res v={r.avg_r} />R a trade ({r.trades})
        {Object.entries(r.years).map(([y, [, v]]) => (
          <span key={y}>
            {" "}
            · {y} {v == null ? "-" : <Res v={v} />}
          </span>
        ))}
      </p>
      {r.verdict === "loser" && r.on && r.strategy !== "autopilot" && (
        <button className="small" aria-label={`Pause ${r.name}`} disabled={act.busy} onClick={() => void pause(r)}>
          Pause
        </button>
      )}
      {r.verdict === "loser" && r.on && r.strategy === "autopilot" && (
        <p className="small muted">Switch it off on the Autopilot tab.</p>
      )}
    </li>
  );
  return (
    <Card title="Your bots on 2020 to 2023">
      <ErrorText error={q.error ?? act.error} />
      {b && (
        <div data-testid="old-years">
          <p>
            {on > 0 ? (
              <>
                <b>
                  {on} {on === 1 ? "bot that" : "bots that"} lost in every one of these years{" "}
                  {on === 1 ? "is" : "are"} still trading.
                </b>{" "}
                Pausing takes risk away; open trades keep their stops.
              </>
            ) : (
              <>No bot that lost in every one of these years is trading.</>
            )}
          </p>
          <p className="small muted">
            Bitcoin prices none of them was tuned on, with their default settings. Average result of a trade after
            fees, in R (1R = what the stop risks).
          </p>
          <ul className="plain">{first.map(line)}</ul>
          <button className="small" onClick={() => setAll((v) => !v)}>
            {all ? "Hide" : "Show"} the other bots ({rest.length})
          </button>
          {all && <ul className="plain">{rest.map(line)}</ul>}
        </div>
      )}
    </Card>
  );
}
