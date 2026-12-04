#!/usr/bin/env python3
"""Is the context limit in the right place? Cost and quality by context size, per model.

Usage: ctxreport.py [--days 35] [--model opus] [--skip 10] [--orient 9] [--json FILE]
  cost      $ per call by 50k context bucket for each model, without each session's first --skip calls
            (a session's start pays a big cache write that would otherwise inflate the low buckets)
  start     what a fresh session costs before it does anything: its first call, and its first --skip calls
  breakeven for a handover at 250/300/350k: calls the old session must still have to make, for the
            cheaper calls of a fresh session to pay back its start (first call + --orient calls to get going)
  quality   per bucket: tool errors, rework (of the Edits to a file the session already changed, the share that
            change text an earlier Edit or Write in the session wrote),
            user corrections ("no", "wrong", "I said", interrupts) per 100 user prompts
  completed desktop-app sessions by peak context and the app's last status (optional; macOS app only)
  calls left calls a session made after first crossing 250/300/350k, split by whether the guard warned it
            (enforce) or held the warning back (holdout, see `holdout` in docs/rules.md). Only the holdout
            numbers are unbiased: a warning itself shortens the session.
Main-thread calls only (subagents excluded). Read-only.
"""
import argparse, collections as C, datetime as D, glob, json, os, re, statistics as S, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prices import price

ROOT = os.path.expanduser(os.getenv('CLAUDE_PROJECTS', '~/.claude/projects'))
HOME = os.path.expanduser(os.getenv('CLAUDE_HELPER_HOME', '~/.claude-helper'))
APP = os.path.expanduser(os.getenv('CLAUDE_DESKTOP_SESSIONS', '~/Library/Application Support/Claude/claude-code-sessions'))
STEP = 50
THRESHOLDS = (250, 300, 350)
CORRECTION = re.compile(r"^\s*(no\b|nope\b|wrong\b|stop\b|wait\b|not what|that'?s not|that is not|i said\b|i told you|"
                        r"you didn'?t\b|you did not\b|you forgot|why did you|undo\b|revert\b|again\?)", re.I)
INTERRUPT = '[Request interrupted by user'


def cost_parts(u, model):
    p = price(model)
    cw = u.get('cache_creation_input_tokens') or 0
    cc = u.get('cache_creation') or {}
    c1 = cc.get('ephemeral_1h_input_tokens', 0) or 0
    c5 = cc.get('ephemeral_5m_input_tokens', cw - c1) or 0
    read = (u.get('cache_read_input_tokens') or 0) * p.get('cache_read', 0.1 * p['in']) / 1e6
    write = ((u.get('input_tokens') or 0) + 1.25 * c5 + 2.0 * c1) * p['in'] / 1e6
    return read, write, (u.get('output_tokens') or 0) * p['out'] / 1e6


def ctx_of(u):
    return sum(int(u.get(k) or 0) for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))


