# Jarvis playbooks

Methods Jarvis loads on demand with the `playbook` tool, the way a Claude skill is loaded only
when needed (the system prompt stays small and cached). Adapted for one account trading BTCUSD
and XAUTUSD perpetuals on Delta Exchange India from tradermonty/claude-trading-skills
(MIT licence, (c) 2026 TraderMonty): agents/scenario-analyst.md, agents/strategy-reviewer.md,
skills/signal-postmortem, workflows/market-regime-daily and trade-memory-loop.

Each file: a short method, the tools to use, and the answer shape. Process, not advice: no
playbook places orders or tells the owner what to buy.
