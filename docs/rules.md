# Guard rules

The guard reads rules from the first file that exists:

1. `$CLAUDE_HELPER_RULES`
2. `~/.claude-helper/guard_rules.json` (your copy; `install` creates it)
3. `guard_rules.default.json` in the repo

## Rule fields

| Field | Meaning |
|---|---|
| `id` | name shown in events and digests |
| `metric` | one of the metrics below |
| `gte` | fires when the metric is ≥ this |
| `event` | `PreToolUse` (can block the call) or `PostToolUse` (can add a note after it) |
| `action` | `warn`: inject `message` into the model's context. `block`: deny the tool call with `message` as the reason (PreToolUse only) |
| `mode` | `shadow`: log to `events.jsonl` only. `enforce`: act |
| `holdout` | optional, 0 to 1: the share of sessions an enforced rule leaves alone (chosen by session id, so a session is always in or out). Their firings are logged with mode `holdout`: a control group for `events` and `context`. No handover note is written for them |
| `roles` / `skip_roles` | optional lists of `coord` roles (`coordinator`, `worker`): fire only for, or never for, those sessions. Sessions that never ran `coord claim` / `join` have no role |
| `tools` | optional list of tool names the rule applies to (e.g. `["Bash"]`) |
| `repeat_step` | optional: fire again each time the metric grows by this much. Without it a warn fires once per session |
| `handoff` | optional `true`: write a handover note to `~/.claude-helper/handoffs/<session>.md` when it fires (enforced firings only) |
| `message` | text for the model; `{value}`, `{gte}`, `{handoff}` and `{task}` (the session's `coord` task) are filled in |

## Metrics

| Metric | Meaning |
|---|---|
| `context_k` | tokens in the context at the last API call, in thousands |
| `session_weighted_M` | weighted units used so far in this session, in millions |
| `same_bash_repeats` | how many times the Bash command about to run has run since the last Edit/Write. Read-only commands (`ls`, `cat`, `grep`, `git status/log/diff`, `mkdir -p` ...; after any leading `cd`) are never counted |
| `handoff_unfilled` | tool calls since this session's handover note was written while it still has its placeholder |
| `coord_compactions` | how many times a `coord` coordinator's context dropped below 60% of its peak (auto-compact ran) |
| `spawn_outside_coordinator` | 1 when a session starts another session (`start_session` / `spawn_task`) in a project whose `coord` coordinator is a different session |
| `agent_no_model` | 1 when an Agent call sets no `model` and its agent type has no `model:` in `~/.claude/agents/*.md` or `.claude/agents/*.md` |

## Files in ~/.claude-helper

| Path | Content |
|---|---|
| `guard_rules.json` | your rules |
| `events.jsonl` | every firing (time, session, rule, value, mode: enforce / shadow / holdout, tool) |
| `state/` | per-session scan state (safe to delete) |
| `handoffs/` | auto handover notes |
| `coord/` | `coord` registry, STATE.md and task files per project; your playbook and worker brief |
| `report.json`, `digests/` | reports |
| `prices.json` | optional price overrides, $ per million tokens: `{"model-id-substring": {"in": 4, "out": 20, "cache_read": 0.2}}` |
| `OFF` | if this file exists the guard does nothing |

Set `CLAUDE_HELPER_HOME` to use another folder.

`context` also reads the Claude desktop app's session list (read-only) for how sessions ended; set `CLAUDE_DESKTOP_SESSIONS` to point elsewhere. It is skipped when the folder does not exist.
