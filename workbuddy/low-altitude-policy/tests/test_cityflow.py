"""Synthetic Shaoxing trial. Real CLI, disposable single-writer CSV and separate local drive."""
import hashlib
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import test_cycle
from test_discoverycheck import _discovery_pdf
from test_transport122 import Response

b = test_cycle.b


class CityFlow(unittest.TestCase):
    cmd = test_cycle.Cycle.cmd
    start = test_cycle.Cycle.start
    origin = 'https://jtj.sx.gov.cn'
    entry = origin+'/col/col1229265925/dkjjzcwj/index.html'
    page = origin+'/col/col1229265925/dkjjzcwj/art/2024/art_00000000000000000000000000000901.html'
    agency = '绍兴市人民政府办公室'
    number = '绍政办发〔2024〕901号'
    title = agency+'关于低空飞行安全保障第901项工作的实施意见'
    gateway = '/api-gateway/portal/document/download?fileUrl=https%3A%2F%2Fwww.sx.gov.cn%2Fuploads%2F2024%2Fabc123.pdf&fileName=policy.pdf'
    args = ('--new-limit','1','--source-host','jtj.sx.gov.cn','--backlog','0',
            '--group','S0001','--max-attempts','1')

    def setUp(self):
        event = b._board_event
        def draft(*args, **kwargs):
            if kwargs.get('类型') == '草稿':
                kwargs['地区'] = '浙江省/绍兴市'
            return event(*args, **kwargs)
        # Only change the synthetic draft entered by the owner fixture, before approval.
        with patch.object(b, '_board_event', draft):
            test_cycle.Cycle.setUp(self)
        network = patch('urllib.request.build_opener')
        self.get = network.start().return_value.open
        self.addCleanup(network.stop)
        self.get.side_effect = AssertionError('unexpected HTTP request')
        self.assertEqual(self.c.board('show')['最新任务'][0]['地区'], '浙江省/绍兴市')
        self.start(*self.args)
        self.ticket = self.cmd('take')
        self.assertTrue(self.ticket['允许采集'])
        self.pages = [self.agency+self.number+self.title+'为促进低空经济高质量发展，现制定以下措施。第一条，健全安全管理制度。',
                      '第二条，做好低空飞行保障，统筹管理无人机起降设施。本意见自2024年5月1日起施行。'+self.agency+'2024年4月1日']
        self.pdf = _discovery_pdf(self.pages)
        self.listing = ('<html><body><ul><li><a href="/col/col1229265925/dkjjzcwj/art/2024/art_00000000000000000000000000000900.html">上虞区低空经济方案</a></li>'
                        f'<li><a href="/col/col1229265925/dkjjzcwj/art/2024/art_00000000000000000000000000000901.html">{self.title}</a><span>2024-04-08</span></li>'
                        '</ul></body></html>')
        self.detail = (f'<html><head><title>{self.title}</title></head><body><h1>{self.title}</h1>'
                       f'<p>发布机构：{self.agency}</p><p>文号：{self.number}</p><p>发布日期：2024-04-08</p>'
                       '<p>有效性：现行有效</p><p>施行日期：2024-05-01</p>'
                       '<a href="/main901.pdf">文件原文</a></body></html>')

    def serve(self, *, gateway=False, status=200, body=None):
        rel = self.gateway if gateway else '/main901.pdf'
        detail = self.detail.replace('/main901.pdf', rel.replace('&', '&amp;'))
        self.urls = [self.entry, self.page, self.origin+rel]
        data = [self.listing.encode(), detail.encode(), self.pdf if body is None else body]
        def send(req, *args, **kwargs):
            index = self.get.call_count-1
            self.assertLess(index, 3)
            self.assertEqual((req.get_method(),req.full_url), ('GET',self.urls[index]))
            raw = data[index]
            mime = 'application/pdf' if index == 2 else 'text/html; charset=utf-8'
            return Response(req.full_url,raw,status if index == 2 else 200,
                            [('Content-Type', mime),('Content-Length', str(len(raw)))])
        self.get.side_effect = send

    def scout(self, *args, reject=False):
        return self.cmd('scout','--run',self.f.run,'--live','--entry',self.entry,*args,reject=reject)

    def qualify(self, *args, reject=False):
        def extract(folder, rel, sha, tool):
            self.assertEqual((Path(folder)/rel).read_bytes(),self.pdf)
            self.assertEqual(hashlib.sha256(self.pdf).hexdigest(),sha)
            return self.pages[:]
        with patch.dict(b._city_run.__globals__,_pdfproof_extract=extract):
            return self.cmd('qualify','--run',self.f.run,'--pdftotext',self.c.root/'pdftotext',
                            *args,reject=reject)

    def complete(self, gateway=False):
        initial = (self.folder/'results.json').read_bytes()
        self.serve(gateway=gateway)
        result = self.scout(*(['--allow-gateway'] if gateway else []))
        self.assertTrue(result['已取得原件'],result)
        self.assertEqual(self.get.call_count,3)
        preview = self.qualify()
        self.assertTrue(preview.get('核验号'),preview)
        self.assertFalse(preview.get('新件输入'))
        self.h.no_ticket()
        final = self.qualify('--confirm-public','--expect',preview['核验号'])
        self.assertTrue(final.get('新件输入'),final)
        outcome = self.cmd('record','--record',final['尝试输入'],'--discovery',final['新件输入'])
        self.assertEqual(outcome['新件状态'],'已核待归档',outcome)
        self.assertTrue(outcome['已登记'] and outcome['已释放'])
        self.assertFalse(outcome['允许上传'])
        self.assertEqual(self.cmd('closure')['净新增入库数'],0)
        self.batch.roundtrip(outcome['新件版本'])
        for _ in range(2):
            done = self.cmd('closure')
            self.assertEqual(done['净新增入库数'],1,done)
            self.assertEqual(done['状态统计'],{'闭环新增':1})
        self.assertEqual(self.c.board('show')['当前原件索引数'],1)
        self.assertEqual(len(self.f.remote),1)
        self.assertIn('/国家/浙江省/绍兴市/'+self.title+'/',self.f.remote[0]['远端路径'])
        self.assertEqual(list(self.batch.drive.values()),[self.pdf])
        self.assertEqual(self.get.call_count,3)
        self.assertEqual((self.folder/'results.json').read_bytes(),initial)

    def test_direct(self):
        # Real callers invoke scout and its lease confirmation seconds after take.
        with patch('time.time',return_value=time.time()+5):
            self.complete()

    def test_gateway(self):
        self.complete(gateway=True)

    def failed_visit(self, result, count):
        self.assertFalse(result['已取得原件'], result)
        self.assertTrue(result.get('代码') and result.get('尝试输入'), result)
        self.assertFalse(result.get('新件输入') or result.get('允许上传'))
        saved = self.cmd('record','--record',result['尝试输入'])
        self.assertTrue(saved['已登记'] and saved['已释放'],saved)
        self.assertEqual(self.get.call_count,count)
        report = self.cmd('closure')
        self.assertEqual((report['净新增入库数'],report['尝试数']),(0,1))
        self.h.no_ticket()

    def test_gateway_requires_explicit_approval(self):
        self.serve(gateway=True)
        self.failed_visit(self.scout(),2)

    def test_missing_number_never_downloads(self):
        self.detail = self.detail.replace('文号：','相关文号：')
        self.serve()
        self.failed_visit(self.scout(),2)

    def test_no_qualifying_candidate_never_downloads(self):
        self.listing = self.listing.replace(self.title,self.title+'（征求意见稿）')
        self.serve()
        self.failed_visit(self.scout(),1)

    def test_mismatched_listing_detail_never_downloads(self):
        self.detail = self.detail.replace(self.title,self.title.replace('901','902'))
        self.serve()
        self.failed_visit(self.scout(),2)

    def test_denied_pdf_is_one_observation(self):
        self.serve(status=403,body=b'access denied')
        self.failed_visit(self.scout(),3)

    def test_html_200_is_not_pdf(self):
        self.serve(body=b'<html>Login</html>')
        self.failed_visit(self.scout(),3)

    def test_outside_approved_host_and_incomplete_snapshot(self):
        self.cmd('scout','--run',self.f.run,'--live','--entry',self.entry.replace('jtj.','www.'),reject=True)
        self.cmd('scout','--run',self.f.run,'--live','--entry',self.entry,snapshot={'目录完整':False},reject=True)
        self.cmd('scout','--run','f'*32,'--live','--entry',self.entry,reject=True)
        self.cmd('scout','--run',self.f.run,'--entry',self.entry,reject=True)
        self.get.assert_not_called()
        self.h.no_ticket()

    def test_wrong_confirmation_does_not_grant_archive(self):
        self.serve()
        self.assertTrue(self.scout()['已取得原件'])
        preview = self.qualify()
        self.assertTrue(preview.get('核验号'),preview)
        self.qualify('--confirm-public','--expect','0'*64,reject=True)
        self.h.no_ticket()
        self.assertEqual(self.get.call_count,3)

    def test_pdf_number_differs_from_detail(self):
        self.pages[0] = self.pages[0].replace(self.number,'绍政办发〔2024〕902号')
        self.pdf = _discovery_pdf(self.pages)
        self.serve()
        self.assertTrue(self.scout()['已取得原件'])
        preview = self.qualify()
        self.assertFalse(preview.get('核验号') or preview.get('新件输入'),preview)
        self.assertEqual(self.get.call_count,3)
        self.h.no_ticket()

    def test_edit_after_confirmation_cannot_archive(self):
        self.serve()
        self.assertTrue(self.scout()['已取得原件'])
        preview = self.qualify()
        final = self.qualify('--confirm-public','--expect',preview['核验号'])
        path = self.folder/final['新件输入']
        packet = b.read(path)
        packet['逐页文本'][-1] += '追加未经核实的其他文字。'
        path.unlink()
        b.write(path,packet)
        result = self.cmd('record','--record',final['尝试输入'],'--discovery',final['新件输入'])
        self.assertEqual(result['新件状态'],'隔离',result)
        self.assertEqual(self.cmd('closure')['净新增入库数'],0)
        self.h.no_ticket()

    def test_dynamic_render_provenance_and_replay_lock(self):
        rendered = self.listing.encode()
        self.listing = '<html><body><ul id="items"></ul><script>ajaxpage()</script></body></html>'
        self.serve()
        calls = []
        def capture(url, out, *, hosts, node, playwright, chromium):
            self.assertEqual((url,hosts),(self.entry,['jtj.sx.gov.cn']))
            calls.append(url)
            out.mkdir()
            (out/'dom.txt').write_bytes(rendered)
            return dict(网页HTTP=200,成功=True,可见条目=[{'链接':self.page,'标题':self.title}],DOM摘要=hashlib.sha256(rendered).hexdigest())
        with patch.dict(b._city_run.__globals__,_browser_capture=capture):
            result = self.scout('--node','local-node','--core','local-core','--chromium','local-chromium')
            self.assertTrue(result['已取得原件'],result)
            self.assertFalse(result['末页确认'])
            self.scout(reject=True)
        self.assertEqual(calls,[self.entry])
        self.assertEqual(self.get.call_count,3)
        self.h.no_ticket()

    def test_unconfirmed_must_not_accept_review(self):
        self.serve()
        self.assertTrue(self.scout()['已取得原件'])
        preview = self.qualify()
        self.assertFalse(preview.get('新件输入'))
        self.assertFalse(preview.get('允许上传'))
        self.assertEqual(self.cmd('closure')['状态统计'],{'已取待核':1})
        self.assertEqual(self.get.call_count,3)
        self.h.no_ticket()

    def test_gateway_nested_relative_path_never_weakens_board_privacy(self):
        self.gateway = self.gateway.replace('https%3A%2F%2Fwww.sx.gov.cn','')
        self.serve(gateway=True)
        result = self.scout('--allow-gateway')
        self.assertEqual(result['代码'],'CITY_GATEWAY_PRIVATE')
        self.failed_visit(result,2)
