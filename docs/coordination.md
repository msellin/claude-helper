# Coordinating many sessions

When one Claude Code session starts others (desktop-app side sessions, or several terminals you run yourself), three
things tend to go wrong:

- **The coordinator renews itself by starting a successor.** Each generation becomes a child of the last, the tree gets
  deeper with every renewal, and workers keep reporting to a session that is gone.
- **Several sessions act as coordinator at once**, so no session knows who is in charge.
- **Tasks get split at a context limit and their open items drift into other tasks**, with no record that the first task
  never finished.

`claude-helper coord` is a small, opt-in protocol against these. Nothing happens until a session runs `coord claim`, and
sessions that never use it behave exactly as before.

## Quick start
`./claude-helper install` adds one skill, `/coordinate`. Then, in any session:

| Type | What happens |
|---|---|
| `/coordinate` | this session becomes the project's coordinator. The first time, it takes over the work in flight as tasks, tells running workers to join, and archives finished sessions |
| `/coordinate` in a session when the project already has a coordinator | the session asks the coordinator to take it on (what it works on, branch, what is left) and joins the task it is given |
| `/coordinate T3` | this session works on task T3 (the coordinator puts this line in the workers it starts) |
| `/coordinate status` | who coordinates, the tasks and their open items, what needs attention |

Without the skill, the same works by telling a session "run `claude-helper coord claim` and do what it says".

## The protocol
1. **One coordinator per project, for its whole life.** It runs `claude-helper coord claim` once. It never starts a
   successor of itself: at large context it updates `STATE.md` and lets auto-compact run, keeping its session id, its
   links to workers and their reports. A second session that tries to claim is refused while the coordinator was active
   in the last 2 hours (`--takeover` replaces a coordinator that is gone).
2. **Work is tracked as tasks, not sessions.** `coord task new "title" --done "condition" --item ...` creates
   `tasks/T<n>.md` with the goal, the done condition, open items, history and a "Learned" section for siblings.
3. **Workers join a task.** A worker's first step is `coord join T3`. It ticks items, adds new ones and leaves notes for
   siblings with `coord tick / item / learn`.
4. **A handover continues the same task.** `coord handover T3 --note <file>` ends the worker's turn on the task; the
   coordinator starts the next session with the same brief and the note. After 3 sessions on one task, the coordinator
   asks the owner before starting another.
5. **Items move only with a record.** `coord move T3 T5 <item> --why "..."` writes the move on both tasks.
   `coord done T3` is refused while items are open.
6. **The coordinator ticks.** `coord status` lists tasks and everything that needs attention: tasks with open items and
   no session, idle sessions, items that vanished without a tick or move, two tasks editing the same files, unfilled
   handover notes, and (desktop app only) finished sessions that were not archived, orphans whose starter is archived,
   and sessions in the project that are not on any task.

The playbook and a worker brief template are copied to `~/.claude-helper/coord/` on the first claim. They are generic
starting points: edit them for your project; they are never overwritten.

## How the guard takes part
`coord claim` and `coord join` print a line such as `coord-claim: myrepo-1a2b3c`. When that output passes through the
guard (PostToolUse on Bash), the guard records which session ran it. That is how roles are known without reading any
app internals. Without the guard, pass `--session <id>`.

Guard rules can then target roles (`roles`, `skip_roles` in [rules.md](rules.md)). The bundled defaults, all in shadow
mode until you enable them:

| Rule | What it does |
|---|---|
| `ctx-warn` | has `skip_roles: ["coordinator"]`: the coordinator is never told to hand over |
| `coord-checkpoint` | coordinator at large context: update STATE.md, don't start a successor |
| `coord-compacted` | coordinator's context dropped sharply (auto-compact ran): re-read STATE.md, the playbook and `coord status` |
| `spawn-outside-coordinator` | a session that is not the coordinator started a session: tell the coordinator |
| `handoff-unfilled` | the handover note still has its placeholder N calls after the warning |

## Files
Coordination works per git repository; outside a git repository a project is the folder the command runs in.
`~/.claude-helper/coord/<project>/` holds `registry.json` (coordinator, previous coordinators, workers), `STATE.md`
and `tasks/`. The project is the git repository: all its worktrees count as one. `coord audit` (also in the weekly
digest) summarises every coordinated project, plus the median start-up context per project: what every new session,
and every handover, pays before doing any work.

## Desktop app extras
On macOS with the Claude desktop app, `coord status` also reads the app's session list (read-only, best effort) to find
finished-but-unarchived sessions and orphans. Set `CLAUDE_DESKTOP_SESSIONS` to point elsewhere; without it the rest
works the same. Archiving itself stays with the coordinator session (`archive_session`); claude-helper only reports.
