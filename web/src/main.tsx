import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { registerWorker } from "./push";
import "./styles.css";
import "./looks.css";
import { applyTextSize } from "./textSize";
import { applyTheme } from "./theme";

applyTheme();
applyTextSize();

createRoot(document.getElementById("root") as HTMLElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// The worker only handles Web Push (no caching). Registering it on every load keeps an
// installed app's worker current; failures (e.g. plain http on a LAN IP) are harmless.
registerWorker().catch(() => undefined);
