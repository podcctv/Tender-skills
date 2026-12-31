"""Read-only synthetic legacy inventory tests."""
import csv
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
spec = importlib.util.spec_from_file_location('batch', SOURCE)
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)


class LegacyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/'evidence').mkdir()
        self.data = b'<html><body>Synthetic sample</body></html>'
        self.original = dict(版本号='V1',标题='示例办法',本地文件='evidence/file.html',
                             SHA256=hashlib.sha256(self.data).hexdigest(),字节=len(self.data))
        self.annex = dict(附件号='A1',版本号='V1',路径='evidence/file.html',
                          摘要值=self.original['SHA256'],定位='网页内嵌附件1')
        self.policy = dict(序号='P1',政策名称='示例办法',核验级别='A',证据='evidence/file.html',
                           施行日期='2024-04-02',有效期至='2025-01-31',要点与关联='附件1件')
        self.effect = dict(版本号='V1',状态='部分修改',施行='2024-04-02',届满='2025-01-31',
                           效力依据='执行期待核')
        self.write('示例政策清单_v2.csv', self.policy)
        self.write('原件清单.csv', self.original)
        self.write('附件资料库清单.csv',self.annex)
        self.write('政策有效性清单.csv', self.effect)

    def write(self, name, *rows):
        with (self.root/name).open('w',encoding='utf-8-sig',newline='') as f:
            out = csv.DictWriter(f, fieldnames=list(rows[0]))
            out.writeheader()
            out.writerows(rows)

    def review(self):
        def snapshot():
            return {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        before = snapshot()
        result = batch.legacy_review(self.root)
        self.assertEqual(before,snapshot())
        return result

    def test_shared_embedded_and_separate_files(self):
        (self.root/self.original['本地文件']).write_bytes(self.data)
        path = 'evidence/form.txt'
        (self.root/path).write_bytes(b'fixture')
        self.write('附件资料库清单.csv', self.annex,
                   dict(self.annex,附件号='A2',定位='独立附件',路径=path,摘要值=hashlib.sha256(b'fixture').hexdigest()))
        self.write('示例政策清单_v2.csv',dict(self.policy,要点与关联='附件2件'))
        result = self.review()
        self.assertEqual(result['原件']['本地核符行数'],1)
        self.assertEqual(result['附件']['本地核符行数'],2)
        self.assertEqual(result['合并']['本地核符独立摘要数'],2)
        self.assertEqual(result['附件']['登记形态'],{'网页内嵌':1,'独立件':1})
        self.assertFalse(result['疑点'])

    def test_missing_bytes_are_not_hash_matches(self):
        result = self.review()
        self.assertEqual(result['合并']['登记独立摘要数'],1)
        self.assertEqual(result['合并']['本地核符独立摘要数'],0)
        for part in ['原件','附件']:
            self.assertEqual(result[part]['本地缺件行数'],1)
            self.assertEqual(result[part]['错配行数'],0)
        self.assertIsNone(result['基准日'])

    def test_discrepancies_and_untrusted_paths(self):
        (self.root/self.original['本地文件']).write_bytes(self.data)
        self.write('原件清单.csv', dict(self.original,字节=999))
        self.write('附件资料库清单.csv',dict(self.annex,摘要值='0'*64),
                   dict(self.annex,附件号='A2',路径='evidence/../unknown.txt'))
        result = self.review()
        self.assertEqual(result['原件']['错配行数'],1)
        self.assertEqual(result['附件']['错配行数'],1)
        self.assertEqual(result['附件']['未核行数'],1)
        self.assertIn('同路径登记不同摘要',result['疑点'])
        self.assertIn('清单附件数与登记不一致',result['疑点'])

    def test_periods_checked_only_against_known_reference_date(self):
        report = self.root/'示例_v2.md'
        report.write_text('基准日 2025-01-31',encoding='utf-8')
        self.assertFalse(self.review()['疑点'])
        report.write_text('基准日 2025-02-01',encoding='utf-8')
        self.write('政策有效性清单.csv',dict(self.effect,效力依据='征求意见稿拟废止'))
        result = self.review()
        self.assertIn('征求稿或拟废止需追正式文件',result['疑点'])
        self.assertTrue(any('届满日已过' in k for k in result['疑点']))
        self.assertEqual(result['效力状态'],{'部分修改':1})

    def test_multiple_catalogs_rejected(self):
        self.write('另批_v2.csv',self.policy)
        with self.assertRaises(ValueError):
            self.review()

    def test_compare_status_after_path_join(self):
        self.write('示例政策清单_v2.csv',dict(self.policy,序号='P9',效力状态='现行有效'))
        self.write('政策有效性清单.csv',dict(self.effect,状态='已废止'))
        self.assertEqual(self.review()['疑点']['两表效力状态矛盾'],['P9'])


if __name__ == '__main__':
    unittest.main()
