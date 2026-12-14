import { jsx as _jsx, Fragment as _Fragment } from "react/jsx-runtime";
import { Badge } from "./ui";
/** Who placed an order / opened a position: the bot and the guard get badges. */
export function Origin({ origin }) {
    const o = origin ?? "—";
    if (o === "bot")
        return _jsx(Badge, { kind: "critical", children: "\uD83E\uDD16 BOT" });
    if (o === "guard")
        return _jsx(Badge, { kind: "important", children: "\uD83D\uDEE1 GUARD" });
    return _jsx(_Fragment, { children: o });
}
