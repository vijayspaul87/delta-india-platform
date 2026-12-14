import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { LogoMark, Wordmark } from "../components/Logo";
import { post } from "../api";
import { ErrorText } from "../components/ui";
import { useAction } from "../hooks";
import { passkeyLogin, passkeysSupported } from "../webauthn";
export function Login({ onDone }) {
    const [username, setUsername] = useState("");
    const [code, setCode] = useState("");
    const a = useAction();
    const withCode = () => a.run(async () => {
        await post("/auth/login/totp", {
            username: username.trim(),
            code: code.trim(),
        });
        onDone();
    });
    const withPasskey = () => a.run(async () => {
        await passkeyLogin(username.trim() || undefined);
        onDone();
    });
    return (_jsx("div", { className: "center", children: _jsxs("form", { className: "card login", onSubmit: (e) => {
                e.preventDefault();
                void withCode();
            }, children: [_jsxs("div", { className: "login-brand", children: [_jsx(LogoMark, { size: 64 }), _jsx("h1", { children: _jsx(Wordmark, {}) })] }), _jsx("p", { className: "muted", children: "Sign in to the control panel." }), _jsxs("label", { children: ["Username", _jsx("input", { name: "username", autoComplete: "username webauthn", autoCapitalize: "none", value: username, onChange: (e) => setUsername(e.target.value) })] }), _jsxs("label", { children: ["Authenticator code", _jsx("input", { name: "code", inputMode: "numeric", autoComplete: "one-time-code", maxLength: 8, value: code, onChange: (e) => setCode(e.target.value) })] }), _jsx("button", { type: "submit", className: "primary", disabled: a.busy || !username || code.trim().length < 6, children: "Sign in with code" }), passkeysSupported() && (_jsx("button", { type: "button", onClick: () => void withPasskey(), disabled: a.busy, children: "Sign in with passkey" })), _jsx(ErrorText, { error: a.error })] }) }));
}
