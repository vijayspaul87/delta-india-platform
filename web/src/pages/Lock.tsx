import { useState } from "react";
import { post } from "../api";
import { ErrorText } from "../components/ui";
import { useAction } from "../hooks";
import { passkeyStepUp, passkeysSupported } from "../webauthn";

export function Lock({
  user,
  onUnlocked,
  onSignedOut,
}: {
  user: string;
  onUnlocked: () => void;
  onSignedOut: () => void;
}) {
  const [code, setCode] = useState("");
  const a = useAction();
  const done = async (fn: () => Promise<unknown>) => {
    const ok = await a.run(async () => {
      await fn();
      return true;
    });
    if (ok) onUnlocked();
  };
  return (
    <div className="center">
      <form
        className="card login"
        onSubmit={(e) => {
          e.preventDefault();
          void done(() => post("/auth/step-up", { code: code.trim() }, { noStepUp: true }));
        }}
      >
        <h1>Locked</h1>
        <p className="muted">
          Signed in as <b>{user}</b>. The app locked after a period of inactivity.
        </p>
        {passkeysSupported() && (
          <button type="button" className="primary" onClick={() => void done(passkeyStepUp)} disabled={a.busy}>
            Unlock with passkey
          </button>
        )}
        <label>
          or authenticator code
          <input
            name="unlock-code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={8}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </label>
        <button type="submit" disabled={a.busy || code.trim().length < 6}>
          Unlock with code
        </button>
        <button
          type="button"
          className="link"
          onClick={() =>
            void a.run(async () => {
              await post("/auth/logout").catch(() => undefined);
              onSignedOut();
            })
          }
        >
          Sign out
        </button>
        <ErrorText error={a.error} />
      </form>
    </div>
  );
}
