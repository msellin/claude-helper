#!/usr/bin/env python3
"""claude-helper coord: one coordinator per project, and tasks that survive handovers.

Opt-in: nothing happens until a session runs `claim`. Works with plain Claude Code (CLI) and the desktop app.

  coord claim [--takeover] [--session ID]  this session becomes the project's coordinator
  coord join T3 [--session ID]             this session works on task T3 (a worker's first step)
  coord task new "title" --done "condition" [--item TEXT ...]
  coord item T3 "text"                     add an open item
  coord tick T3 N|TEXT                     mark open item N (or the one containing TEXT) done
  coord learn T3 "text"                    a note sibling sessions should know
  coord handover T3 [--note PATH]          hand T3 to a fresh session: the coordinator starts it with the SAME brief
  coord move T3 T5 N|TEXT --why "reason"   move an open item to another task, recorded on both
  coord done T3                            close a task (refused while items are open)
  coord status                             tasks, sessions and what needs the coordinator's attention
  coord audit [--days 7] [--md]            health of every coordinated project (used by the digest)

The guard records which session ran `claim` / `join` (it reads the `coord-...:` line they print). Without the guard,
pass --session with the session id. Files live in $CLAUDE_HELPER_HOME/coord/<project>/: registry.json, STATE.md,
tasks/T<n>.md. The project is the git repository (all its worktrees count as one).
"""
import argparse, fcntl, glob, hashlib, json, os, re, shutil, statistics as S, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser(os.getenv('CLAUDE_HELPER_HOME', '~/.claude-helper'))
COORD = os.path.join(HOME, 'coord')
ROOT = os.path.expanduser(os.getenv('CLAUDE_PROJECTS', '~/.claude/projects'))
APP = os.path.expanduser(os.getenv('CLAUDE_DESKTOP_SESSIONS', '~/Library/Application Support/Claude/claude-code-sessions'))
MAX_GENERATIONS = 3
ACTIVE_S = 2 * 3600            # a coordinator active this recently cannot be replaced without --takeover
PLACEHOLDER = '(decisions, what is left, how to verify)'
SECTIONS = ('Open items', 'History', 'Learned')
MARK = re.compile(r'^coord-(claim|join): (\S+)(?: (T\d+))?$', re.M)


def now():
    return time.strftime('%Y-%m-%d %H:%M')


