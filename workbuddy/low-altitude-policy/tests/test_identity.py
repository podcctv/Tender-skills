"""Synthetic cases for cross-collector keys and offline version decisions."""
import hashlib
import importlib.util
from pathlib import Path
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
SPEC = importlib.util.spec_from_file_location('batch', SOURCE)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(发文地区='样例省/甲样市', 制发机关='甲样市人民政府',
                        本件文号='甲样政发〔2025〕8号', 标题='样例事项处理办法',
                        原文链接='https://example.gov.cn/a/notice.html')
        self.digest = hashlib.sha256(b'first fixture').hexdigest()
        self.changed = hashlib.sha256(b'next fixture').hexdigest()
        self.saved = dict(self.row, 摘要值=self.digest, ETag='"v1"')
        self.current = dict(self.row, 本轮实测=True)

    def key(self, **delta):
        return batch.policy_key({**self.row, **delta})

    def result(self, **delta):
        status, reason = batch.compare_source({**self.current, **delta}, self.saved)
        self.assertTrue(reason)
        return status

    def test_number_identity_is_independent_of_task_and_mirror(self):
        key = self.key()
        self.assertRegex(key, r'^[0-9a-f]{64}$')
        for variant in ('甲样政发 [2025] 008 号', '甲样政发（２０２５）第８号', '甲样政发【2025】8号'):
            self.assertEqual(self.key(本件文号=variant, 标题='镜像转载标题', 地区='其他县',
                                      原文链接='https://other.gov.cn/source.pdf', 版本号='local',
                                      范围号='other', 制发机关='甲样市 人民政府'), key)
        for field in (dict(发文地区='样例省/乙样市'), dict(制发机关='甲样市财政局'),
                      dict(本件文号='甲样政发〔2026〕8号'), dict(本件文号='甲样政发〔2025〕80号')):
            self.assertNotEqual(self.key(**field), key)
        self.assertEqual(self.key(本件文号='示例部门令第12号'), self.key(本件文号='示例部门令第１２ 号'))

    def test_no_number_needs_same_title_and_stable_link(self):
        key = self.key(本件文号=None)
        self.assertEqual(self.key(本件文号='无文号', 原文链接=self.row['原文链接']+'#p1'), key)
        self.assertEqual(self.key(本件文号=''), key)
        self.assertNotEqual(self.key(本件文号='', 标题='2026年度样例事项处理办法'), key)
        self.assertNotEqual(self.key(本件文号='', 原文链接='https://example.gov.cn/archive.html'), key)
        self.assertNotEqual(self.key(本件文号='', 原文链接='https://example.gov.cn/file?id=1'),
                            self.key(本件文号='', 原文链接='https://example.gov.cn/file?id=2'))

    def test_attachment_requires_canonical_ordinal_and_name(self):
        first = self.key(附件标识='附件１：申报表')
        self.assertEqual(first, self.key(附件标识='1.申报表', 附件号='A91'))
        self.assertEqual(first, self.key(附件标识='01|申报表', 附件号='other'))
        self.assertEqual(len({self.key(), first, self.key(附件标识='2.申报表'),
                              self.key(附件标识='1.操作指南')}), 4)
        with self.assertRaises(ValueError):
            self.key(附件号='A91')
        for local in ('A1', '附件8', '0.申报表', '1.待核', '1.A7', 8, False):
            with self.subTest(local=local), self.assertRaises(ValueError):
                self.key(附件标识=local)

    def test_bad_keys_and_sensitive_sources_are_not_used(self):
        for field in (dict(发文地区='未知'), dict(制发机关=None), dict(制发机关='待核实'),
                      dict(标题='待补'), dict(本件文号='文号未知'), dict(本件文号='第一号'),
                      dict(本件文号='甲样政发〔2025〕0号'), dict(本件文号='待查'), dict(本件文号='N/A')):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.key(**field)
        for link in ('https://example.gov.cn/', 'https://example.gov.cn/index.html',
                     'https://example.gov.cn.bad/a', 'https://badgov.cn/notice',
                     'https://user@example.gov.cn/a', 'https://example.gov.cn/a?token=fixture',
                     'https://example.gov.cn/a?access%5Ftoken=fixture',
                     'https://example.gov.cn/a#session=fixture', 'https://example.gov.cn/a?id=1%26secret=x',
                     'https://example.gov.cn/a?code=fixture', 'https://example.gov.cn/a?key=fixture', 'https://example.gov.cn/a?redirect=fixture'):
            with self.subTest(link=link), self.assertRaises(ValueError):
                self.key(原文链接=link)

    def test_stale_or_weak_signals_are_not_version_proof(self):
        for delta in ({}, dict(网页更新时间='2026-01-01'), dict(摘要值=self.digest),
                      dict(ETag='"v1"'), dict(HTTP状态=200, ETag='W/"v1"'),
                      dict(HTTP状态=200, ETag='v1'), dict(HTTP状态=304),
                      dict(HTTP状态=304, **{'If-None-Match': '"other"'}),
                      dict(HTTP状态=500, 源摘要=self.digest), dict(本轮实测='true', 源摘要=self.digest),
                      dict(本轮实测=False, HTTP状态=200, ETag='"v1"'),
                      dict(HTTP状态=200, ETag='"v1"', 原文链接='https://other.gov.cn/file.pdf')):
            with self.subTest(probe=delta):
                self.assertEqual(self.result(**delta), '待核变更')

    def test_content_digest_and_strong_etag(self):
        self.assertEqual(self.result(源摘要=self.digest.upper()), '复用')
        self.assertEqual(self.result(源摘要=self.changed), '补抓更新')
        self.assertEqual(self.result(HTTP状态=200, ETag='"v1"'), '复用')
        self.assertEqual(self.result(HTTP状态=200, ETag='"v2"'), '补抓更新')
        self.assertEqual(self.result(HTTP状态=200, ETag='"v2"', 源摘要=self.digest), '待核变更')
        self.assertEqual(self.result(HTTP状态=200, ETag='"v1"', 源摘要=self.changed), '待核变更')
        self.assertEqual(self.result(HTTP状态=200, ETag='"v1"', 源摘要='invalid'), '待核变更')

    def test_conditional_response_is_bound_to_stored_representation(self):
        probe = {'HTTP状态': 304, 'If-None-Match': '"v1"'}
        self.assertEqual(self.result(**probe), '复用')
        for delta in (dict(原文链接='https://example.gov.cn/b/notice.html'),
                      dict(制发机关='另一机关'), dict(附件标识='1.文件清单'),
                      dict(ETag='"v2"'), dict(源摘要=self.changed)):
            self.assertEqual(self.result(**probe, **delta), '待核变更')
        self.saved['ETag'] = 'W/"v1"'
        self.assertEqual(self.result(HTTP状态=304, **{'If-None-Match': 'W/"v1"'}), '待核变更')

    def test_unverified_stored_digest_does_not_suppress_review(self):
        self.saved['源摘要'] = self.changed
        self.assertEqual(self.result(源摘要=self.digest), '待核变更')
        self.saved['摘要值'] = None
        self.assertEqual(self.result(HTTP状态=200, ETag='"v1"'), '待核变更')


if __name__ == '__main__':
    unittest.main()
