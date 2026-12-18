import { useState } from "react";
import { Badge, Card } from "../components/ui";

export interface SlashCommand {
  cmd: string;
  what: string;
  example?: string;
  code?: boolean; // asks for the authenticator code
  live?: boolean; // can touch real money
}

/** Every Mattermost slash command (api/routes/mattermost.py). Keep in step with HELP there. */
export const COMMANDS: { group: string; items: SlashCommand[] }[] = [
  {
    group: "Market",
    items: [
      {
        cmd: "/trend [btc|eth]",
        what: "Chart read: the trend on each timeframe and the levels that matter.",
        example: "/trend btc",
      },
      {
        cmd: "/ask <question>",
        what: "AI analyst (read-only, cannot trade): answers from live prices, your positions and the bot's results.",
        example: "/ask should I hold my BTC short?",
      },
      {
        cmd: "/ask paper",
        what: "AI review of the paper results per strategy: what works, what does not, what could go live_small.",
      },
      {
        cmd: "/jarvis <question>",
        what: "Ask Jarvis, the operator: it reads everything, may pause a book or stop trading, never places orders. The answer is posted in the alerts channel. /jarvis alone: what it is doing.",
        example: "/jarvis why did the BTC autopilot lose today?",
      },
    ],
  },
  {
    group: "Orders (real money on a live server)",
    items: [
      {
        cmd: "/entry [btc|eth]",
        what: "The current entry setup as a card with Place order / Skip. Place order uses the Risk page's Default order size (0 = off).",
        example: "/entry btc",
        code: true,
        live: true,
      },
      {
        cmd: "/entry confirm <id> <code>",
        what: "Place a setup when the code box does not open (id is on the card).",
        example: "/entry confirm 8405882ec5 123456",
        code: true,
        live: true,
      },
      {
        cmd: "/close [btc|eth]",
        what: "Close that whole position at market (lowers risk, so no code).",
        example: "/close btc",
        live: true,
      },
    ],
  },
  {
    group: "Auto-trading bot and strategies",
    items: [
      {
        cmd: "/bot",
        what: "Status: mode, caps, today's trades and the strategies that are on.",
      },
      {
        cmd: "/bot paper",
        what: "Bot to paper (simulated, no orders). At once.",
      },
      { cmd: "/bot off", what: "Bot off. At once." },
      {
        cmd: "/bot live",
        what: "Bot to live: real orders.",
        code: true,
        live: true,
      },
      {
        cmd: "/bot risk <$>",
        what: "Dollars risked per live trade, e.g. 5 = $5. Lowering is at once; raising asks for the code.",
        example: "/bot risk 5",
        code: true,
      },
      {
        cmd: "/bot trades <n>",
        what: "Live trades a day (paper has no limit). Raising asks for the code.",
        example: "/bot trades 3",
        code: true,
      },
      {
        cmd: "/bot confirm <code>",
        what: "Confirm a /bot live / risk / trades change when the code box does not open.",
        code: true,
      },
      {
        cmd: "/bot report",
        what: "Results table of every strategy, paper and live, last 24 hours, with the winner.",
      },
      {
        cmd: "/bot report week",
        what: "The same for the last 7 days.",
        example: "/bot report week",
      },
      { cmd: "/bot report month", what: "The same for this month so far." },
      {
        cmd: "/bot week",
        what: "Weekly performance report: equity, your trades, the bot.",
      },
    ],
  },
  {
    group: "Server",
    items: [
      {
        cmd: "/deploy",
        what: "Update the server to the latest version (shows what changes first).",
        code: true,
      },
      {
        cmd: "/deploy confirm <code>",
        what: "Confirm the update when the code box does not open.",
        code: true,
      },
    ],
  },
  {
    group: "Help",
    items: [
      {
        cmd: "/<any> help",
        what: "The short list in Mattermost, e.g. /trend help.",
        example: "/bot help",
      },
    ],
  },
];

/** Commands whose text (command or description) matches the search, groups kept. */
export function filterCommands(q: string): typeof COMMANDS {
  const s = q.trim().toLowerCase();
  if (!s) return COMMANDS;
  return COMMANDS.map((g) => ({
    group: g.group,
    items: g.items.filter((c) =>
      `${c.cmd} ${c.what} ${c.example ?? ""}`.toLowerCase().includes(s),
    ),
  })).filter((g) => g.items.length > 0);
}

/** Quick reference of the Mattermost slash commands. */
export function Commands() {
  const [q, setQ] = useState("");
  const groups = filterCommands(q);
  return (
    <>
      <Card title="Mattermost slash commands">
        <label className="inline">
          Search
          <input
            aria-label="Search commands"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="e.g. report, risk, close"
          />
        </label>
        <p className="muted small">
          <Badge kind="critical">LIVE</Badge> can place or close real orders ·{" "}
          <Badge kind="important">CODE</Badge> asks for your authenticator code
          · [btc|eth] is optional (BTC when left out). Every order still goes
          through the Risk checks.
        </p>
        {groups.map((g) => (
          <div key={g.group}>
            <h4>{g.group}</h4>
            <div className="scroll">
              <table data-testid="commands">
                <thead>
                  <tr>
                    <th>Command</th>
                    <th>What it does</th>
                    <th>Example</th>
                  </tr>
                </thead>
                <tbody>
                  {g.items.map((c) => (
                    <tr key={c.cmd}>
                      <td>
                        <code>{c.cmd}</code>{" "}
                        {c.live && <Badge kind="critical">LIVE</Badge>}{" "}
                        {c.code && <Badge kind="important">CODE</Badge>}
                      </td>
                      <td>{c.what}</td>
                      <td>
                        {c.example ? (
                          <code>{c.example}</code>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
        {!groups.length && <p className="muted">No command matches “{q}”.</p>}
      </Card>
      <Card title="Set up in Mattermost (once)">
        <p className="small">
          Each command is a slash command in Mattermost (Integrations → Slash
          Commands): trigger words <code>trend</code>, <code>entry</code>,{" "}
          <code>close</code>, <code>deploy</code>, <code>bot</code>,{" "}
          <code>ask</code>, request URL{" "}
          <code>https://&lt;your app&gt;/integrations/mattermost/command</code>,
          method POST. Each one's token goes into the server's{" "}
          <code>MATTERMOST_COMMAND_TOKEN</code> (comma-separated). With only{" "}
          <code>/trend</code> registered, <code>/trend entry</code>,{" "}
          <code>/trend bot …</code>, <code>/trend ask …</code> work too. New
          options (like <code>/bot report</code>) need nothing new in
          Mattermost.
        </p>
      </Card>
    </>
  );
}