def project(cwd=None):
    """(id, root) of the git repository at cwd: worktrees share the common dir, so they map to one project."""
    cwd = os.path.realpath(cwd or os.getcwd())          # symlinked paths (e.g. /var -> /private/var) map to one project
    try:
        out = subprocess.run(['git', '-C', cwd, 'rev-parse', '--git-common-dir'], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out = ''
    common = os.path.normpath(os.path.join(cwd, out)) if out else ''
    root = os.path.dirname(common) if common.endswith('.git') else (common or cwd)
    name = re.sub(r'[^A-Za-z0-9._-]', '-', os.path.basename(root)) or 'project'
    return f'{name}-{hashlib.md5(root.encode()).hexdigest()[:6]}', root


def pdir(pid):
    return os.path.join(COORD, pid)


class Lock:
    def __init__(self, pid):
        os.makedirs(pdir(pid), exist_ok=True)
        self.f = open(os.path.join(pdir(pid), '.lock'), 'w')

    def __enter__(self):
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def load_reg(pid):
    try:
        return json.load(open(os.path.join(pdir(pid), 'registry.json')))
    except (OSError, ValueError):
        return dict(project=pid, coordinator=None, previous=[], workers={})


def save(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path + '.tmp', 'w').write(text)
    os.replace(path + '.tmp', path)


def save_reg(pid, reg):
    save(os.path.join(pdir(pid), 'registry.json'), json.dumps(reg, indent=1))


# ---- task files --------------------------------------------------------------------------------------------------

def task_path(pid, tid):
    return os.path.join(pdir(pid), 'tasks', tid + '.md')


def read_task(pid, tid):
    try:
        lines = open(task_path(pid, tid)).read().splitlines()
    except OSError:
        sys.exit(f'no task {tid} in this project (see `coord status`)')
    t = dict(id=tid, title='', head={}, sec={s: [] for s in SECTIONS})
    cur = None
    for l in lines:
        if l.startswith('# ') and not t['title']:
            t['title'] = l[2:].split(': ', 1)[-1]
        elif l.startswith('## '):
            cur = l[3:].strip()
            t['sec'].setdefault(cur, [])
        elif cur:
            if l.strip():
                t['sec'][cur].append(l)
        elif ': ' in l:
            k, v = l.split(': ', 1)
            t['head'][k.strip()] = v.strip()
    return t


def write_task(pid, t):
    out = [f"# {t['id']}: {t['title']}"] + [f'{k}: {v}' for k, v in t['head'].items()]
    for s, ls in t['sec'].items():
        out += ['', f'## {s}'] + ls
    save(task_path(pid, t['id']), '\n'.join(out) + '\n')


def itext(line):
    """Item text without its checkbox and move note: '- [>T5] fix x (moved: why)' -> 'fix x'."""
    return re.sub(r'^- \[[^\]]*\] ', '', line).split(' (moved: ')[0]


def items(t, state=' '):
    return [(i, l) for i, l in enumerate(t['sec']['Open items']) if l.startswith(f'- [{state}] ')]


def find_item(t, ref):
    op = items(t)
    if ref.isdigit() and 1 <= int(ref) <= len(op):
        return op[int(ref) - 1]
    hit = [x for x in op if ref.lower() in x[1].lower()]
    if len(hit) != 1:
        sys.exit(f"{len(hit)} open items in {t['id']} match {ref!r}: use the number from `coord status`")
    return hit[0]


def generations(t):
    return sum(bool(re.match(r'- \S+ \S+ started ', l)) for l in t['sec']['History'])


def history(t, text):
    t['sec']['History'].append(f'- {now()} {text}')


def task_ids(pid):
    ids = (os.path.basename(p)[:-3] for p in glob.glob(os.path.join(pdir(pid), 'tasks', 'T*.md')))
    return sorted((x for x in ids if re.fullmatch(r'T\d+', x)), key=lambda x: int(x[1:]))


# ---- sessions (transcripts and the optional desktop app) ----------------------------------------------------------

def transcript(sid):
    hits = glob.glob(os.path.join(ROOT, '*', f'{sid}.jsonl')) if sid else []
    return hits[0] if hits else None


def session_info(sid):
    """(seconds since last activity, context k) from the session's transcript; (None, None) if not found."""
    p = transcript(sid)
    if not p:
        return None, None
    ctx = None
    try:
        with open(p, 'rb') as f:
            f.seek(max(0, os.path.getsize(p) - 300_000))
            for line in reversed(f.read().decode('utf-8', 'ignore').splitlines()):
                if '"usage"' in line and '"type":"assistant"' in line:
                    u = (json.loads(line).get('message') or {}).get('usage') or {}
                    ctx = sum(int(u.get(k) or 0) for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')) / 1000
                    break
    except (OSError, ValueError):
        pass
    return time.time() - os.path.getmtime(p), ctx


def edited_files(sid):
    out, p = set(), transcript(sid)
    if not p:
        return out
    for line in open(p, errors='replace'):
        if '"type":"assistant"' in line and '"file_path"' in line:
            for m in re.finditer(r'"name":"(?:Edit|Write|MultiEdit|NotebookEdit)","input":\{"file_path":"([^"]+)"', line):
                out.add(m.group(1))
    return out


def app_sessions():
    """Desktop-app session records (best effort; empty without the app). cli id -> record."""
    out = {}
    for f in glob.glob(os.path.join(APP, '*', '*', 'local_*.json')):
        try:
            d = json.load(open(f))
        except (OSError, ValueError):
            continue
        if d.get('cliSessionId'):
            out[d['cliSessionId']] = d
    return out


def app_name(sid, app=None):
    d = (app if app is not None else app_sessions()).get(sid)
    return f"{d.get('sessionId')} ({d.get('title') or 'untitled'})" if d else None


# ---- guard hook entry point --------------------------------------------------------------------------------------

def record(kind, pid, tid, sid):
    """Called by guard.py when a session's `coord claim` / `coord join` output passes through PostToolUse."""
    with Lock(pid):
        reg = load_reg(pid)
        if kind == 'claim':
            c = reg.get('coordinator') or {}
            if c.get('pending') and not c.get('sid'):
                c.update(sid=sid, since=now())
                c.pop('pending', None)
                reg['coordinator'] = c
        elif kind == 'join' and tid and os.path.exists(task_path(pid, tid)):
            t = read_task(pid, tid)
            if t['head'].get('session') != sid:
                t['head'].update(status='active', session=sid)
                history(t, f'started {sid}')
                write_task(pid, t)
            reg.setdefault('workers', {})[sid] = tid
        save_reg(pid, reg)
    return 'coordinator' if kind == 'claim' else 'worker'


def role_of(pid, sid):
    reg = load_reg(pid)
    if (reg.get('coordinator') or {}).get('sid') == sid:
        return 'coordinator'
    return 'worker' if sid in reg.get('workers', {}) else ''


# ---- commands ----------------------------------------------------------------------------------------------------

def install_templates():
    for name in ('PLAYBOOK.md', 'WORKER-BRIEF.md'):
        dst = os.path.join(COORD, name)
        if not os.path.exists(dst):
            os.makedirs(COORD, exist_ok=True)
            shutil.copy(os.path.join(HERE, 'templates', 'coord-' + name.lower()), dst)


def cmd_claim(a, pid, root):
    with Lock(pid):
        reg = load_reg(pid)
        c = reg.get('coordinator') or {}
        if c.get('sid') and c['sid'] != a.session and not a.takeover:
            idle, _ = session_info(c['sid'])
            if idle is not None and idle < ACTIVE_S:
                sys.exit(f"refused: session {app_name(c['sid']) or c['sid']} is this project's coordinator and was active {idle / 60:.0f} min ago. "
                         'If that is you, you are still the coordinator: nothing to do (after a compaction, run `coord status`). '
                         'Otherwise message it, or run `coord claim --takeover` if it is gone.')
        if c.get('sid'):
            reg.setdefault('previous', []).append(dict(c, until=now()))
        reg.update(project=pid, root=root, coordinator=dict(sid=a.session, since=now()) if a.session else dict(pending=now()))
        save_reg(pid, reg)
    install_templates()
    state = os.path.join(pdir(pid), 'STATE.md')
    if not os.path.exists(state):
        save(state, '# Coordinator state\n\n## Goals\n\n## Decisions\n\n## Waiting on the owner\n\n## Next tick\n')
    print(f'coord-claim: {pid}')
    print(f'You coordinate {root}. Keep {state} current (max ~150 lines); it is what you re-read after a compaction.')
    print(f"Playbook: {os.path.join(COORD, 'PLAYBOOK.md')}. Worker brief template: {os.path.join(COORD, 'WORKER-BRIEF.md')}.")
    if not a.session:
        print('(The guard hook records this session id. Without it, run again with --session <your session id>.)')
    if not task_ids(pid):
        print(FIRST_RUN)


FIRST_RUN = """
First claim in this project. Do this now:
1. Read the playbook, then fill in STATE.md: goals, decisions, what waits on the owner, next tick.
2. Take over the work in flight as tasks: for each piece of work (running worker sessions, open items from earlier
   handovers, anything you were tracking) run `claude-helper coord task new "title" --done "checkable condition" --item ...`.
   Keep each task's open items on that task; do not merge tasks to tidy up.
3. Tell every running worker session (SendMessage, or ask the owner to paste it): its task id, that its first step is
   `claude-helper coord join T<n>`, that it reports to you with STATUS DONE / BLOCKED / HANDOVER, and that it must not
   start new sessions.
4. Archive sessions that are finished with nothing unpushed; list for the owner anything you are unsure about.
5. Run `claude-helper coord status`, then tick every 30-60 min (/loop) as the playbook says.
Reply to the owner with: tasks created, sessions messaged, what you archived, what you need from them."""


def cmd_join(a, pid, root):
    t = read_task(pid, a.task)
    if t['head'].get('status') == 'done':
        sys.exit(f'{a.task} is done; ask the coordinator for a task')
    other = t['head'].get('session', '-')
    if t['head'].get('status') == 'active' and other not in ('-', a.session) and not a.force:
        idle, _ = session_info(other)
        if idle is not None and idle < ACTIVE_S:
            sys.exit(f'refused: session {other} works on {a.task} (active {idle / 60:.0f} min ago). '
                     'Ask the coordinator, or add --force if that session is you or is gone.')
    if a.session:
        record('join', pid, a.task, a.session)
    print(f'coord-join: {pid} {a.task}')
    print(f"You work on {a.task}: {t['title']}. Done when: {t['head'].get('done when', '?')}")
    for n, (_, l) in enumerate(items(t), 1):
        print(f'  {n}. {l[6:]}')
    print(f'Task file: {task_path(pid, a.task)}. Record progress with `coord tick/item/learn {a.task} ...`.')


def cmd_task(a, pid, root):
    with Lock(pid):
        ids = task_ids(pid)
        tid = f'T{int(ids[-1][1:]) + 1 if ids else 1}'
        t = dict(id=tid, title=a.title, head={'status': 'open', 'session': '-', 'done when': a.done, 'created': now()},
                 sec={'Open items': [f'- [ ] {x}' for x in a.item or []], 'History': [f'- {now()} created'], 'Learned': []})
        write_task(pid, t)
    print(f'{tid}: {task_path(pid, tid)}')


def update(pid, tid, fn):
    with Lock(pid):
        t = read_task(pid, tid)
        msg = fn(t)
        write_task(pid, t)
    print(msg)


def cmd_item(a, pid, root):
    update(pid, a.task, lambda t: t['sec']['Open items'].append(f'- [ ] {a.text}') or f'{a.task}: item added')


def cmd_tick(a, pid, root):
    def fn(t):
        i, l = find_item(t, a.ref)
        t['sec']['Open items'][i] = '- [x] ' + l[6:]
        return f'{a.task}: done: {l[6:]} ({len(items(t))} open)'
    update(pid, a.task, fn)


def cmd_learn(a, pid, root):
    update(pid, a.task, lambda t: t['sec']['Learned'].append(f'- {now()} {a.text}') or f'{a.task}: noted for siblings')


def cmd_handover(a, pid, root):
    def fn(t):
        sid = t['head'].get('session', '-')
        history(t, f"handover by {sid}: {a.note or 'no note'}")
        t['head'].update(status='handover', session='-')
        n = generations(t)
        msg = f"{a.task} handed over after {n} session(s); {len(items(t))} open items stay on {a.task}."
        if n >= MAX_GENERATIONS:
            msg += f' This task has used {n} sessions: the coordinator should ask the owner before starting another.'
        return msg
    update(pid, a.task, fn)
    with Lock(pid):
        reg = load_reg(pid)
        reg['workers'] = {s: x for s, x in reg.get('workers', {}).items() if x != a.task}
        save_reg(pid, reg)
    c = load_reg(pid).get('coordinator') or {}
    who = app_name(c.get('sid')) or c.get('sid') or 'none registered: tell the owner'
    print(f'Now report to the coordinator ({who}): STATUS HANDOVER {a.task} {a.note or ""}'.rstrip())


def cmd_move(a, pid, root):
    if a.task == a.to:
        sys.exit('source and target are the same task')
    read_task(pid, a.to)
    with Lock(pid):
        src, dst = read_task(pid, a.task), read_task(pid, a.to)
        i, l = find_item(src, a.ref)
        src['sec']['Open items'][i] = f'- [>{a.to}] {l[6:]} (moved: {a.why})'
        dst['sec']['Open items'].append(f'- [ ] {l[6:]} (from {a.task})')
        history(src, f'moved to {a.to}: {l[6:]} ({a.why})')
        history(dst, f'received from {a.task}: {l[6:]} ({a.why})')
        write_task(pid, src)
        write_task(pid, dst)
    print(f'moved to {a.to}: {l[6:]}')


def cmd_done(a, pid, root):
    def fn(t):
        op = items(t)
        if op:
            sys.exit(f'{a.task} still has {len(op)} open items: tick them, or move them with a reason (`coord move`)')
        history(t, f"done by {t['head'].get('session', '-')}")
        t['head'].update(status='done', done=now())
        return f'{a.task} done'
    update(pid, a.task, fn)


def check(pid, save_snapshot=True):
    """Everything `status` and `audit` report for one project."""
    reg, app = load_reg(pid), app_sessions()
    tasks = []
    for tid in task_ids(pid):
        try:
            tasks.append(read_task(pid, tid))
        except SystemExit:                      # removed between listing and reading
            pass
    snap_p = os.path.join(pdir(pid), '.snapshot.json')
    try:
        snap = json.load(open(snap_p))
    except (OSError, ValueError):
        snap = {}
    flags, rows, files = [], [], {}
    c = reg.get('coordinator') or {}
    if c.get('pending'):
        flags.append('the coordinator claim was never confirmed: is the guard installed? (or claim with --session)')
    for t in tasks:
        st, sid = t['head'].get('status', '?'), t['head'].get('session', '-')
        idle, ctx = session_info(sid) if sid != '-' else (None, None)
        texts = {itext(l) for l in t['sec']['Open items']}
        gone = [x for x in snap.get(t['id'], []) if x not in texts]
        if gone:
            flags.append(f"{t['id']}: {len(gone)} open item(s) vanished without tick or move: " + '; '.join(gone)[:200])
        gens = generations(t)
        if st in ('open', 'handover', 'blocked') and items(t):
            flags.append(f"{t['id']} has {len(items(t))} open items and no session working on it ({st})")
        if st == 'active' and idle is not None and idle > ACTIVE_S:
            flags.append(f"{t['id']}: its session has been idle {idle / 3600:.0f}h")
        if gens > MAX_GENERATIONS:
            flags.append(f"{t['id']} has used {gens} sessions: ask the owner")
        note = os.path.join(HOME, 'handoffs', sid[:8] + '.md')
        if sid != '-' and os.path.exists(note) and PLACEHOLDER in open(note, errors='replace').read():
            flags.append(f"{t['id']}: handover note {note} is still unfilled")
        if st == 'active' and sid != '-':
            files[t['id']] = edited_files(sid)
        rows.append(dict(id=t['id'], title=t['title'], status=st, session=sid, open=len(items(t)), gens=gens, items=[itext(l) for _, l in items(t)],
                         idle_h=None if idle is None else round(idle / 3600, 1), ctx=None if ctx is None else round(ctx)))
    ids = sorted(files)
    for i, x in enumerate(ids):
        for y in ids[i + 1:]:
            both = files[x] & files[y]
            if both:
                flags.append(f'{x} and {y} both edit: ' + ', '.join(sorted(os.path.basename(f) for f in both))[:160])
    root = reg.get('root') or ''
    if app and root:
        known = {c.get('sid')} | set(reg.get('workers', {})) | {t['head'].get('session') for t in tasks}
        by_local = {d.get('sessionId'): d for d in app.values()}
        claimed = (c.get('since') or c.get('pending') or '')
        for cli, d in app.items():
            cwd = d.get('originCwd') or d.get('cwd') or ''
            if not (cwd == root or cwd.startswith(root + os.sep)) or d.get('isArchived'):
                continue
            name = d.get('title') or d.get('sessionId')
            idle = time.time() - (d.get('lastActivityAt') or 0) / 1000
            status = (d.get('postTurnSummary') or {}).get('status_category')
            parent = by_local.get((d.get('spawnedFrom') or {}).get('sessionId'))
            if status == 'completed' and idle > ACTIVE_S and cli != c.get('sid'):
                flags.append(f'finished but not archived: {name}')
            elif parent and parent.get('isArchived'):
                flags.append(f'orphan (its starter is archived): {name}; adopt it or archive it')
            elif claimed and cli not in known and time.strftime('%Y-%m-%d %H:%M', time.localtime((d.get('createdAt') or 0) / 1000)) > claimed:
                flags.append(f'not on any task: {name}')
    if save_snapshot and os.path.exists(os.path.join(pdir(pid), 'registry.json')):
        save(snap_p, json.dumps({t['id']: [itext(l) for _, l in items(t)] for t in tasks}))
    return dict(project=pid, root=root, coordinator=c, previous=len(reg.get('previous', [])), tasks=rows, flags=flags)


def cmd_status(a, pid, root):
    r = check(pid)
    c = r['coordinator']
    who = app_name(c.get('sid')) or c.get('sid') or ('pending confirmation' if c.get('pending') else 'none (run `coord claim`)')
    print(f"project {pid}  ({r['root'] or root})\ncoordinator: {who}" + (f"  (#{r['previous'] + 1})" if r['previous'] else ''))
    print('\n  task  status    sessions open  ctx k  idle h  title')
    for t in r['tasks']:
        f = lambda v: '-' if v is None else str(v)
        print(f"  {t['id']:5s} {t['status']:9s} {t['gens']:8d} {t['open']:4d} {f(t['ctx']):>6s} {f(t['idle_h']):>7s}  {t['title'][:60]}")
        if t['status'] != 'done':
            print(''.join(f'        {n}. {x}\n' for n, x in enumerate(t['items'], 1)), end='')
    print('\nneeds attention:' + ('' if r['flags'] else ' nothing'))
    for x in r['flags']:
        print('  - ' + x)


def first_call_ctx(days):
    """Median context of the first API call per project over the last N days: what every new session starts with."""
    since, by = time.time() - days * 86400, {}
    for p in glob.glob(os.path.join(ROOT, '*', '*.jsonl')):
        try:
            if os.path.getmtime(p) < since:
                continue
            with open(p, errors='replace') as f:
                for line in f:
                    if '"type":"assistant"' in line and '"usage"' in line and '"isSidechain":true' not in line:
                        u = (json.loads(line).get('message') or {}).get('usage') or {}
                        k = sum(int(u.get(x) or 0) for x in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
                        name = os.path.basename(os.path.dirname(p)).split('--claude-worktrees')[0]
                        name = re.sub(r'^(www|code|src|dev|projects|repos|git|work|Documents|Developer)-', '', re.sub(r'^-(Users|home)-[^-]+-', '', name))
                        by.setdefault(name, []).append(k / 1000)
                        break
        except (OSError, ValueError):
            continue
    return {k: (S.median(v), len(v)) for k, v in by.items() if len(v) >= 3}


def audit(days=7):
    projects = [check(os.path.basename(os.path.dirname(p)), save_snapshot=False)
                for p in glob.glob(os.path.join(COORD, '*', 'registry.json'))]
    return dict(days=days, projects=projects, startup=first_call_ctx(days))


def render_audit(o, md=False):
    L = ['## Coordination' if md else 'coordination']
    if not o['projects']:
        L.append('no coordinated projects (run `claude-helper coord claim` in a session to start)')
    for p in o['projects']:
        g = [t['gens'] for t in p['tasks']]
        done = sum(t['status'] == 'done' for t in p['tasks'])
        L.append(f"- {p['project']}: coordinator {'yes' if (p['coordinator'] or {}).get('sid') else 'NO'}, "
                 f"{len(p['tasks'])} tasks ({done} done), sessions per task median {S.median(g) if g else 0:.0f} max {max(g) if g else 0}, "
                 f"{len(p['flags'])} things need attention")
        L += [f'  - {x}' for x in p['flags'][:8]]
    if o['startup']:
        L += ['', '### Start-up context (median first call, last %d days)' % o['days'] if md else 'start-up context (median first call)']
        for k, (v, n) in sorted(o['startup'].items(), key=lambda kv: -kv[1][0])[:8]:
            L.append(f'- {k[:40]}: {v:.0f}k ({n} sessions)')
    return '\n'.join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='claude-helper coord', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd')
    x = sp.add_parser('claim'); x.add_argument('--takeover', action='store_true'); x.add_argument('--session')
    x = sp.add_parser('join'); x.add_argument('task'); x.add_argument('--session'); x.add_argument('--force', action='store_true')
    x = sp.add_parser('task'); x.add_argument('new', choices=['new']); x.add_argument('title')
    x.add_argument('--done', required=True, help='what must be true for the task to be finished'); x.add_argument('--item', action='append')
    x = sp.add_parser('item'); x.add_argument('task'); x.add_argument('text')
    x = sp.add_parser('tick'); x.add_argument('task'); x.add_argument('ref')
    x = sp.add_parser('learn'); x.add_argument('task'); x.add_argument('text')
    x = sp.add_parser('handover'); x.add_argument('task'); x.add_argument('--note')
    x = sp.add_parser('move'); x.add_argument('task'); x.add_argument('to'); x.add_argument('ref'); x.add_argument('--why', required=True)
    x = sp.add_parser('done'); x.add_argument('task')
    sp.add_parser('status')
    x = sp.add_parser('audit'); x.add_argument('--days', type=int, default=7); x.add_argument('--md', action='store_true')
    a = ap.parse_args(argv)
    if a.cmd == 'audit':
        print(render_audit(audit(a.days), a.md))
        return 0
    if not a.cmd:
        ap.print_help()
        return 1
    pid, root = project()
    for k in ('task', 'to'):
        if getattr(a, k, None) and re.fullmatch(r't\d+', getattr(a, k)):
            setattr(a, k, getattr(a, k).upper())
    globals()['cmd_' + a.cmd](a, pid, root)
    return 0


if __name__ == '__main__':
    sys.exit(main())
