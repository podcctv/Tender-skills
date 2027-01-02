"""Isolated acquisitions. No real requests and no WorkBuddy account required."""
import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch

from test_automation import batch as b
from test_transport122 import Response
import test_gov122 as tf
from test_discoverycheck import _discovery_pdf

class Acquire(unittest.TestCase):
    page='https://jtj.sx.gov.cn/col/x/info.html'
    mirror='https://www.sx.gov.cn/col/x/fallback.html'
    gateway=('https://jtj.sx.gov.cn/api-gateway/portal/document/download?'
             'fileUrl=%2Fuploads%2F2026%2Fabc123.pdf&fileName=policy.pdf')
    pdf=_discovery_pdf(['模拟低空经济扶持方案','实施范围'])
    title='<html><body><article>低空经济扶持方案全文，模拟发布机构与适用地区。</article>'
    html=title+'</body></html>'
    shell='<script>empty()</script>'
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        mock=patch('urllib.request.build_opener')
        self.send=mock.start().return_value.open
        self.addCleanup(mock.stop)
        self.send.side_effect=AssertionError('network unavailable')
        delay=patch('time.sleep')
        delay.start()
        self.addCleanup(delay.stop)
        self.i=0

    def request(self,*items,prior=(),runtime=False,run=True):
        self.i+=1
        self.dest=self.root/str(self.i)
        obj=dict(code='330600',year=2026,items=list(items))
        p=self.root/(str(self.i)+'.json')
        b.write(p,obj)
        self.arg=a=SimpleNamespace(input=p,action='plan',prior=prior,out=self.dest,live=True,
              node=runtime,core=runtime,chromium=runtime,
              source_host=sorted({urlsplit(u).netloc for r in items for u in r['urls']}))
        a.expect=b._acq_run(a)['核准摘要']
        a.action='run'
        if run:return self.execute()

    def execute(self):
        rep=b._acq_run(self.arg)
        self.events=b.read(self.dest/'attempts.json')
        self.queue=b.read(self.dest/'queue.json')
        self.assertEqual(b._acq_verify(self.dest)[0],rep)
        self.assertFalse(rep['总表已更改'] or rep['末页确认'] or rep['已核新增入库数'])
        return rep

    def answer(self,url=None,data=None,status=200,headers=()):
        data=self.html if data is None else data
        mime='application/pdf' if type(data)==bytes else 'text/html'
        return Response(url or self.page,data if type(data)==bytes else data.encode(),status,
                        [('Content-Type',mime),*headers])
    def item(self,**kwargs):
        row=dict(id='first',group='Q-B02',kind='详情',keyword='低空经济',urls=[self.page])
        row.update(kwargs)
        return row

    def gateway_row(self,**kwargs):
        return self.item(kind='网关核对',gateway=self.gateway,**kwargs)

    def anchor(self,url=None):
        return '<a href="'+(url or self.gateway).replace('&','&amp;')+'">原文 PDF</a>'

    def inspect(self,html=None,ccgp=False):
        src=self.root/'inspect.bin'
        src.write_bytes((html or tf.LocalAwardTableTests.html).encode())
        return b._acq_run(SimpleNamespace(action='inspect',input=src,sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
          page=tf.LocalAwardTableTests.url if ccgp else self.page,kind='政府采购' if ccgp else '详情',
          code='330600',keyword=None if ccgp else '低空经济'))

    def test_no_approval_no_network(self):
        self.request(self.item(),run=False)
        self.arg.expect='a'*64
        with self.assertRaises(ValueError):self.execute()
        self.arg.source_host=['www.sx.gov.cn']
        with self.assertRaises(ValueError):self.execute()
        with self.assertRaises(ValueError):self.request(self.item(urls=[self.page]*2))
        with self.assertRaises(ValueError):self.request(self.item(urls=[self.page+'?token=0']))
        self.assertFalse(self.dest.exists())
        self.send.assert_not_called()

    def test_partial_runtime_no_network(self):
        self.request(self.item(),run=False)
        self.arg.node=True
        with self.assertRaises(ValueError):self.execute()
        self.send.assert_not_called()

    def test_prior_and_tamper(self):
        self.send.side_effect=[self.answer()]
        rep=self.request(self.item())
        self.assertEqual(rep['已取得可读目标数'],1)
        d=self.dest
        self.assertEqual(self.request(self.item(),prior=[d])['已发起'],0)
        (d/'raw/001.bin').write_bytes(b'X')
        with self.assertRaises(ValueError):self.request(self.item(),prior=[d])
        self.assertEqual(self.send.call_count,1)

    def test_denied_then_different_site(self):
        self.send.side_effect=[self.answer(status=403),self.answer(self.mirror)]
        rep=self.request(self.item(urls=[self.page,self.page+'?page=2',self.mirror]),runtime=True)
        self.assertEqual([e['结果'] for e in self.events],['DENIED','HELD','PAGE'])
        self.assertEqual((rep['补查取得数'],rep['已发起']),(1,2))
        self.assertEqual(self.request(self.item(),prior=[self.dest])['已发起'],0)

    def test_429_across_prior(self):
        self.send.side_effect=[self.answer(status=429,headers=[('Retry-After','7056')])]
        self.request(self.item())
        until=self.events[0]['最早复查']
        self.assertGreaterEqual((b._board_deadline(until)-b._board_deadline(self.events[0]['读取时间'])).total_seconds(),7056)
        for _ in range(2):
            self.request(self.item(urls=[self.page+'?page=2']),prior=[self.dest])
            self.assertEqual(self.events[0]['结果'],'HELD')
        self.assertEqual(self.send.call_count,1)

    def test_challenge_never_browser(self):
        self.send.side_effect=[self.answer(data='<title>安全验证</title>'+self.shell)]
        self.request(self.item(),runtime=True)
        self.assertEqual(self.events[0]['结果'],'CHALLENGE')
        self.assertEqual(len(self.events),1)

    def test_redirect_no_follow(self):
        self.send.side_effect=[self.answer(status=301,headers=[('Location',self.mirror)])]
        self.request(self.item(),runtime=True)
        self.assertEqual(self.events[0]['结果'],'REDIRECT')
        self.assertEqual(self.send.call_count,1)

    def test_dynamic_without_runtime(self):
        self.send.side_effect=[self.answer(data=self.shell)]
        self.request(self.item())
        self.assertEqual(self.queue[0]['类别'],'DYNAMIC')

    def test_rendered_evidence(self):
        def render(url,d,**kwargs):
            self.assertEqual(kwargs['resources'],[self.page+'.json'])
            d.mkdir()
            body=self.html.encode()
            (d/'dom.txt').write_bytes(body)
            (d/'text.txt').write_bytes(body)
            (d/'response.bin').write_bytes(self.shell.encode())
            return dict(网页HTTP=200,异常='',成功=True,附件=[],待现场核=0,DOM摘要=hashlib.sha256(body).hexdigest(),响应摘要=hashlib.sha256(self.shell.encode()).hexdigest())
        self.send.side_effect=[self.answer(data=self.shell)]
        with patch.dict(b._acq_execute.__globals__,{'_browser_capture':render}):
            rep=self.request(self.item(resources=[self.page+'.json']),runtime=True)
        self.assertEqual((rep['补查取得数'],rep['已发起']),(1,2))
        self.assertEqual(self.events[1]['结果'],'PAGE')

    def test_browser_failed_asset(self):
        self.send.side_effect=[self.answer(data=self.shell)]
        with patch.dict(b._acq_execute.__globals__,{'_browser_capture':lambda *a,**kw:dict(
            网页HTTP=200,异常='ACCESS_429',成功=False)}):
            self.request(self.item(),runtime=True)
        self.assertEqual(self.events[1]['结果'],'LIMITED')
        self.assertTrue(self.events[1]['暂停同站'])

    def test_draft_not_a_policy(self):
        self.send.side_effect=[self.answer(data=self.title+'征求意见稿')]
        self.request(self.item())
        self.assertEqual(self.events[0]['结果'],'DRAFT')

    def test_same_origin_pdf(self):
        pdf=self.page+'.pdf'
        self.send.side_effect=[self.answer(data=self.title+self.anchor(pdf)),self.answer(pdf,self.pdf)]
        rep=self.request(self.item(kind='附件对照',sha256=hashlib.sha256(self.pdf).hexdigest()))
        self.assertEqual(rep['对照字节相符数'],1)
        self.assertEqual((self.dest/'raw/002.pdf').read_bytes(),self.pdf)

    def test_same_text_wrong_binary_stops(self):
        self.send.side_effect=[self.answer(data=self.pdf)]
        rep=self.request(dict(id='known',group='Q-B02',kind='PDF对照',sha256='a'*64,urls=[self.page,self.mirror]))
        self.assertEqual((self.queue[0]['类别'],rep['对照字节相符数']),('CHANGED',0))
        self.assertEqual(self.send.call_count,1)

    def test_false_pdf(self):
        self.send.side_effect=[self.answer(data=b'<html>text</html>')]
        self.request(dict(id='known',group='Q-B02',kind='PDF对照',sha256='a'*64,urls=[self.page]))
        self.assertEqual(self.events[0]['结果'],'FORMAT')

    def test_ccgp_old_bytes(self):
        rec=self.inspect(ccgp=True)
        self.assertEqual((rec['结果'],rec['项目编号'],rec['成交金额元']),('CLUE','XY-2025-001',348000))
        self.assertFalse(rec['已联网'] or rec['允许自动归档'])
        self.assertNotIn('不输出的标记',str(rec))
        self.send.assert_not_called()

    def test_gateway_observed_no_download(self):
        result=self.inspect(self.title+self.anchor())
        self.assertEqual(result['网关候选'],[self.gateway])
        self.send.assert_not_called()

    def test_gateway_attachment_is_not_a_release(self):
        self.send.side_effect=[self.answer(data=self.title+self.anchor()),self.answer(self.gateway,self.pdf)]
        rep=self.request(self.gateway_row())
        self.assertEqual((self.events[1]['结果'],rep['待核网关文件数']),('PDF_PENDING',1))
        self.assertEqual(self.send.call_args.args[0].full_url,self.gateway)
        self.assertEqual(self.send.call_count,2)

    def test_gateway_hidden_swapped_or_ambiguous(self):
        other=self.anchor(self.gateway.replace('policy','other'))
        for bad in ['<div hidden>'+self.anchor()+'</div>',other,self.anchor()+other,
                    '<base href="/new">'+self.anchor(),'<script>'+self.anchor()+'</script>']:
            self.send.side_effect=[self.answer(data=self.title+bad)]
            self.request(self.gateway_row())
            self.assertFalse(any(x['工具']=='公开下载网关' for x in self.events))
        self.assertEqual(self.send.call_count,5)

    def test_gateway_must_be_explicit(self):
        row=self.gateway_row()
        row['gateway']+='&admin=1'
        with self.assertRaises(ValueError):self.request(row)
        self.send.assert_not_called()

    def test_selftest(self):
        self.assertTrue(b._acq_run(SimpleNamespace(action='selftest'))['分流核对'])
        self.send.assert_not_called()
