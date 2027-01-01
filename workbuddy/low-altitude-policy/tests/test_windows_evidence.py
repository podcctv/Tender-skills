"""Exercise evidence copying with synthetic file-handle timestamps and real temporary files."""
from contextlib import contextmanager, redirect_stdout
import hashlib
import io
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_attemptvault as vault
import test_evidencecare as care

b = vault.b


@contextmanager
def handle_drift(source, *, windows=True, change=None, unstable=False):
    """Alter fstat only for this source. Keep lstat and the bytes completely untouched."""
    fstat = os.fstat
    calls = []

    def changed(fd):
        info = fstat(fd)
        stamp = source.lstat()
        if not os.path.samestat(info, stamp):
            return info
        calls.append(fd)
        fields = {k: getattr(info, k) for k in dir(info) if k.startswith('st_')}
        fields['st_ctime_ns'] = stamp.st_ctime_ns + 1_000_000
        if unstable and len(calls) > 1:
            fields['st_ctime_ns'] += 1
        if change:
            fields[change] += 1
        return SimpleNamespace(**fields)

    # The source checkout loads modules using runpy. The packaged CLI uses its own globals.
    with patch.object(b, '_evidencecare_windows', windows), \
            patch.dict(b._evidencecare_copy.__globals__, _evidencecare_windows=windows), \
            patch.object(os, 'fstat', changed):
        yield calls


class WindowsEvidence(unittest.TestCase):
    def setUp(self):
        self.v = vault.AttemptVault()
        self.addCleanup(self.v.doCleanups)
        self.v.setUp()

    def test_new_attempt_pins_bytes_without_precreating_any_slot(self):
        v = self.v
        v.source.write_bytes(b'fresh response')
        attempt = dict(编号=v.key, 网址='https://example.org/listing', 证据=v.source.name,
                       方法='核验栏目', 原因='虚构记录', 结果='无新增', 下一步='补查正文')
        b.write(v.folder/'entry.json', dict(范围号=v.plan['范围号'], 记录=[attempt]))
        argv = ['batch.py', 'next', str(v.folder), '--record', 'entry.json']
        self.assertFalse(v.vault.exists())
        with patch.dict(os.environ, HOME=str(v.home), USERPROFILE=str(v.home)), \
                handle_drift(v.source) as calls, patch.object(sys, 'argv', argv), redirect_stdout(io.StringIO()):
            self.assertEqual(b.main(), 0)
        self.assertTrue(calls)
        entry, = b.read(v.journal)['尝试记录'][v.key]
        copy, = v.vault.rglob('原件.bin')
        self.assertEqual(copy.read_bytes(), b'fresh response')
        self.assertEqual(entry['摘要值'], hashlib.sha256(copy.read_bytes()).hexdigest())
        v.checks()

    def test_archive_keeps_unrecoverable_gap_and_reuses_exact_candidate(self):
        v = self.v
        missing = v.visit(b'lost')
        old = v.visit(b'previous')
        v.visit(b'current')
        v.prior()
        before = v.untouched()
        with handle_drift(v.source) as calls:
            first = v.cli()
        self.assertTrue(calls)
        self.assertEqual((first['新增保全数'], first['缺口数']), (1, 2))
        candidate = v.home/'previous.html'
        candidate.write_bytes(b'previous')
        with handle_drift(candidate) as calls:
            final = v.cli('--candidate', candidate)
        self.assertTrue(calls)
        self.assertEqual((final['新增保全数'], final['已保全数'], final['缺口数']), (1, 2, 1))
        self.assertEqual(final['缺口'][0]['记录号'], missing['记录号'])
        self.assertTrue(b._evidencecare_match(v.folder, old))
        self.assertEqual(v.cli('--preview')['缺口'], final['缺口'])
        self.assertEqual(v.cli('--candidate', candidate)['新增保全数'], 0)
        self.assertEqual(v.untouched(), before)

    def test_recover_quarantines_only_the_matching_candidate(self):
        fixture = care.Care()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        item = fixture.inspect()['明细'][0]['对象号']
        with handle_drift(fixture.src) as calls:
            receipt = fixture.recover(item)
        self.assertTrue(calls)
        self.assertFalse(fixture.body.exists())
        self.assertFalse(receipt['允许上传'])
        self.assertEqual((fixture.dst/receipt['文件名']).read_bytes(), fixture.raw)

    def source_and_slot(self):
        v = self.v
        raw = b'temporary original'
        v.source.write_bytes(raw)
        expected = hashlib.sha256(raw).hexdigest(), len(raw)
        slot = b._evidencecare_slot(v.folder, v.plan['范围号'], expected[0])
        return v.source, slot, expected

    def test_handle_identity_and_other_metadata_are_not_relaxed(self):
        source, slot, expected = self.source_and_slot()
        for change in ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns'):
            with self.subTest(change=change), handle_drift(source, change=change) as calls:
                self.assertRaises(ValueError, b._evidencecare_copy, slot, source, expected)
                self.assertTrue(calls)
                self.assertFalse(slot.exists())

    def test_windows_handle_ctime_cannot_change_during_copy(self):
        source, slot, expected = self.source_and_slot()
        with handle_drift(source, unstable=True) as calls:
            self.assertRaises(ValueError, b._evidencecare_copy, slot, source, expected)
        self.assertGreaterEqual(len(calls), 2)
        self.assertFalse(slot.exists())

    def test_non_windows_still_checks_ctime(self):
        source, slot, expected = self.source_and_slot()
        with handle_drift(source, windows=False) as calls:
            self.assertRaises(ValueError, b._evidencecare_copy, slot, source, expected)
        self.assertTrue(calls)
        self.assertFalse(slot.exists())

    def test_same_length_wrong_digest_never_published(self):
        source, slot, expected = self.source_and_slot()
        with handle_drift(source) as calls:
            self.assertRaises(ValueError, b._evidencecare_copy, slot, source, ('0'*64, expected[1]))
        self.assertTrue(calls)
        self.assertFalse(slot.exists())

    def test_real_wrong_file_handle_rejected_despite_identical_content(self):
        source, slot, expected = self.source_and_slot()
        other = self.v.home/'second.html'
        other.write_bytes(source.read_bytes())
        stamp = source.stat()
        os.utime(other, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertFalse(os.path.samestat(stamp, other.stat()))
        original_open = os.open

        def substitute(file, *args, **kwargs):
            return original_open(other if file == source else file, *args, **kwargs)

        with handle_drift(source), patch.object(os, 'open', substitute):
            self.assertRaises(ValueError, b._evidencecare_copy, slot, source, expected)
        self.assertFalse(slot.exists())