def bucket(k):
    return min(int(k // STEP) * STEP, 400)


def family(model):
    """claude-opus-5-5-20261001 -> opus-5-5: one row per model family and version."""
    m = re.match(r'claude-([a-z]+(?:-\d+)+?)(?:-\d{8})?$', model or '')
    return m.group(1) if m else (model or '?')


def user_text(c):
    if isinstance(c, str):
        return c
    return ' '.join(b.get('text', '') for b in c or [] if isinstance(b, dict) and b.get('type') == 'text')


def read_session(path):
    """Ordered main-thread calls with their usage, model, tool uses, and the user prompts between them."""
    calls, by_id, errs, prompts = [], {}, set(), []
    for line in open(path, errors='replace'):
        if '"isSidechain":true' in line:
            continue
        if '"type":"assistant"' in line:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            m = d.get('message') or {}
            if not m.get('id') or not m.get('usage') or m.get('model') == '<synthetic>':
                continue
            c = by_id.get(m['id'])
            if c is None:
                c = by_id[m['id']] = dict(model=m.get('model'), ts=d.get('timestamp', ''), tools=[], n=len(calls))
                calls.append(c)
            c['u'] = m['usage']
            c['tools'] += [b for b in m.get('content') or [] if isinstance(b, dict) and b.get('type') == 'tool_use']
        elif '"type":"user"' in line:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            c = (d.get('message') or {}).get('content')
            if isinstance(c, list) and any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in c):
                errs.update(b.get('tool_use_id') for b in c if isinstance(b, dict) and b.get('type') == 'tool_result' and b.get('is_error'))
                continue
            t = user_text(c).strip()
            if t and not t.startswith('<') and not t.startswith('Another Claude session sent'):
                prompts.append((len(calls), t))
    return calls, errs, prompts


def compute(days=35, skip=10, orient=9, model_filter='opus'):
    since = time.time() - days * 86400
    cost = C.defaultdict(lambda: C.defaultdict(C.Counter))      # family -> bucket -> sums
    start = C.defaultdict(lambda: dict(first=[], firstn=[]))
    qual = C.defaultdict(C.Counter)
    peak_by_cli, crossings = {}, []
    for path in glob.glob(os.path.join(ROOT, '*', '*.jsonl')):
        try:
            if os.path.getmtime(path) < since:
                continue
            calls, errs, prompts = read_session(path)
        except OSError:
            continue
        if not calls:
            continue
        sid = os.path.basename(path)[:-6]
        fam0 = family(calls[0]['model'])
        r0 = cost_parts(calls[0]['u'], calls[0]['model'])
        start[fam0]['first'].append(sum(r0))
        if len(calls) >= skip:
            start[fam0]['firstn'].append(sum(sum(cost_parts(c['u'], c['model'])) for c in calls[:skip]))
        written = C.defaultdict(list)               # file -> text our own earlier edits wrote
        peak, crossed = 0, {}
        for i, c in enumerate(calls):
            k = ctx_of(c['u']) / 1000
            peak = max(peak, k)
            for t in THRESHOLDS:
                if k >= t and t not in crossed:
                    crossed[t] = i
            b, fam = bucket(k), family(c['model'])
            if i >= skip:
                a = cost[fam][b]
                rd, wr, out = cost_parts(c['u'], c['model'])
                a['n'] += 1; a['read'] += rd; a['write'] += wr; a['out'] += out
            if model_filter and model_filter not in (c['model'] or ''):
                for tu in c['tools']:
                    if tu.get('name') in ('Edit', 'Write', 'MultiEdit'):
                        i_ = tu.get('input') or {}
                        written[i_.get('file_path')].append(i_.get('new_string') or i_.get('content') or '')
                continue
            q = qual[b]
            q['calls'] += 1
            for tu in c['tools']:
                q['tools'] += 1
                q['errors'] += tu.get('id') in errs
                if tu.get('name') in ('Edit', 'MultiEdit'):
                    i_ = tu.get('input') or {}
                    old, fp = i_.get('old_string') or '', i_.get('file_path')
                    if written[fp]:             # only edits to a file this session already changed can be rework
                        q['edits'] += 1
                        if len(old) >= 20 and any(old in w or (len(w) >= 20 and w in old) for w in written[fp][-20:]):
                            q['rework'] += 1
                    written[fp].append(i_.get('new_string') or '')
                elif tu.get('name') == 'Write':
                    written[(tu.get('input') or {}).get('file_path')].append((tu.get('input') or {}).get('content') or '')
        for n, t in prompts:
            if n == 0 or n > len(calls):
                continue
            prev = calls[n - 1]
            if model_filter and model_filter not in (prev['model'] or ''):
                continue
            q = qual[bucket(ctx_of(prev['u']) / 1000)]
            q['prompts'] += 1
            q['corrections'] += bool(CORRECTION.match(t)) or t.startswith(INTERRUPT)
        peak_by_cli[sid] = peak
        if crossed:
            crossings.append((sid, len(calls), crossed))
    return dict(cost=cost, start=start, qual=qual, peak=peak_by_cli, crossings=crossings, skip=skip, orient=orient,
                days=days, model_filter=model_filter)


def guard_modes(days):
    """session -> mode of its first ctx-warn firing (enforce / holdout / shadow), from events.jsonl."""
    since, out = time.time() - days * 86400, {}
    try:
        for line in open(os.path.join(HOME, 'events.jsonl')):
            e = json.loads(line)
            if e.get('rule') == 'ctx-warn' and e.get('ts', 0) >= since:
                out.setdefault(e['session'], e.get('mode', 'enforce'))
    except (OSError, ValueError):
        pass
    return out


def app_status():
    """cli session id -> the desktop app's last status for it (completed / blocked / ...). Empty off macOS."""
    out = {}
    for f in glob.glob(os.path.join(APP, '*', '*', 'local_*.json')):
        try:
            d = json.load(open(f))
        except (OSError, ValueError):
            continue
        cli = d.get('cliSessionId')
        if cli:
            out[cli] = ((d.get('postTurnSummary') or {}).get('status_category')) or 'none'
    return out


def per_call(rows, lo, hi):
    n = sum(rows[b]['n'] for b in rows if lo <= b < hi)
    return sum(rows[b]['read'] + rows[b]['write'] + rows[b]['out'] for b in rows if lo <= b < hi) / n if n else None


def render(o):
    L = [f"context report, last {o['days']} days (main threads; buckets skip each session's first {o['skip']} calls)", '']
    fams = sorted(o['cost'], key=lambda f: -sum(a['n'] for a in o['cost'][f].values()))
    for fam in fams[:4]:
        rows = o['cost'][fam]
        total = sum(a['n'] for a in rows.values())
        if total < 200:
            continue
        L.append(f'{fam}: {total} calls')
        L.append('  context    calls   $/call    read   write     out')
        for b in sorted(rows):
            a = rows[b]
            if a['n'] < 20:
                continue
            lab = f'{b}k+' if b == 400 else f'{b}-{b + STEP}k'
            L.append(f"  {lab:9s} {a['n']:6d}   {(a['read'] + a['write'] + a['out']) / a['n']:.3f}   {a['read'] / a['n']:.3f}   "
                     f"{a['write'] / a['n']:.3f}   {a['out'] / a['n']:.3f}")
        s = o['start'].get(fam)
        if s and s['first']:
            f1 = S.median(s['first'])
            fn = S.median(s['firstn']) if s['firstn'] else None
            L.append(f"  fresh session: first call ${f1:.2f}" + (f", first {o['skip']} calls ${fn:.2f}" if fn else '') +
                     f"  (median of {len(s['first'])} sessions)")
            fresh = per_call(rows, 100, 200)
            if fresh:
                over = f1 + o['orient'] * fresh
                parts = []
                for t in o.get('thresholds', THRESHOLDS):
                    old = per_call(rows, t, t + STEP)
                    if old and old > fresh:
                        parts.append(f'{t}k: {over / (old - fresh):.0f} calls')
                    elif old:
                        parts.append(f'{t}k: never')
                L.append(f"  handover pays back after (start ${over:.2f} incl. {o['orient']} orientation calls; fresh session "
                         f"${fresh:.3f}/call): " + ', '.join(parts))
        L.append('')
    q = o['qual']
    L.append(f"quality by context ({o['model_filter'] or 'all models'})")
    L.append('  context    calls  tool-err%  rework/100 re-edits  corrections/100 prompts (prompts)')
    for b in sorted(q):
        a = q[b]
        if a['calls'] < 50:
            continue
        lab = f'{b}k+' if b == 400 else f'{b}-{b + STEP}k'
        L.append(f"  {lab:9s} {a['calls']:6d}  {100 * a['errors'] / max(a['tools'], 1):8.1f}  {100 * a['rework'] / max(a['edits'], 1):15.1f}"
                 f"  {100 * a['corrections'] / max(a['prompts'], 1):21.1f} ({a['prompts']})")
    st = app_status()
    if st:
        by = C.defaultdict(C.Counter)
        for cli, pk in o['peak'].items():
            if cli in st:
                by[min(int(pk // 100) * 100, 400)][st[cli]] += 1
        L += ['', 'desktop sessions by peak context: share that ended completed / blocked / other']
        for b in sorted(by):
            n = sum(by[b].values())
            L.append(f"  peak {b}k+{'' if b == 400 else f' to {b + 100}k':9s} {n:5d} sessions  completed {100 * by[b]['completed'] / n:4.0f}%  "
                     f"blocked {100 * by[b]['blocked'] / n:4.0f}%  other {100 * (n - by[b]['completed'] - by[b]['blocked']) / n:4.0f}%")
    modes = guard_modes(o['days'])
    L += ['', 'calls left after first crossing (median, sessions); holdout = warning held back, the unbiased one']
    for t in THRESHOLDS:
        g = C.defaultdict(list)
        for sid, n, crossed in o['crossings']:
            if t in crossed:
                g[modes.get(sid, 'no warning logged')].append(n - crossed[t] - 1)
        L.append(f'  {t}k: ' + ('   '.join(f'{m} {S.median(v):.0f} ({len(v)})' for m, v in sorted(g.items())) or 'none'))
    return '\n'.join(L)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--days', type=int, default=35)
    ap.add_argument('--skip', type=int, default=10, help="leave each session's first N calls out of the buckets")
    ap.add_argument('--orient', type=int, default=9, help='calls a fresh session needs before it does real work')
    ap.add_argument('--model', default='opus', help="quality section: model id substring ('' = all)")
    ap.add_argument('--json', help='also write the raw numbers here')
    a = ap.parse_args()
    o = compute(a.days, a.skip, a.orient, a.model)
    print(render(o))
    if a.json:
        json.dump({k: v for k, v in o.items() if k not in ('peak', 'crossings')}, open(a.json, 'w'), default=dict, indent=1)
