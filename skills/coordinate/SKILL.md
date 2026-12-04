---
name: coordinate
description: Coordinate many Claude Code sessions with claude-helper. "/coordinate" makes this session the project's coordinator, "/coordinate T3" makes it a worker on task T3, "/coordinate status" shows what needs attention. Use when the user types /coordinate, or asks this session to coordinate, be the coordinator, join or work on a coord task, or show coordination status.
---

# /coordinate

Look at what follows the command and do one of these.

## `/coordinate` (nothing after it): become the project's coordinator
1. Run `claude-helper coord claim` in the project folder.
   - Refused because another session coordinates: this session joins that coordinator instead. Run
     `claude-helper coord status`; if one task clearly matches what this session is doing, tell the user and continue as
     in `/coordinate T<n>` below. Otherwise send the coordinator (the session named in the refusal) a message of at most
     8 lines: what this session works on, its branch and main files, what is done and what is left, and ask for a task id.
     When it answers with one, continue as in `/coordinate T<n>`. Without a way to message it, give the user those lines
     to paste into the coordinator. Use `--takeover` only if the user says the coordinator is gone.
   - First claim in this project: do every step it prints, in order.
2. Read `~/.claude-helper/coord/PLAYBOOK.md` and follow it from now on. The essentials:
   - You stay this one session. Never start a successor of yourself; at large context update STATE.md and keep going
     (auto-compact shrinks the context and you continue here).
   - Only you start worker sessions, one task each, with `~/.claude-helper/coord/WORKER-BRIEF.md` filled in. Their
     first line is `/coordinate T<n>`.
   - A handover continues the same task in a new session. Items move between tasks only with `coord move ... --why`.
   - Tick every 30-60 minutes (/loop) and whenever a worker reports: `claude-helper coord status`, handle what needs
     attention, archive finished work that is committed and pushed, update STATE.md.
3. Reply with the tasks you created, the sessions you messaged, what you archived and what you need from the user.

## `/coordinate T3`: work on task T3
1. Run `claude-helper coord join T3` and read the task file it prints: goal, done condition, open items, and the
   "Learned" notes from sibling sessions.
2. Work toward the done condition. Use `claude-helper coord tick T3 N` when item N is done, `coord item T3 "..."` for
   new work you find, `coord learn T3 "..."` for anything a sibling session should know.
3. Do not start new sessions; use subagents for side work.
4. When the done condition is reachable, finish it, even past a context warning. Hand over only when substantial work
   remains: fill in the handover note, run `claude-helper coord handover T3 --note <note>`, report, and stop. Never
   give your open items to another task yourself.
5. Report to the coordinator (`coord status` shows which session it is), at most 15 lines:
   `STATUS DONE | BLOCKED | HANDOVER`, task, commits, unpushed: none or what, open items left, follow-ups.

## `/coordinate status` (or any other word)
Run `claude-helper coord status` (or `claude-helper coord <words>`) and summarise it for the user in a few lines: who
coordinates, the tasks and their open items, and what needs attention.
