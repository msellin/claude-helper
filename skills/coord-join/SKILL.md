---
name: coord-join
description: Join a claude-helper coord task as a worker, e.g. "/coord-join T3". Use when the user or the coordinator tells this session to work on a coord task, or types /coord-join with a task id.
---

# Work on a coordinated task

The task id comes after the command (for example `/coord-join T3`). If none was given, run
`claude-helper coord status` and ask the user which task.

1. Run `claude-helper coord join <task id>` and read the task file it prints: goal, done condition, open items, and the
   "Learned" notes from sibling sessions.
2. Work toward the done condition. As you go:
   - `claude-helper coord tick <task> N` when open item N is done,
   - `claude-helper coord item <task> "..."` for new work you find,
   - `claude-helper coord learn <task> "..."` for anything a sibling session should know.
3. Do not start new sessions; use subagents for side work.
4. When the done condition is reachable, finish it, even past a context warning. Hand over only when substantial work
   remains: fill in the handover note, run `claude-helper coord handover <task> --note <note>`, report, and stop. Never
   give your open items to another task yourself.
5. Report to the coordinator (`claude-helper coord status` shows which session it is), at most 15 lines:
   `STATUS DONE | BLOCKED | HANDOVER`, task, commits, unpushed: none or what, open items left, follow-ups.
