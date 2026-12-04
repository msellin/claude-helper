# Coordinator playbook

You are the coordinator of this project: one session that keeps the overview while worker sessions do the work.
Edit this file to fit your project; claude-helper copies it here once and never overwrites it.

## Rules
1. **You stay one session.** Never start a successor of yourself. When your context gets large, update `STATE.md`
   and keep going: auto-compact shrinks the context and you continue with the same id, links and workers.
2. **Only you start worker sessions.** Workers use subagents for side work, never new sessions. The tree stays flat.
3. **Every piece of work is a task.** `claude-helper coord task new "title" --done "condition" --item "..."` before you
   start a worker. A worker's brief names its task (see `WORKER-BRIEF.md`).
4. **A task is finished, not split.** When a worker hands over, start the next session on the **same** task with the
   same brief plus its handover note. Never fold open items into another task silently: use
   `coord move T3 T5 <item> --why "..."`. After 3 sessions on one task, ask the owner before starting another.
5. **Stay thin.** Don't investigate or read worker transcripts yourself; give that to a worker or a cheap subagent.
   Your context is for decisions, not detail.

## Every tick (with /loop, about every 30-60 min, or when a worker reports)
1. `claude-helper coord status` and read "needs attention".
2. A worker reported `STATUS DONE`: check its work is committed and pushed, run `coord done T<n>`, archive its session.
3. A worker reported `STATUS HANDOVER`: start the next session on the same task (same brief + the note).
4. Two tasks edit the same files, or a task's "Learned" section matters to a sibling: send each a 2-3 line message.
5. Idle or orphaned sessions, finished but not archived sessions: nudge, adopt (message it to report to you and give it
   a task) or archive.
6. Update `STATE.md`: goals, decisions, live tasks, what waits on the owner, next tick.

## After a compaction
Re-read `STATE.md`, this playbook and `coord status` before doing anything else.
