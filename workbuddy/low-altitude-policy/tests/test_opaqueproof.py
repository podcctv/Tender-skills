"""One public, visible, site-specific download. Only in-memory HTTP responses."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import quote
from test_automation import batch as b
from test_transport122 import Response
from test_discoverycheck import _discovery_pdf


class PublishedAttachment(unittest.TestCase):
    page='https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/art/2026/art_2cb937c1c8d04dd2a49a7ea153e954ea.html'
    path='/api-gateway/jpaas-web-server/front/document/download'
    locator='ONLY_SYNTHETIC_37C%2Bsample%2Fnot-a-real-locator%3D%3D'
    title='绍兴市低空飞行突发事件应急预案'
    href=path+'?fileUrl='+locator+'&fileName='+quote('虚构测试（非真实样本）.pdf')
    url='https://jtj.sx.gov.cn'+href
    pdf=_discovery_pdf(['虚构样例','校验对照附件测试'])
    def setUp(self):
        td=TemporaryDirectory();self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve()
        transport=patch('urllib.request.build_opener')
        self.send=transport.start().return_value.open
        self.addCleanup(transport.stop)
        self.send.side_effect=AssertionError('no request expected')
        self.ref=self.root/'sample.pdf'
        self.ref.write_bytes(self.pdf)
        self.args=SimpleNamespace(action='compare',folder=self.root/'old',reference=self.ref,
                sha256=hashlib.sha256(self.pdf).hexdigest(),live=False,verify=False,expect=None,out=None)
        self.out=self.root/'readback'

    def anchor(self,url=None):
        return '<a href="'+(url or self.href).replace('&','&amp;')+'">测试附件.pdf</a>'

    def detail(self,fragment=None,page=None):
        page=page or self.page
        body=('<html><head><title>'+self.title+'</title></head><body><article><h1>'+self.title+
              '</h1>虚构测试，该页面仅用于附件核对。'+(self.anchor() if fragment is None else fragment)+'</article></body></html>').encode()
        obj=dict(code='330600',year=2026,items=[dict(id='v',group='Q-B02',kind='详情',urls=[page],keyword=self.title)])
        self.send.side_effect=[Response(page,body,200,[('Content-Type','text/html')])]
        args=SimpleNamespace(action='plan',input=self.root/'plan.json',source_host=['jtj.sx.gov.cn'],
                             prior=[],live=True,out=self.args.folder,node=None,core=None,chromium=None)
        b.write(args.input,obj)
        args.expect=b._acq_run(args)['核准摘要'];args.action='run'
        b._acq_run(args)
        self.send.reset_mock()
        self.send.side_effect=AssertionError('no request expected')

    def prepare(self):
        self.detail()
        self.plan=b._acq_run(self.args)
        self.send.assert_not_called()
        self.assertEqual('PREVIEW',self.plan['结果'])
        self.assertFalse(self.out.exists())
        self.assertIsNone(self.plan['对照字节相符'])
        self.args.live=True;self.args.expect=self.plan['预览号'];self.args.out=self.out

    def run_live(self,body=None,status=200,headers=(),url=None):
        self.send.side_effect=[Response(url or self.url,self.pdf if body is None else body,status,headers or [('Content-Type','application/pdf')])]
        got=b._acq_run(self.args)
        self.send.assert_called_once()
        req=self.send.call_args.args[0]
        self.assertEqual(self.url,req.full_url)
        self.assertEqual('GET',req.get_method())
        self.assertIsNone(req.data)
        self.assertFalse(set(k.lower() for k in req.headers).intersection(('cookie','authorization')))
        self.assertFalse(got['允许自动归档'] or got['总表已更改'])
        self.assertTrue(got['本次联网'])
        for blob in [json.dumps(got),*(p.read_text(encoding='utf8') for p in self.out.glob('*.json'))]:
            for token in ('ONLY_SYNTHETIC','fileUrl','private.example','fileName'):
                self.assertNotIn(token,blob)
        self.args.live=False;self.args.expect=None;self.args.verify=True
        second=b._acq_run(self.args)
        self.assertEqual(got,dict(second,本次联网=True))
        self.send.assert_called_once()
        return got

    def test_verified_match_get_once_and_no_reuse_after_change(self):
        self.prepare()
        got=self.run_live()
        self.assertTrue(got['对照字节相符'])
        self.assertEqual('MATCH',got['结果'])
        self.assertEqual(self.pdf,(self.out/'response.bin').read_bytes())
        (self.out/'response.bin').write_bytes(b'corrupt')
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.args.live=True;self.args.verify=False;self.args.expect=self.plan['预览号'];self.args.out=self.root/'repeat'
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.send.assert_called_once()
        self.assertFalse(self.args.out.exists())
        self.assertEqual(self.pdf,self.ref.read_bytes())
        b._acq_verify(self.args.folder)

    def test_changed_is_not_a_match(self):
        self.prepare()
        got=self.run_live(_discovery_pdf(['不同样本']))
        self.assertFalse(got['对照字节相符'])
        self.assertEqual('CHANGED',got['结果'])

    def test_redirect_never_follows(self):
        self.prepare()
        got=self.run_live(status=302,headers=[('Location','https://private.example/?fileUrl=hidden')])
        self.assertEqual('REDIRECT',got['结果'])
        self.assertFalse((self.out/'response.bin').exists())

    def test_refused_no_response_echo(self):
        self.prepare()
        got=self.run_live(b'ONLY_SYNTHETIC',403)
        self.assertEqual('DENIED',got['结果'])
        self.assertFalse((self.out/'response.bin').exists())

    def test_rate_limit_no_client_switch(self):
        self.prepare()
        got=self.run_live(status=429)
        self.assertEqual('LIMITED',got['结果'])

    def test_challenge_not_pdf(self):
        self.prepare()
        got=self.run_live(b'<title>captcha</title> ONLY_SYNTHETIC')
        self.assertEqual('CHALLENGE',got['结果'])
        self.assertFalse((self.out/'response.bin').exists())

    def test_cross_site_response_rejected(self):
        self.prepare()
        self.assertEqual('INVALID',self.run_live(url='https://private.example/'+self.href)['结果'])

    def test_recheck_on_approval(self):
        self.prepare()
        self.args.expect='a'*64
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.args.expect=self.plan['预览号']
        self.args.out=self.args.folder/'bad'
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.args.out=self.out
        self.ref.write_bytes(b'not a PDF')
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.ref.write_bytes(self.pdf)
        (self.args.folder/'raw'/'001.bin').write_bytes(b'changed')
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.send.assert_not_called()

    def test_utf8_filename_only_no_locator_rewrite(self):
        name='5. 示 范（原件）%20只读(1).pdf'
        source=self.href.split('&fileName=')[0].replace('%2B','+').replace('%2F','%2f').replace('%3D','=')+'&fileName='
        out=b._opaque_link(self.anchor(source+name).encode())
        self.assertEqual(out,'https://jtj.sx.gov.cn'+source+quote(name,safe='%()'))
        for bad in ('4. 测\n试.pdf','https://private.example/测试.pdf','测试&key=a.pdf',
                    '测试%2520嵌套.pdf','测试%3F参数.pdf','测试#参数.pdf','../../测试.pdf'):
            with self.assertRaises(ValueError):b._opaque_link(self.anchor(source+bad).encode())
        self.detail(self.anchor(self.href.split('&fileName=')[0]+'&fileName='+name))
        self.assertEqual(b._acq_run(self.args)['结果'],'PREVIEW')
        self.send.assert_not_called()

    def test_acceptance_requires_a_title_match(self):
        self.title='其他政策示例'
        self.detail()
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.send.assert_not_called()

    def test_reserved_marker_blocks_network(self):
        self.prepare()
        marker=self.root/('.compare-'+self.plan['详情封签']+'.once')
        marker.write_bytes(b'pending')
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.assertEqual(b'pending',marker.read_bytes())
        self.send.assert_not_called()

    def test_other_page_refused(self):
        self.detail(page=self.page.replace('2cb937c','aa12345'))
        with self.assertRaises(ValueError):b._acq_run(self.args)
        self.send.assert_not_called()

    def test_unpublished_and_ambiguous_forms(self):
        a=self.anchor()
        for fragment in [a+a,'<script>'+a+'</script>','<noscript>'+a+'</noscript>',
                '<aside hidden>'+a+'</aside>',a.replace('<a ','<a onclick="submit()" '),
                '<base href="https://private.example">'+a,a.replace('测试附件.pdf',''),
                a.replace('<a ','<a href="/other" '),a+'<a href="/x.pdf">其他</a>',
                a.replace('<a ','<a style="display:none" ')]:
            with self.subTest(fragment=fragment):
                with self.assertRaises(ValueError):b._opaque_link(fragment.encode())
        for url in ['http://jtj.sx.gov.cn'+self.href,'https://private.example'+self.href,
                    'https://jtj.sx.gov.cn@private.example'+self.href,'//jtj.sx.gov.cn'+self.href,
                    self.href+'#other',self.href+'&extra=1',self.href+'&fileName=x.pdf',
                    self.href.replace('.pdf','.html'),self.href.replace('.pdf','%0A.pdf'),
                    self.href.replace(self.path,'/document/download')]+[
                    self.href.replace(self.locator,x) for x in ['x','../uploads'+self.locator,
                    'https%3A%2F%2Fpublic.example.gov.cn%2Fabc.pdf','%2F%2F'+self.locator,
                    '%253A'+self.locator,self.locator+'%26user=1',self.locator+'%00']]:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):b._opaque_link(self.anchor(url).encode())
        self.assertEqual(self.url,b._opaque_link(self.anchor(self.url).encode()))
        with self.assertRaises(ValueError):b._real_gateway(self.url,self.page)
        with self.assertRaises(ValueError):b._real_get(self.url,self.root/'bad')
        self.send.assert_not_called()
