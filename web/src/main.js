import { jsx as _jsx } from "react/jsx-runtime";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { registerWorker } from "./push";
import "./styles.css";
import { applyTheme } from "./theme";
applyTheme();
createRoot(document.getElementById("root")).render(_jsx(StrictMode, { children: _jsx(App, {}) }));
// The worker only handles Web Push (no caching). Registering it on every load keeps an
// installed app's worker current; failures (e.g. plain http on a LAN IP) are harmless.
registerWorker().catch(() => undefined);
