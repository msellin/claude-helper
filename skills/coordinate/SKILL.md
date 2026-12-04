---
name: coordinate
description: Make this session the coordinator of the current project with claude-helper's coord protocol (one coordinator per project that never starts a successor of itself; work tracked as tasks that survive handovers). Use when the user types /coordinate or asks this session to coordinate, take over coordination, or be the coordinator.
---

# Become the project's coordinator

1. Run `claude-helper coord claim` in the project folder.
   - If it is refused because another session is the coordinator, tell the user which session it is and stop. Use
     `--takeover` only if the user says that session is gone.
   - If it says this is the first claim, do every step it prints, in order.
2. Read the playbook it points to (`~/.claude-helper/coord/PLAYBOOK.md`) and follow it from now on. The essentials:
   - You stay this one session. Never start a successor of yourself; at large context update STATE.md and keep going
     (auto-compact shrinks the context, and you continue here).
   - Only you start worker sessions, each on one task, with the worker brief (`~/.claude-helper/coord/WORKER-BRIEF.md`)
     filled in. Tell each worker to start with `/coord-join T<n>` (or `claude-helper coord join T<n>`).
   - A handover continues the same task in a new session. Items move between tasks only with `coord move ... --why`.
   - Tick every 30-60 minutes (/loop) and whenever a worker reports: `claude-helper coord status`, handle what needs
     attention, archive finished work that is committed and pushed, update STATE.md.
3. Reply to the user with the tasks you created, the sessions you messaged, what you archived and what you need from them.
