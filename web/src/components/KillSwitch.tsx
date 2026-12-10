// The kill switch: cancel all orders, close all positions, block new orders. Activating it
// never needs a step-up (PLAN.md section 8); releasing it does (the API asks).
import { useState } from "react";
import { post } from "../api";
import { useAction } from "../hooks";
import { live, useLive } from "../stream";
import { ErrorText, Modal, toast } from "./ui";

export function KillSwitch({ big }: { big?: boolean }) {
  const kill = useLive((s) => s.kill);
  const [confirm, setConfirm] = useState<"on" | "off" | null>(null);
  const [reason, setReason] = useState("");
  const a = useAction();

  const activate = () =>
    a.run(async () => {
      await post("/kill-switch", { active: true, reason: reason.trim() || "kill switch from the app" });
      live.setKill({ active: true, reason: reason.trim() || "kill switch from the app" });
      toast("warn", "Kill switch ON: cancelling orders and closing positions");
      setConfirm(null);
    });

  const release = () =>
    a.run(async () => {
      await post("/kill-switch", { active: false, reason: reason.trim() || "released from the app" });
      live.setKill({ active: false, reason: null });
      toast("ok", "Kill switch released: new orders allowed again");
      setConfirm(null);
    });

  const active = kill?.active === true;
  return (
    <>
      {active ? (
        <button className={`kill released-btn${big ? " big" : ""}`} onClick={() => setConfirm("off")}>
          Kill switch is ON · release…
        </button>
      ) : (
        <button className={`kill${big ? " big" : ""}`} onClick={() => setConfirm("on")} aria-label="Kill switch">
          KILL SWITCH
        </button>
      )}
      {confirm === "on" && (
        <Modal title="Activate the kill switch?" danger onClose={() => setConfirm(null)}>
          <p>
            Cancels <b>all</b> open orders, closes <b>all</b> positions at market, and rejects new orders until released.
          </p>
          <label>
            Reason (optional)
            <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200} />
          </label>
          <div className="row">
            <button className="kill" onClick={() => void activate()} disabled={a.busy}>
              Yes, kill everything
            </button>
            <button onClick={() => setConfirm(null)}>Cancel</button>
          </div>
          <ErrorText error={a.error} />
        </Modal>
      )}
      {confirm === "off" && (
        <Modal title="Release the kill switch?" onClose={() => setConfirm(null)}>
          <p>
            Reason it was activated: <b>{kill?.reason ?? "—"}</b>
          </p>
          <p className="muted">New orders will be accepted again. You will be asked to confirm it's you.</p>
          <div className="row">
            <button className="primary" onClick={() => void release()} disabled={a.busy}>
              Release
            </button>
            <button onClick={() => setConfirm(null)}>Cancel</button>
          </div>
          <ErrorText error={a.error} />
        </Modal>
      )}
    </>
  );
}
