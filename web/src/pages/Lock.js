import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { post } from "../api";
import { ErrorText } from "../components/ui";
import { useAction } from "../hooks";
import { passkeyStepUp, passkeysSupported } from "../webauthn";
export function Lock({ user, onUnlocked, onSignedOut, }) {
    const [code, setCode] = useState("");
    const a = useAction();
    const done = async (fn) => {
        const ok = await a.run(async () => {
            await fn();
            return true;
        });
        if (ok)
            onUnlocked();
    };
    return (_jsx("div", { className: "center", children: _jsxs("form", { className: "card login", onSubmit: (e) => {
                e.preventDefault();
                void done(() => post("/auth/step-up", { code: code.trim() }, { noStepUp: true }));
            }, children: [_jsx("h1", { children: "Locked" }), _jsxs("p", { className: "muted", children: ["Signed in as ", _jsx("b", { children: user }), ". The app locked after a period of inactivity."] }), passkeysSupported() && (_jsx("button", { type: "button", className: "primary", onClick: () => void done(passkeyStepUp), disabled: a.busy, children: "Unlock with passkey" })), _jsxs("label", { children: ["or authenticator code", _jsx("input", { name: "unlock-code", inputMode: "numeric", autoComplete: "one-time-code", maxLength: 8, value: code, onChange: (e) => setCode(e.target.value) })] }), _jsx("button", { type: "submit", disabled: a.busy || code.trim().length < 6, children: "Unlock with code" }), _jsx("button", { type: "button", className: "link", onClick: () => void a.run(async () => {
                        await post("/auth/logout").catch(() => undefined);
                        onSignedOut();
                    }), children: "Sign out" }), _jsx(ErrorText, { error: a.error })] }) }));
}
