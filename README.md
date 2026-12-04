# claude-helper

**See where your Claude Code tokens go, and put guardrails on the waste.**

claude-helper reads your local Claude Code transcripts and shows where tokens and money went: estimated API cost per day, project and session, context size, cache hits, Opus vs Sonnet/Haiku, subagents, retry loops and cost per commit. It also adds a small hook that can warn or block wasteful patterns as they happen, such as runaway context, the same failing command run over and over, or subagents that inherit Opus by accident.

- **Local only.** It reads `~/.claude/projects/**/*.jsonl` and writes to `~/.claude-helper/`. Nothing is uploaded.
- **No dependencies.** Python 3.8+ standard library. macOS and Linux.
- **Safe to try.** Every rule starts in *shadow* mode (log only). The hook fails open (an error never breaks a session), and there is a kill switch.

## Install (2 minutes)

```bash
git clone https://github.com/msellin/claude-helper.git
```

```bash
cd claude-helper && ./claude-helper install
```

`install` adds the guard to `~/.claude/settings.json` as a `PreToolUse` + `PostToolUse` hook (with a backup next to it) and copies the starter rules to `~/.claude-helper/guard_rules.json`. New Claude Code sessions pick it up. Optional:

```bash
./claude-helper install --schedule-digest
```

It also adds the `/coordinate` skill to `~/.claude/skills` for coordinating many sessions (see [docs/coordination.md](docs/coordination.md); `--no-skills` to skip).

This schedules a weekly Markdown digest, Mondays 08:00 (macOS launchd; on Linux it prints a cron line for you to add). To remove everything: `./claude-helper uninstall` (your data in `~/.claude-helper` is kept).

Optional: put it on your PATH with `ln -s "$PWD/claude-helper" /usr/local/bin/claude-helper`.

## Use

| Command | What you get |
|---|---|
| `./claude-helper report` | Daily table for the last 8 days: calls, estimated API cost, cost per commit, Opus share of cost, weighted tokens, cache hit, average context, % of calls above 250k context, commits. Plus your costliest sessions. Full JSON in `~/.claude-helper/report.json`. A few GB of transcripts takes a minute or two. |
| `./claude-helper backtest --since 2026-01-01` | How often each rule *would* have fired on your history, and what share of cost came after the first firing. Use it to pick thresholds before you enforce anything. |
| `./claude-helper events` | What the guard did in the last 7 days and whether it worked: how many calls sessions kept running after a context warning, how often a blocked command was sent again, how many handover notes were opened. |
| `./claude-helper context` | Is the context limit in the right place? Per model: $ per call by 50k context bucket (without each session's start-up calls), what a fresh session costs, after how many calls a handover at 250/300/350k pays back, quality signals by context size (tool errors, re-edits of the session's own text, user corrections), desktop-app sessions by peak context and how they ended, and calls sessions kept making after crossing each size. |
| `./claude-helper coord ...` | Opt-in protocol for many sessions: one coordinator per project that never starts a successor of itself, and tasks (goal, done condition, open items, history) that survive handovers. `coord status` shows what needs the coordinator. See [docs/coordination.md](docs/coordination.md). |
| `./claude-helper digest` | Last 7 days vs the 7 before: cost, flags, cost per project, rule outcomes, rules that never fire. |
| `./claude-helper compare my-changes.json` | Before/after metrics around the dates you changed something (a CLAUDE.md rule, a new hook). See `changes.example.json`. |
| `./claude-helper worktrees` | Finds finished git worktrees that agents left behind. Read-only unless you add `--apply`. |
| `./claude-helper off` / `on` | Kill switch for the guard (same as `CLAUDE_HELPER_OFF=1`). |

**Est. $** is what the usage would cost at Anthropic's list API prices (`prices.py`), so it reflects which model did the work. If you are on a Pro/Max plan you don't pay this; read it as a yardstick for comparing models, projects and weeks. Override or add prices in `~/.claude-helper/prices.json` (`{"claude-opus-5-5": {"in": 4, "out": 20, "cache_read": 0.2}}`, $ per million tokens).
**Weighted** is input-token equivalents (cache read ×0.1, cache write ×1.25 or ×2, output ×5), the same for every model; the guard's `session-cost` rule uses it.

## The guard

Rules live in `~/.claude-helper/guard_rules.json`; edit that file, not the one in the repo. Each rule has a metric, a threshold, an action and a mode:

