// Global step-up prompt. api.ts calls the registered handler on 403 step_up_required; the
// user confirms with a TOTP code or a passkey and the original request is retried with the
// same Idempotency-Key.
import { useEffect, useRef, useState } from "react";
import { post, setStepUpHandler } from "../api";
import { passkeyStepUp, passkeysSupported } from "../webauthn";
import { ErrorText, Modal } from "./ui";

interface Pending {
  reason: string;
  resolve: (ok: boolean) => void;
}

export function StepUpDialog() {
  const [pending, setPending] = useState<Pending | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const queue = useRef<Pending[]>([]);

  useEffect(() => {
    setStepUpHandler(
      (reason) =>
        new Promise<boolean>((resolve) => {
          const p = { reason, resolve };
          setPending((cur) => {
            if (cur) {
              queue.current.push(p);
              return cur;
            }
            return p;
          });
        }),
    );
    return () => setStepUpHandler(null);
  }, []);

  const finish = (ok: boolean) => {
    pending?.resolve(ok);
    // anything that queued up behind this prompt shares its outcome
    queue.current.splice(0).forEach((p) => p.resolve(ok));
    setPending(null);
    setCode("");
    setError(null);
  };

  const viaCode = async () => {
    setBusy(true);
    setError(null);
    try {
      await post("/auth/step-up", { code: code.trim() }, { noStepUp: true });
      finish(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const viaPasskey = async () => {
    setBusy(true);
    setError(null);
    try {
      await passkeyStepUp();
      finish(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  if (!pending) return null;
  return (
    <Modal title="Confirm it's you" onClose={() => finish(false)}>
      <p className="muted">{pending.reason.replace(/^step_up_required: /, "")}</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void viaCode();
        }}
      >
        <label>
          Authenticator code
          <input
            name="stepup-code"
            autoFocus
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9 ]{6,8}"
            maxLength={8}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </label>
        <div className="row">
          <button type="submit" className="primary" disabled={busy || code.trim().length < 6}>
            Confirm with code
          </button>
          {passkeysSupported() && (
            <button type="button" onClick={() => void viaPasskey()} disabled={busy}>
              Use passkey
            </button>
          )}
          <button type="button" onClick={() => finish(false)} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
      <ErrorText error={error} />
    </Modal>
  );
}
