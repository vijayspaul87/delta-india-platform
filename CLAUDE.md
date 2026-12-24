# Notes for Claude sessions on this repo

Start with `docs/HANDOFF.md` (current status and next steps), then `PLAN.md` (the spec; its
§0 rules and §8 security checklist always apply) and `CHANGELOG.md`.

Hard rules (from PLAN.md):
- Testnet only until Phase 6 is signed off; production must never be the default.
- Never write code that enables or calls withdrawal endpoints.
- Never commit secrets; never ask the owner to paste keys or secrets into chat (they go in the
  owner's local `.env`).
- Only the Execution agent holds the trade key or calls order endpoints. Every order goes
  Risk -> Execution. The kill switch never needs step-up.
- Verify Delta API details in https://docs.delta.exchange before using them; don't guess.
- Tests with every change; keep CHANGELOG.md current and update PLAN.md when the design
  changes.

Jarvis is the brain of everything (owner, 2026-12-20): every new feature, setting, guard or
screen is wired to Jarvis in the same change: a read tool so it can see it, a safe (undoable)
action when it only takes risk away, and a propose card for anything looser or riskier. Never a
Jarvis tool that places orders or loosens on its own. Details: the `ship` checklist and
docs/JARVIS.md §3.

The goal (owner, 2026-12): profit over time, with small losses and big wins; no daily trade cap.
Paper settings may change by themselves every day from what the data teaches. Live settings change
only when the owner approves a card. The owner reviews once a week (the Weekly review page), so the
app must run without daily input, and alerts must keep working when Claude is off. Never claim an
edge that is not proven after fees.

Workflow:
- Work on `main` and push there (agreed with the owner). Don't open pull requests unless asked.
- Ask the owner before each push (CI and deploys take time; they may have more to bundle
  into the same build). Commit locally meanwhile.
- Commit as `git -c user.name="Claude" -c user.email="noreply@anthropic.com" commit`, with the
  attribution lines the session provides; no model identifiers in commits or code.
- Checks: `bash scripts/check.sh` (python), `bash scripts/check.sh web`, `bash scripts/check.sh all`
  (+ browser tests). Integration tests need `DELTA_TEST_PG_DSN` and `DELTA_TEST_REDIS_URL`; the
  script sets them in a Claude cloud session.
- The owner runs everything on a Mac with `bash scripts/local.sh ...`; give them exact
  commands, one per code block.

Parallel work with the app's Jarvis flow (nothing built twice):
- Before building something the owner brings from Jarvis (a Code-tab draft or a build-list
  idea), check open GitHub issues for it (`gh api "repos/vijayspaul87/delta-india-platform/issues?state=open"`,
  bodies say "Jarvis change #N"). If it was already sent to Claude there, tell the owner instead
  of building it again.
- When a commit builds a Jarvis draft or idea, add `Jarvis-Change: #N` / `Jarvis-Idea: #N`
  lines (ranges like `#1-#7` work) above the attribution lines. The server's watcher reads main
  and closes those drafts ("already built") and ideas by itself, closing a sent issue too.

Playbooks (`.claude/skills/`): one per recurring job. `ship` (the "done" checklist, commit,
push, what to tell the owner) before every delivery; `screenshot` to show a screen;
`autopilot` for any autopilot / trade-journal change. When a playbook turns out wrong or
missing a step, fix the playbook in the same commit rather than working around it.