| Rule | Fires when | Action |
|---|---|---|
| `ctx-warn` | context ≥ 250k tokens (again every +50k) | Writes a handover note to `~/.claude-helper/handoffs/` and tells the model to finish the step, complete the note and give you one line to paste into a fresh session |
| `ctx-block` | context ≥ 400k | Blocks new Agent / WebSearch / WebFetch calls. SendMessage stays allowed so a worker can still report its handover |
| `session-cost` | session ≥ 10M weighted units | Warns: finish the step, then hand off |
| `retry-loop` | the same Bash command runs a 3rd time with no file edit in between | Blocks it: read the error, change approach. Read-only commands (`ls`, `git status`, `mkdir -p` ...) never count, and an edit resets the count, so re-running tests after a fix is fine |
| `agent-model` | an Agent call sets no `model` and its agent type doesn't pin one | Blocks it: pick haiku / sonnet / opus explicitly |
| `handoff-unfilled` | the handover note still has its placeholder 5 calls after the warning | Warns: fill it in before stopping |
| `coord-checkpoint`, `coord-compacted`, `spawn-outside-coordinator` | only for projects using `coord` | Coordinator: checkpoint instead of handing over, re-orient after a compaction; others: tell the coordinator about sessions they start ([docs/coordination.md](docs/coordination.md)) |

**Measuring a rule's effect:** add `"holdout": 0.2` to an enforced rule and a fixed random 20% of sessions never see it (logged as mode `holdout`). `events` and `context` then compare warned sessions with that control group, which is the only unbiased way to see what a warning changes.

**Recommended rollout:** leave everything in `shadow` for a week, run `./claude-helper backtest` and `events`, then set `"mode": "enforce"` on the rules whose firings were real waste. After that, `events` shows whether each enforced rule changes what the model does. Full rule format: [docs/rules.md](docs/rules.md).

## How it works

```
~/.claude/projects/*.jsonl ──► tokwaste.py (+ prices.py) ──► report.json ──► report / digest / compare
                         └──► backtest.py (replays rules over history)
Claude Code hook event ──► guard.py ──► warn / block / log ──► ~/.claude-helper/events.jsonl ──► outcomes.py
```

| File | Role |
|---|---|
| `claude-helper` | CLI entry point |
| `install.py` | adds/removes the hook and optional scheduled jobs |
| `guard.py` | the hook: reads the session transcript incrementally, evaluates rules |
| `guard_rules.default.json` | starter rules (all shadow) |
| `tokwaste.py` | transcript analyser |
| `prices.py` | list prices per model, for the estimated cost |
| `outcomes.py` | did enforced rules change behaviour (used by `events` and `digest`) |
| `ctxreport.py` | cost and quality by context size (used by `context`) |
| `coord.py`, `templates/` | coordinator registry and task files; playbook and worker brief templates |
| `backtest.py`, `compare.py`, `digest.py` | rule replay, before/after, weekly digest |
| `worktrees.py`, `worktrees-weekly.sh` | git worktree audit and cleanup |

## Worktree cleanup (optional)

Agents that work in git worktrees leave folders behind. `./claude-helper worktrees` scans repos one level under `~/www`, `~/code`, `~/src`, `~/dev`, `~/projects`, `~/repos`, `~/git` (or the `roots` in `~/.claude-helper/worktrees.json`) and labels each worktree:

- **removable**: clean, merged or pushed, idle 24h
- **archive**: has local-only work, idle 14 days
- **review**: needs a human (locked, a process is running in it, too recent)

`--apply` removes only the *removable* ones, with plain `git worktree remove`: no `--force`, and branches are kept. `--apply --archive` first backs up the archive tier to `~/.claude-helper/worktree-backups/`. Any worktree whose path appears in a launchd plist, the crontab or `protect` in the config is never touched. To run it every day at 10:00: `./claude-helper install --schedule-worktrees`. Daily, not weekly: busy repos can add dozens of worktrees a day, and a weekly run lets tens of GB pile up in between. (The script keeps its old name, `worktrees-weekly.sh`, because installed launchd jobs point at it.)

## Develop

```bash
python3 -m unittest discover tests
```

The tests are offline and use temp folders only. See [CLAUDE.md](CLAUDE.md) for conventions. Your own notes and experiments go in `private/`, which git ignores.

## License

MIT
