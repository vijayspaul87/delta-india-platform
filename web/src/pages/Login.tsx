import { useState } from "react";
import { LogoMark, Wordmark } from "../components/Logo";
import { post } from "../api";
import { ErrorText } from "../components/ui";
import { useAction } from "../hooks";
import { passkeyLogin, passkeysSupported } from "../webauthn";

export function Login({ onDone }: { onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [code, setCode] = useState("");
  const a = useAction();

  const withCode = () =>
    a.run(async () => {
      await post("/auth/login/totp", {
        username: username.trim(),
        code: code.trim(),
      });
      onDone();
    });
  const withPasskey = () =>
    a.run(async () => {
      await passkeyLogin(username.trim() || undefined);
      onDone();
    });

  return (
    <div className="center">
      <form
        className="card login"
        onSubmit={(e) => {
          e.preventDefault();
          void withCode();
        }}
      >
        <div className="login-brand">
          <LogoMark size={64} />
          <h1>
            <Wordmark />
          </h1>
        </div>
        <p className="muted">Sign in to the control panel.</p>
        <label>
          Username
          <input
            name="username"
            autoComplete="username webauthn"
            autoCapitalize="none"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label>
          Authenticator code
          <input
            name="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={8}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </label>
        <button
          type="submit"
          className="primary"
          disabled={a.busy || !username || code.trim().length < 6}
        >
          Sign in with code
        </button>
        {passkeysSupported() && (
          <button
            type="button"
            onClick={() => void withPasskey()}
            disabled={a.busy}
          >
            Sign in with passkey
          </button>
        )}
        <ErrorText error={a.error} />
      </form>
    </div>
  );
}
