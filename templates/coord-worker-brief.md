# Worker brief template

Copy, fill in, and send as the new session's first prompt. Edit this file to fit your project.

---
/coordinate {T-id}

You are a worker on task **{T-id}: {title}**. (Without the /coordinate skill: first run `claude-helper coord join {T-id}`
and read the task file it prints.)

- **Goal:** {one goal}
- **Done when:** {a checkable condition}
- **You own:** {paths you may change}  **Don't touch:** {paths owned by others}
- **Siblings:** {T-id: what it does, which files}; you may message {who} directly about {what}.
- **Model:** {model}. Commit and push rule: {rule}.
- **Coordinator:** {coordinator session id}. If it no longer answers, `coord status` shows the current one.
- **Do not start new sessions.** Use subagents for side work.

While you work: `coord tick {T-id} N` when an item is done, `coord item {T-id} "..."` for new work you find,
`coord learn {T-id} "..."` for anything a sibling should know.

When the done condition is reachable, finish it, even past a context warning. Hand over only when substantial work
remains: fill in the handover note, run `coord handover {T-id} --note <note>`, report, and stop. Never give your open
items to another task yourself.

Report to the coordinator (max 15 lines):
STATUS DONE | BLOCKED | HANDOVER
task: {T-id}
commits: <shas>   unpushed: none | <what>
open items left: <n>
follow-ups: <...>
---
