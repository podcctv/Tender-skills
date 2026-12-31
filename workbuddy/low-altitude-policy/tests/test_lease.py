"""Offline lease transitions in disposable user profiles, with separate processes."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
SPEC = importlib.util.spec_from_file_location('batch_lease', SCRIPT)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)
TEAM, KEY, PROOF = 'a' * 64, 'b' * 64, 'c' * 64


class LeaseTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name) / '临时 用户'
        self.home.mkdir()

    def slot(self, op, token=None, *, run='job-one', kind='上传', now=5000, **kwargs):
        return batch.local_slot(self.home, TEAM, kind, KEY, run, op, token, now, **kwargs)

    def compete(self, operation, runs, token=None):
        # The test child reads one request on stdin. Workspaces differ, the profile is shared.
        workers = []
        try:
            for i, run in enumerate(runs):
                folder = self.home / f'batch-{i}'
                folder.mkdir(exist_ok=True)
                child = subprocess.Popen([sys.executable, '-I', '-B', Path(__file__).resolve(), '--child'],
                                         cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE)
                workers.append((child, run))
            for child, run in workers:
                request = [str(self.home), TEAM, '上传', KEY, run, operation, token, 5000]
                child.stdin.write((json.dumps(request) + '\n').encode())
                child.stdin.flush()
            answers = []
            for child, _ in workers:
                out, err = child.communicate(timeout=30)
                self.assertEqual(child.returncode, 0, err)
                answers.append(json.loads(out))
            return answers
        finally:
            for child, _ in workers:
                if child.poll() is None:
                    child.kill()
                    child.communicate()

    def test_competing_processes_get_one_claim_and_one_send(self):
        runs = [f'job-{i}' for i in range(6)]
        attempts = self.compete('claim', runs)
        self.assertCountEqual([r['状态'] for r in attempts], ['获准'] + ['占用'] * 5)
        self.assertEqual(sum(bool(r['令牌']) for r in attempts), 1)
        i = next(i for i, response in enumerate(attempts) if response['状态'] == '获准')
        sends = self.compete('sending', [runs[i]] * 4, attempts[i]['令牌'])
        self.assertCountEqual([r['状态'] for r in sends], ['获准'] + ['待核'] * 3)
        self.assertTrue(all(r['令牌'] is None for r in sends if r['状态'] != '获准'))

    def test_expiry_renewal_and_stale_owner(self):
        for kind in ('栏目', '抓取', '上传'):
            def use(*args, **kwargs):
                return self.slot(*args, kind=kind, **kwargs)
            with self.subTest(kind=kind):
                first = use('claim')
                ticket = first['令牌']
                self.assertEqual(first['到期'], 5900)
                self.assertEqual(use('claim', now=5005)['状态'], '占用')
                self.assertEqual(use('confirm', ticket, run='job-two')['状态'], '失效')
                self.assertEqual(use('release', PROOF)['状态'], '失效')
                self.assertEqual(use('claim', ticket, now=5100)['到期'], 6000)
                self.assertEqual(use('confirm', ticket, now=5999)['到期'], 6899)
                self.assertEqual(use('release', ticket, now=6899)['状态'], '失效')
                self.assertEqual(use('claim', ticket, now=6899)['状态'], '失效')
                second = use('claim', now=6900)
                self.assertEqual(second['状态'], '获准')
                self.assertNotEqual(ticket, second['令牌'])
                self.assertEqual(use('release', ticket, now=6901)['状态'], '失效')
                self.assertEqual(use('confirm', ticket, now=6901)['状态'], '失效')
                self.assertEqual(use('release', second['令牌'], now=6901)['状态'], '已释放')
                self.assertEqual(use('claim', run='job-two', now=6902)['状态'], '获准')

    def test_unknown_receipt_survives_timeout_and_only_owner_can_settle(self):
        token = self.slot('claim')['令牌']
        self.assertEqual(self.slot('settle', token)['状态'], '失效')
        self.assertEqual(self.slot('sending', token, run='job-two')['状态'], '失效')
        granted = self.slot('sending', token)
        self.assertEqual(granted['状态'], '获准')
        self.assertIsNone(granted['到期'])
        for op in ('confirm', 'sending', 'release'):
            self.assertEqual(self.slot(op, token, now=500000)['状态'], '待核')
        self.assertEqual(self.slot('claim', run='job-two', now=500000)['状态'], '待核')
        self.assertEqual(self.slot('settle', token, run='job-two')['状态'], '失效')
        self.assertEqual(self.slot('settle', PROOF)['状态'], '失效')
        for _ in range(2):
            self.assertEqual(self.slot('settle', token, now=500001)['状态'], '已核')
        self.assertEqual(self.slot('claim', run='job-three', now=500002)['状态'], '已核')

    def test_reopen_requires_authorized_owner_and_verified_absence(self):
        for settled in (False, True):
            with self.subTest(settled=settled):
                ticket = self.slot('claim')['令牌']
                self.assertEqual(self.slot('reopen', ticket, proof=PROOF)['状态'], '失效')
                self.assertEqual(self.slot('sending', ticket)['状态'], '获准')
                if settled:
                    self.slot('settle', ticket)
                with self.assertRaises(ValueError):
                    self.slot('reopen', ticket)
                with self.assertRaises(ValueError):
                    self.slot('reopen', ticket, proof='missing')
                self.assertEqual(self.slot('reopen', ticket, proof=PROOF, run='other')['状态'], '失效')
                self.assertEqual(self.slot('reopen', PROOF, proof=PROOF)['状态'], '失效')
                self.assertEqual(self.slot('reopen', ticket, proof=PROOF)['状态'], '已释放')
                self.assertEqual(self.slot('settle', ticket)['状态'], '失效')

    def test_scopes_are_independent_and_no_raw_run_or_token_stored(self):
        run = 'synthetic-unique-runtime-label'
        ticket = self.slot('claim', run=run)['令牌']
        self.assertEqual(self.slot('claim', kind='抓取')['状态'], '获准')
        for team, key, status in ((TEAM.upper(), KEY.upper(), '占用'),
                                  (PROOF, KEY, '获准'), (TEAM, PROOF, '获准')):
            item = batch.local_slot(self.home, team, '上传', key, 'other', 'claim', now=5001)
            self.assertEqual(item['状态'], status)
        dbroot = self.home / '.workbuddy' / 'skill-state' / 'low-altitude-policy'
        for file in self.home.rglob('*'):
            if file.is_file():
                self.assertTrue(file.is_relative_to(dbroot))
                self.assertNotIn(run.encode(), file.read_bytes())
                self.assertNotIn(ticket.encode(), file.read_bytes())

    def test_invalid_keys_and_directory_redirect_rejected(self):
        for kind, key in (('其他', KEY), ('上传', 'not-a-digest')):
            with self.assertRaises(ValueError):
                batch.local_slot(self.home, TEAM, kind, key, 'worker', 'claim')
        with self.assertRaises(ValueError):
            self.slot('sending', kind='栏目')
        parent = self.home / '.workbuddy'
        parent.mkdir(exist_ok=True)
        other = self.home / 'unrelated'
        other.mkdir()
        try:
            (parent / 'skill-state').symlink_to(other, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('Directory symlinks are unavailable in this environment')
        with self.assertRaises(ValueError):
            self.slot('claim')
        self.assertEqual(list(other.iterdir()), [])


if __name__ == '__main__':
    if sys.argv[1:] == ['--child']:
        args = json.loads(sys.stdin.buffer.readline())
        print(json.dumps(batch.local_slot(Path(args[0]), *args[1:])))
    else:
        unittest.main()
