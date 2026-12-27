import { signedUsd } from "../format";
import type { MissedGroup } from "../missedIdeas";

const cls = (v: number) => (v >= 0 ? "pos" : "neg");

/** How many stops came after a good profit, and what the same ideas made with room. */
export function RoomLine({ g }: { g: MissedGroup }) {
  const r = g.room;
  if (!r.ideas) return null;
  return (
    <p className="small" data-testid="room-line">
      {g.stop > 0 && (
        <>
          <b>
            {g.gave_back} of {g.stop}
          </b>{" "}
          stopped ideas were 1R or more ahead first.{" "}
        </>
      )}
      With room (stop 4 times as far, a quarter of the lots, trailing), the same {r.ideas} idea
      {r.ideas === 1 ? "" : "s"}: <b className={cls(r.pnl_usd)}>{signedUsd(r.pnl_usd)}</b> instead of{" "}
      <b className={cls(r.tight_usd)}>{signedUsd(r.tight_usd)}</b>
      {r.running ? ` (${r.running} still running)` : ""}.
    </p>
  );
}
