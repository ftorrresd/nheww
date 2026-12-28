# nheww

## Subagents

- **Model**: every subagent runs on Opus 5.6 (`claude-opus-5-6`) at medium effort, workflow agents included. Pass `model: "opus"` and `effort: "medium"` each time you start one. A fork takes the session's own model and effort, so fork only when the session is already on Opus 5.6 medium.
- **Worktrees**: when a subagent is done, clear its worktree as soon as it is no longer needed: its work is merged or deliberately discarded, and no follow-up will run there. Use `git worktree remove <path>`, which refuses while the worktree holds uncommitted changes; save those, or ask the user, before forcing it. The task is finished when `git worktree list` shows only worktrees still in use.

## Agent skills

### Issue tracker

GitHub Issues on `ftorrresd/nheww`, through the `gh` CLI. The repo is public: no household data in issues. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the root, plus `docs/DESIGN.md`. See `docs/agents/domain.md`.
