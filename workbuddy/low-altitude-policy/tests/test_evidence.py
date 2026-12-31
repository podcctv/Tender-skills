"""Synthetic offline checks for batch evidence, no network or actual policy data."""
import hashlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
import zipfile


SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
SPEC = importlib.util.spec_from_file_location('batch', SOURCE)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / '示例 批次'
        (self.base / '证据').mkdir(parents=True)

    def save(self, name, raw):
        (self.base / name).write_bytes(raw)
        return batch.file_facts(self.base, name)

    def attachment(self, name, raw):
        return {**self.save(name, raw), '可读性': '可读', '完整性': '完整', '定位': '第2页第1行'}

    def test_hash_bytes_and_reject_change(self):
        raw = bytes(range(256)) * 8500
        facts = self.save('证据/样本.bin', raw)
        self.assertEqual(facts['大小'], len(raw))
        self.assertEqual(facts['摘要值'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(batch.file_facts(self.base, r'证据\样本.bin'), facts)
        row = {'原件路径': '原文.txt', **self.save('原文.txt', '示例正文'.encode())}
        self.assertFalse(batch.evidence_issues(self.base, row, '文件版本'))
        self.assertTrue(batch.evidence_issues(self.base, {**row, '大小': 0}, '文件版本'))
        (self.base / '原文.txt').write_bytes('示例改动'.encode())
        self.assertTrue(batch.evidence_issues(self.base, row, '文件版本'))
        (self.base / '原文.txt').unlink()
        self.assertTrue(batch.evidence_issues(self.base, row, '文件版本'))

    def test_no_cross_batch_read(self):
        sibling = self.base.parent / 'outside.txt'
        sibling.write_bytes(b'synthetic')
        for bad in ['', None, '证据', 'nul', '../outside.txt', '证据/../../outside.txt',
                    'x:stream', r'C:\outside.txt', r'..\outside.txt', r'\\server\path', str(sibling)]:
            with self.subTest(path=bad):
                with self.assertRaises(ValueError):
                    batch.file_facts(self.base, bad)
                self.assertTrue(batch.evidence_issues(self.base, {'证据': bad}, '检索'))

    def test_file_and_directory_symlinks_rejected(self):
        sample = self.base / '证据' / 'page.txt'
        sample.write_bytes(b'synthetic')
        try:
            (self.base / 'alias.txt').symlink_to(sample)
            (self.base / 'alias').symlink_to(sample.parent, target_is_directory=True)
        except OSError:
            self.skipTest('Symlink creation unavailable')
        for path in ('alias.txt', 'alias/page.txt'):
            with self.assertRaises(ValueError):
                batch.file_facts(self.base, path)

    def test_retrieval_only_requires_real_file(self):
        row = {'证据': '证据/page.json'}
        p = self.base / row['证据']
        p.write_bytes(b'{}')
        self.assertFalse(batch.evidence_issues(self.base, row, '检索'))
        p.write_bytes(b'')
        self.assertTrue(batch.evidence_issues(self.base, row, '检索'))

    def test_error_documents_blocked_even_when_hash_matches(self):
        for path, content in [
            ('bad.pdf', b'<html>data</html>'), ('partial.pdf', b'%PDF-1.7\n1 0 obj'),
            ('not.docx', b'not an office file'), ('denied.html', b'<title>403 Forbidden</title>'),
            ('broken.html', b'<html><head></head><body>  </body></html>'),
            ('signin.html', '<html><title>请先登录</title><body>返回</body></html>'.encode('gb18030')),
            ('bad.txt', b'   \n\t '), ('fake.xls', b'<html>denied</html>')]:
            with self.subTest(path=path):
                self.assertTrue(batch.evidence_issues(self.base, self.attachment(path, content), '附件'))

    def test_embedded_evidence_requires_location_and_separate_read_checks(self):
        doc = '<html><title>示例材料</title><body>正文及附表。请登录后申报。</body></html>'
        row = self.attachment('正文.html', doc.encode())
        row['角色'] = '内嵌表格'
        self.assertFalse(batch.evidence_issues(self.base, row, '附件'))
        for key in ('定位', '摘要值', '路径', '可读性', '完整性'):
            self.assertTrue(batch.evidence_issues(self.base, {**row, key: None}, '附件'))

    def test_container_is_never_extracted(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as z:
            z.writestr('sample.txt', 'fixture')
        row = self.attachment('sample.zip', stream.getvalue())
        self.assertFalse(batch.evidence_issues(self.base, row, '附件'))
        self.assertFalse((self.base / 'sample.txt').exists())


if __name__ == '__main__':
    unittest.main()
