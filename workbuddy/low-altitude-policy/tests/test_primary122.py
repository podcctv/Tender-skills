"""Real cycle CLI and PDF validation against a mock public transport and a private test table."""
import hashlib
import unittest
from unittest.mock import patch

import test_newdoc
from test_discoverycheck import _discovery_example
from test_transport122 import Response

b = test_newdoc.b


class PrimaryDownload(unittest.TestCase):
    cmd = test_newdoc.NewPolicy.cmd
    start = test_newdoc.NewPolicy.start
    args = test_newdoc.NewPolicy.args

    def setUp(self):
        test_newdoc.NewPolicy.setUp(self)
        intercept = patch('urllib.request.build_opener')
        self.get = intercept.start().return_value.open
        self.addCleanup(intercept.stop)
        self.get.side_effect = AssertionError('unexpected HTTP request')
        self.start(*self.args)
        self.ticket = self.cmd('take')
        self.assertTrue(self.ticket['允许采集'])
        job = self.c.board('show')['最新任务'][0]
        self.item, self.review, _ = _discovery_example(self.folder, job)
        self.item.update(编号=self.ticket['编号'], 子任务号=self.ticket['子任务号'])
        pdf = self.folder/self.review['原件路径']
        self.pdf = pdf.read_bytes()
        pdf.unlink()  # The mocked HTTP response must be the only source of the PDF.
        self.detail = self.folder/self.review['详情路径']
        self.info = {k:self.review[k] for k in ('标题','本件文号','制发机关','发文地区','原文链接','详情链接')}
        self.info['采集号'] = self.ticket['采集号']
        self.candidate = 'logs/candidate.json'
        b.write(self.folder/self.candidate, self.info)
        self.path = self.folder/'evidence'/('fetch-'+self.ticket['采集号'])

    def reply(self, body=None, code=200, content='application/pdf'):
        if body is None:
            body = self.pdf
        self.get.side_effect = [Response(self.info['原文链接'], body, code,
                                         [('Content-Type',content), ('Content-Length',str(len(body)))])]

    def fetch(self, *, candidate=None, reject=False):
        return self.cmd('lookup', '--candidate', candidate or self.candidate, '--fetch-pdf',
                        '--detail', self.review['详情路径'], '--detail-sha256', self.review['详情摘要'],
                        reject=reject)

    def record(self, receipt, reject=False):
        self.review.update({k:receipt[k] for k in ('原件路径','摘要值','大小')})
        b.write(self.folder/'logs/visit.json', dict(范围号=self.ticket['范围号'],
                采集号=self.ticket['采集号'], 记录=[self.item]))
        b.write(self.folder/'logs/review.json', self.review)
        return self.cmd('record', '--record','logs/visit.json', '--discovery','logs/review.json', reject=reject)

    def test_download_then_discover_then_archive(self):
        before = (self.folder/'results.json').read_bytes()
        self.assertTrue(self.cmd('lookup','--candidate',self.candidate)['可核对主件'])
        self.get.assert_not_called()
        self.reply()
        receipt = self.fetch()
        self.assertTrue(receipt['已发起下载'] and receipt['已取得原件'])
        for key in ('可核对主件','允许上传','已登记','已释放'):
            self.assertFalse(receipt[key])
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.args[0].full_url, self.info['原文链接'])
        self.assertEqual(self.folder/receipt['下载凭据'], self.path/'结果.json')
        self.assertEqual(self.folder/receipt['原件路径'], self.path/'main.pdf')
        self.assertEqual(receipt['下载核对']['状态'], 'OK')
        self.assertEqual(receipt['摘要值'], self.review['摘要值'])
        self.assertEqual(receipt['大小'], len(self.pdf))
        self.assertEqual((self.path/'response.bin').read_bytes(), self.pdf)
        self.assertEqual((self.path/'main.pdf').read_bytes(), self.pdf)
        self.assertEqual(b.read(self.path/'请求.json')['详情摘要'], self.review['详情摘要'])
        self.assertEqual(b.read(self.path/'结果.json')['下载核对'], receipt['下载核对'])
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)
        outcome = self.record(receipt)
        self.assertEqual(outcome['新件状态'], '已核待归档')
        self.assertTrue(outcome['已登记'] and outcome['已释放'])
        self.assertFalse(outcome['允许上传'])
        step = self.cmd('next')
        self.assertEqual((step['动作'],step['下一件']), ('归档',outcome['新件版本']))
        self.batch.roundtrip(outcome['新件版本'])
        self.assertEqual(self.cmd('report')['新件已复验'], 1)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 1)
        self.assertEqual((self.folder/'results.json').read_bytes(), before)
        self.get.assert_called_once()

    def test_missing_or_mismatched_detail_proof_prevents_get(self):
        lookup = ('lookup','--candidate',self.candidate,'--fetch-pdf')
        detail = ('--detail',self.review['详情路径'])
        sha = ('--detail-sha256',self.review['详情摘要'])
        for args in ((), detail, sha, (*detail,'--detail-sha256','0'*64),
                     ('--detail','evidence/missing.html',*sha)):
            with self.subTest(args=args):
                self.cmd(*lookup,*args,reject=True)
        self.detail.write_bytes(self.detail.read_bytes()+b' ')
        self.fetch(reject=True)
        self.get.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_wrong_detail_even_with_correct_hash_prevents_get(self):
        text = self.detail.read_text(encoding='utf8')
        for label, altered in (
                ('other notice', text.replace(self.info['本件文号'], '其他文件')),
                ('other title', text.replace(self.info['标题'], '其他标题')),
                ('hidden title', text.replace('<h1>', '<h1 hidden>')),
                ('other PDF', text.replace('/main901.pdf', '/other.pdf')),
                ('competing PDF', text.replace('</body>', '<a href="/second.pdf">其他原件</a></body>')),
                ('restricted page', text.replace('<body>', '<body>请完成验证'))):
            with self.subTest(label=label):
                raw = altered.encode()
                self.detail.write_bytes(raw)
                self.review['详情摘要'] = hashlib.sha256(raw).hexdigest()
                self.fetch(reject=True)
        self.get.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_unapproved_candidate_or_inventory_hit_prevents_get(self):
        for n, patch_info in enumerate((dict(采集号='0'*32), dict(原文链接='https://other.gov.cn/main901.pdf'),
                                        dict(详情链接='https://other.gov.cn/notice901.html'))):
            candidate = f'logs/rejected{n}.json'
            b.write(self.folder/candidate, dict(self.info, **patch_info))
            self.fetch(candidate=candidate, reject=True)
        same = dict(采集号=self.ticket['采集号'], 标题='演示归档办法', 本件文号='样例〔2024〕2号',
                    制发机关='演示机关', 发文地区='示例省/演示市',
                    详情链接='https://example.gov.cn/detail.html', 原文链接='https://example.gov.cn/demo.pdf')
        b.write(self.folder/'logs/local.json', same)
        local = self.fetch(candidate='logs/local.json')
        self.assertFalse(local['可核对主件'] or local['已取得原件'])
        self.get.assert_not_called()
        self.assertFalse(self.path.exists())

    def check_locked(self, first):
        saved = {p.name:p.read_bytes() for p in self.path.iterdir()}
        self.fetch(reject=True)
        again = self.cmd('lookup','--candidate',self.candidate)
        self.assertFalse(again['可核对主件'] or again['允许上传'])
        self.assertIn('已有取数记录', again['状态'])
        self.assertEqual(b.read(self.folder/first['下载凭据'])['下载核对'], first['下载核对'])
        self.assertEqual(saved, {p.name:p.read_bytes() for p in self.path.iterdir()})
        self.get.assert_called_once()
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_download_success_spends_only_get_for_ticket(self):
        self.reply()
        result = self.fetch()
        self.assertTrue(result['已取得原件'])
        self.check_locked(result)

    def test_denied_spends_only_get_and_cannot_be_replaced_by_local_pdf(self):
        self.reply(b'access denied', 403, 'text/plain')
        result = self.fetch()
        self.assertEqual(result['下载核对']['状态'], 'DENIED')
        self.assertFalse(result['已取得原件'] or result['允许上传'])
        self.assertFalse((self.path/'main.pdf').exists())
        self.check_locked(result)
        (self.folder/self.review['原件路径']).write_bytes(self.pdf)
        outcome = self.record(self.review)
        self.assertEqual(outcome['新件状态'], '隔离')
        self.assertFalse(outcome['允许上传'])

    def test_html_disguised_as_pdf_does_not_grant_retry(self):
        self.reply(b'<html>Login</html>')
        result = self.fetch()
        self.assertTrue(result['已发起下载'])
        self.assertFalse(result['已取得原件'] or result['允许上传'])
        self.assertFalse((self.path/'main.pdf').exists())
        self.check_locked(result)

    def test_removed_receipt_disallows_discovery(self):
        self.reply()
        receipt = self.fetch()
        (self.path/'结果.json').unlink()
        outcome = self.record(receipt)
        self.assertEqual(outcome['新件状态'], '隔离')
        self.assertFalse(outcome['允许上传'])
        self.get.assert_called_once()

    def test_substituted_pdf_path_disallows_discovery(self):
        self.reply()
        self.fetch()
        # Identical bytes at a different path must not pass for the downloaded file.
        (self.folder/self.review['原件路径']).write_bytes(self.pdf)
        outcome = self.record(self.review)
        self.assertEqual(outcome['新件状态'], '隔离')
        self.assertFalse(outcome['允许上传'])
        self.get.assert_called_once()

    def test_changed_detail_with_new_digest_invalidates_prior_download(self):
        self.reply()
        receipt = self.fetch()
        changed = self.detail.read_bytes()+b' '
        self.detail.write_bytes(changed)
        self.review['详情摘要'] = hashlib.sha256(changed).hexdigest()
        outcome = self.record(receipt)
        self.assertEqual(outcome['新件状态'], '隔离')
        self.assertFalse(outcome['允许上传'])
        self.get.assert_called_once()

    def test_response_changed_after_record_blocks_archive(self):
        self.reply()
        outcome = self.record(self.fetch())
        self.assertEqual(outcome['新件状态'], '已核待归档')
        (self.path/'response.bin').write_bytes(self.pdf+b' ')
        self.assertEqual(self.cmd('next')['本批隔离数'], 1)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)
        self.get.assert_called_once()

    def test_missing_directory_neither_reopens_ticket_nor_allows_substitution(self):
        self.reply()
        self.fetch()
        self.path.rename(self.folder/'quarantined')
        self.fetch(reject=True)
        again = self.cmd('lookup','--candidate',self.candidate)
        self.assertFalse(again['可核对主件'] or again['允许上传'])
        self.assertFalse(self.path.exists())
        (self.folder/self.review['原件路径']).write_bytes(self.pdf)
        outcome = self.record(self.review)
        self.assertEqual(outcome['新件状态'], '隔离')
        self.assertFalse(outcome['允许上传'])
        self.get.assert_called_once()

    def test_modified_receipt_invalidates_download_despite_matching_pdf(self):
        self.reply()
        receipt = self.fetch()
        path = self.folder/receipt['下载凭据']
        proof = b.read(path)
        proof['允许上传'] = True
        path.unlink()
        b.write(path, proof)
        outcome = self.record(receipt)
        self.assertEqual(outcome['新件状态'], '隔离')
        self.assertFalse(outcome['允许上传'])
        self.get.assert_called_once()
