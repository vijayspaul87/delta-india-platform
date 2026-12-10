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

Workflow:
- Work on `main` and push there (agreed with the owner). Don't open pull requests unless asked.
- Commit as `git -c user.name="Claude" -c user.email="noreply@anthropic.com" commit`, with the
  attribution lines the session provides; no model identifiers in commits or code.
- Checks: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`
  (integration tests need `DELTA_TEST_PG_DSN` and `DELTA_TEST_REDIS_URL`).
- The owner runs everything on a Mac with `bash scripts/local.sh ...`; give them exact
  commands, one per code block.
