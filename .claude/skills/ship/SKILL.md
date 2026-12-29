---
name: ship
description: Finish and deliver any change on this repo - checks, docs, commit, push to main, tell the owner how to deploy. Use whenever a code change is ready, before saying "done".
---

# Ship a change

## 1. Done means (check every line before telling the owner anything)
- [ ] It does what the owner asked, in their words (re-read their last message).
- [ ] PLAN.md §0 rules and §8 security checklist hold: testnet default, no withdrawal code,
      no secrets in git or chat (`scripts/guard.py` refuses such a commit or push: fix the change,
      never go around it), only Execution holds the trade key, every order Risk -> Execution,
      kill switch never needs step-up. Delta API details verified in docs.delta.exchange.
- [ ] Tests added or changed for the new behaviour (unit; integration for DB/Redis; api test for
      endpoints; vitest for web helpers; an e2e assertion + e2e seed for anything on screen).
- [ ] `bash scripts/check.sh web` passes; anything on screen: `bash scripts/check.sh all`.
      Run whole e2e projects, not `-g` filters: some tests depend on earlier ones (the journal
      test needs the webhook test's trade), so a filtered run fails for no real reason.
      Type-check the web app with `npx tsc --noEmit` only: `npx tsc -b` writes .js files next to
      every source (and vite/playwright .js configs), which then break eslint. If it happened,
      delete the untracked .js twins of .ts/.tsx files and web/tsconfig.tsbuildinfo.
- [ ] Wired to Jarvis (the owner's rule: Jarvis is the brain of everything). Any new feature,
      setting, guard or screen gets, in engine/jarvis/tools.py: a **read** tool (or an existing
      one extended) so Jarvis can see it; a **safe** action if it can only take risk away
      (logged with `record()`, undo in engine/jarvis/changes.py, step-up flagged in
      `adds_risk` when the undo loosens); anything looser or riskier only as a **propose**
      card (kind in a migration's jarvis_proposals check + `_approve_*` in api/routes/jarvis.py
      calling the screen's own route). Never a tool that places orders or loosens on its own.
      Tests: the tier table in engine/tests/unit/test_jarvis.py, an integration test, a bench
      case in engine/jarvis/bench.py; docs/JARVIS.md table updated. Skip only when there is
      truly nothing to see or do (a pure refactor, a style fix) and say so in the commit.
      New words for screen commands or quick answers: add their Hindi and Kannada words to
      engine/jarvis/indic_words.json and copy it to web/src/indicWords.json (docs/JARVIS.md §8a).
- [ ] New table/column: a new numbered migration in engine/db/migrations (never edit an old one).
- [ ] New agent: added to the agent lists (engine/agents/metrics, engine/scripts/deployer.py,
      api/routes/server.py, api/routes/stream.py, scripts/server.sh status/down) and
      infra/docker-compose.yml.
- [ ] CHANGELOG.md entry under [Unreleased], written for the owner (what they will see).
- [ ] PLAN.md updated when the design changed; docs/HANDOFF.md when next steps changed.
- [ ] Something visible changed: a screenshot sent (see the `screenshot` skill).

## 2. Commit and push
Ask the owner before pushing (each push runs CI and may trigger a deploy; they may want to
bundle more into the same build). Commit locally and push once they say go.
```
git add -A
git -c user.name="Claude" -c user.email="noreply@anthropic.com" commit -F <message file>
```
End the message with the attribution lines the session gives. No model names anywhere.
If the change builds a Jarvis Code-tab draft or build-list idea, add `Jarvis-Change: #N` /
`Jarvis-Idea: #N` lines above them (see CLAUDE.md): the server then closes those by itself.
Push (the owner agreed: main, plus the session branch if one is named):
```
git push -q origin HEAD:<session branch>
git fetch -q origin main && git merge-base --is-ancestor origin/main HEAD && git push -q origin HEAD:main
```
If main moved: `git merge --no-edit origin/main`, re-run checks, push again. No pull requests.

Then check CI on GitHub for the pushed commit (the deployer and the Jarvis deploy flow only
deploy green commits). A few minutes after the push:
```
gh api repos/vijayspaul87/delta-india-platform/commits/$(git rev-parse HEAD)/check-runs --jq '.check_runs[]|.name+" "+.status+" "+(.conclusion//"")'
```
On a failure, read the job log (`gh api repos/vijayspaul87/delta-india-platform/actions/jobs/<id>/logs`,
the id from that list) and fix it in the same session.

## 3. Tell the owner
- What changed in plain words, what they will see, where (tab / screen).
- Deploy: the app's Deploy button, Mattermost `/deploy`, or `ta update` on the server.
  Say if a migration or a new container comes with it (both apply on deploy).
- Any command they must run: exact, one per code block (`ta ...` on the server,
  `bash scripts/local.sh ...` on the Mac).
- Any open reminder from docs/HANDOFF.md "Remind the owner".

## When this playbook was wrong
Fix this file (and commit it) instead of working around it in chat.
