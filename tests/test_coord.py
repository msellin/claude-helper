"""Offline tests for `coord` and the guard's coordination rules. Temp git repo, temp CLAUDE_HELPER_HOME, no desktop app.
Run: python3 -m unittest discover tests"""
import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def assistant(i, ctx):
    return {'type': 'assistant', 'timestamp': '2026-01-01T10:00:00Z', 'cwd': '/tmp/x',
            'message': {'id': f'm{i}', 'model': 'claude-opus-x', 'content': [{'type': 'text', 'text': 'ok'}],
                        'usage': {'input_tokens': 10, 'cache_read_input_tokens': ctx, 'cache_creation_input_tokens': 0, 'output_tokens': 5}}}


class Coord(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, 'repo')
        os.makedirs(self.repo)
        subprocess.run(['git', 'init', '-q', self.repo], check=True)
        self.env = dict(os.environ, CLAUDE_HELPER_HOME=os.path.join(self.tmp, 'home'), CLAUDE_PROJECTS=os.path.join(self.tmp, 'projects'),
                        CLAUDE_DESKTOP_SESSIONS=os.path.join(self.tmp, 'no-app'))
        self.env.pop('CLAUDE_HELPER_OFF', None)
        os.makedirs(os.path.join(self.tmp, 'projects', 'p'))
        self.rules = os.path.join(self.tmp, 'rules.json')
        self.env['CLAUDE_HELPER_RULES'] = self.rules
        json.dump({'rules': []}, open(self.rules, 'w'))

    def coord(self, *args, ok=True):
        r = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'coord.py'), *args], cwd=self.repo, capture_output=True,
                           text=True, env=self.env)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r

    def transcript(self, sid, ctxs):
        p = os.path.join(self.tmp, 'projects', 'p', sid + '.jsonl')       # append-only, like a real transcript
        self.n = getattr(self, 'n', 0) + len(ctxs)
        with open(p, 'a') as f:
            f.writelines(json.dumps(assistant(self.n * 10 + i, c), separators=(',', ':')) + '\n' for i, c in enumerate(ctxs))
        return p

    def hook(self, sid, tool, inp, response=None, event='PostToolUse', ctxs=(1000,)):
        ev = dict(hook_event_name=event, session_id=sid, transcript_path=self.transcript(sid, ctxs), tool_name=tool,
                  tool_input=inp, tool_response=response, cwd=self.repo)
        return subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'guard.py')], input=json.dumps(ev), capture_output=True,
                              text=True, env=self.env).stdout

    def claim_as(self, sid, *extra):
        r = self.coord('claim', *extra)
        self.claim_out = r.stdout
        self.hook(sid, 'Bash', {'command': 'claude-helper coord claim'}, {'stdout': r.stdout})
        return r

    def registry(self):
        return json.load(open(next(os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(self.tmp, 'home', 'coord'))
                                   for f in fs if f == 'registry.json')))

    def test_claim_is_recorded_by_the_guard_and_a_second_claim_is_refused(self):
        self.claim_as('coord-1')
        self.assertEqual(self.registry()['coordinator']['sid'], 'coord-1')
        self.assertIn('First claim in this project', self.claim_out)
        r = self.coord('claim', ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('refused', r.stderr)
        self.claim_as('coord-2', '--takeover')
        reg = self.registry()
        self.assertEqual(reg['coordinator']['sid'], 'coord-2')
        self.assertEqual(reg['previous'][0]['sid'], 'coord-1')
        home = os.path.join(self.tmp, 'home', 'coord')
        self.assertTrue(os.path.exists(os.path.join(home, 'PLAYBOOK.md')) and os.path.exists(os.path.join(home, 'WORKER-BRIEF.md')))

    def test_task_lifecycle_keeps_items_on_the_task(self):
        self.claim_as('coord-1')
        self.assertIn('T1:', self.coord('task', 'new', 'Fix login', '--done', 'tests pass', '--item', 'a', '--item', 'b').stdout)
        self.coord('task', 'new', 'Other', '--done', 'x')
        r = self.coord('join', 't1')
        self.hook('worker-1', 'Bash', {'command': 'claude-helper coord join T1'}, {'stdout': r.stdout})
        self.assertEqual(self.registry()['workers'], {'worker-1': 'T1'})
        self.assertIn('refused', self.coord('join', 'T1', ok=False).stderr)    # T1 is worked on by a live session
        self.coord('item', 'T1', 'server started check')                         # must not count as a session
        self.coord('tick', 'T1', 'server started')
        self.coord('tick', 'T1', '1')
        self.assertIn('still has 1 open', self.coord('done', 'T1', ok=False).stderr)
        self.assertIn('handed over after 1 session', self.coord('handover', 'T1', '--note', 'n.md').stdout)
        self.coord('move', 'T1', 'T2', 'b', '--why', 'belongs there')
        self.coord('done', 'T1')
        t1 = open(os.path.join(os.path.dirname(self.registry_path()), 'tasks', 'T1.md')).read()
        self.assertIn('- [>T2] b (moved: belongs there)', t1)
        self.assertIn('started worker-1', t1)
        self.assertIn('- [ ] b (from T1)', open(os.path.join(os.path.dirname(self.registry_path()), 'tasks', 'T2.md')).read())

    def registry_path(self):
        return next(os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(self.tmp, 'home', 'coord')) for f in fs if f == 'registry.json')

    def test_status_flags_items_that_vanish_without_a_record(self):
        self.claim_as('coord-1')
        self.coord('task', 'new', 'T', '--done', 'x', '--item', 'keep me', '--item', 'lose me')
        self.coord('status')
        p = os.path.join(os.path.dirname(self.registry_path()), 'tasks', 'T1.md')
        text = open(p).read()
        open(p, 'w').write(text.replace('- [ ] lose me\n', ''))
        out = self.coord('status').stdout
        self.assertIn('vanished without tick or move: lose me', out)
        self.assertIn('no session working on it', out)

    def test_guard_roles_and_coordination_rules(self):
        json.dump({'rules': [
            dict(id='ctx-warn', metric='context_k', gte=250, event='PostToolUse', action='warn', mode='enforce', skip_roles=['coordinator'],
                 message='hand over'),
            dict(id='coord-checkpoint', roles=['coordinator'], metric='context_k', gte=250, event='PostToolUse', action='warn',
                 mode='enforce', message='checkpoint STATE.md'),
            dict(id='spawn-outside', metric='spawn_outside_coordinator', gte=1, event='PostToolUse', action='warn', mode='enforce',
                 message='tell the coordinator'),
            dict(id='compacted', metric='coord_compactions', gte=1, repeat_step=1, event='PostToolUse', action='warn', mode='enforce',
                 message='re-read STATE.md')]}, open(self.rules, 'w'))
        self.claim_as('coord-1')
        out = self.hook('coord-1', 'Bash', {'command': 'ls'}, ctxs=(300_000,))
        self.assertIn('checkpoint STATE.md', out)
        self.assertNotIn('hand over', out)
        self.assertIn('re-read STATE.md', self.hook('coord-1', 'Bash', {'command': 'ls'}, ctxs=(300_000, 90_000)))
        other = self.hook('someone', 'Bash', {'command': 'ls'}, ctxs=(300_000,))
        self.assertIn('hand over', other)
        self.assertNotIn('checkpoint', other)
        self.assertIn('tell the coordinator', self.hook('someone', 'mcp__x__start_session', {}, ctxs=(1000,)))
        self.assertEqual(self.hook('coord-1', 'mcp__x__start_session', {}, ctxs=(90_000,)).strip(), '')
        roles = {e['session']: e.get('role') for e in map(json.loads, open(os.path.join(self.tmp, 'home', 'events.jsonl')))}
        self.assertEqual(roles['coord-1'], 'coordinator')

    def test_unfilled_handover_note_is_flagged_until_filled(self):
        json.dump({'rules': [
            dict(id='ctx-warn', handoff=True, metric='context_k', gte=250, event='PostToolUse', action='warn', mode='enforce', message='see {handoff}'),
            dict(id='handoff-unfilled', metric='handoff_unfilled', gte=2, repeat_step=10, event='PostToolUse', action='warn', mode='enforce',
                 message='fill {handoff}')]}, open(self.rules, 'w'))
        self.hook('w', 'Bash', {'command': 'ls'}, ctxs=(300_000,))
        self.hook('w', 'Bash', {'command': 'ls'}, ctxs=(300_000,))
        out = self.hook('w', 'Bash', {'command': 'ls'}, ctxs=(300_000,))
        self.assertIn('fill ', out)
        note = os.path.join(self.tmp, 'home', 'handoffs', 'w.md')
        open(note, 'w').write('done: all; left: nothing')
        for _ in range(3):
            self.assertNotIn('fill ', self.hook('w', 'Bash', {'command': 'ls'}, ctxs=(300_000,)))

    def test_audit_without_projects(self):
        r = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'coord.py'), 'audit', '--md'], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('no coordinated projects', r.stdout)


if __name__ == '__main__':
    unittest.main()
