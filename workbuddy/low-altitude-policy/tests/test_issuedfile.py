"""Offline fixtures only. Every HTTPS call is intercepted before the first request."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from test_automation import batch as b
from test_discoverycheck import _discovery_pdf
from test_transport122 import Response


class CityIssuedFile(unittest.TestCase):
    site='https://jtj.sx.gov.cn'
    page=site+'/col/col1229265925/dkjjzcwj/art/2026/art_'+'a'*32+'.html'
    title='绍兴市支持低空经济高质量发展若干政策市级奖补政策实施细则'
    locator='FIXTURE_NEVER_LOG%2Boo%2fxyz%3D'
    path='/api-gateway/jpaas-web-server/front/document/download'
    gateway=path+'?fileUrl='+locator+'&fileName='
    href=gateway+quote('虚构样例.pdf')
    direct='/uploads/2026/notice.pdf'
    pdf=_discovery_pdf(['虚构文件样本','仅用于验证下载'])

    def setUp(self):
        td=TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dest=Path(td.name).resolve()/'response.bin'
        block=patch('urllib.request.build_opener')
        self.send=block.start().return_value.open
        self.addCleanup(block.stop)
        self.send.side_effect=AssertionError('Unexpected network request')

    def anchor(self,href=None):
        return '<a href="'+(href or self.href).replace('&','&amp;')+'">正式文件.pdf</a>'

    def detail(self,href=None,title=None,extra=''):
        title=title or self.title
        return ('<html><head><title>'+title+'</title></head><body><h1>'+title+'</h1>'
                '<p>信息来源：绍兴市交通运输局</p>'+extra+self.anchor(href)+'</body></html>').encode()

    def clean(self,note):
        for token in ['FIXTURE_NEVER_LOG','fileUrl','fileName','private.example','connector failure']:
            self.assertNotIn(token,json.dumps(note,ensure_ascii=False))

    def reject(self,raw=None,page=None,title=None):
        with self.assertRaises(ValueError) as err:
            b._issued_fetch(raw or self.detail(),page or self.page,title or self.title,self.dest)
        self.clean(str(err.exception))
        self.send.assert_not_called()
        self.assertFalse(self.dest.exists())

    def test_direct_or_gateway_preserves_original(self):
        for href in [self.href,self.direct,self.site+self.href,self.site+self.direct]:
            with self.subTest(href=href):
                self.assertEqual(self.site+href if href.startswith('/') else href,
                                 b._issued_link(self.detail(href),self.page,self.title))
        # HTML entities and quoted filename characters never rewrite locator octets.
        name='2. 虚构示例（试用）.pdf'
        raw=self.detail(self.gateway+name)
        self.assertEqual(self.site+self.gateway+quote(name),b._issued_link(raw,self.page,self.title))
        self.assertEqual(self.site+self.href,b._issued_link(
            self.detail().replace(b'h1',b'div'),self.page,self.title))
        same=self.detail().replace(b'h1',b'div').replace('正式文件.pdf'.encode(),self.title.encode())
        self.assertEqual(self.site+self.href,b._issued_link(same,self.page,self.title))
        self.reject(same.replace(b'<div>',b'<div hidden>'))
        self.send.assert_not_called()

    def test_foreign_inputs_and_bad_paths_never_open(self):
        for href in ['https://private.example'+self.href,'https://www.sx.gov.cn'+self.direct,
                     '//jtj.sx.gov.cn'+self.direct,'../notice.pdf','/private/n.pdf','/admin/n.pdf',
                     '/file/%2e%2e/n.pdf','/file%2Fn.pdf','/file/n.pdf?token=no','/file/n.pdf#test',
                     '/file/n.pdf?fileid=123',self.href+'&extra=1',self.href+'&fileUrl=x',
                     self.href.replace(self.locator,'https%3A%2F%2Fprivate.example%2Fa.pdf'),
                     self.href.replace(self.locator,'token_FIXTURE_NEVER_LOG'),
                     self.href.replace(self.path,'/document/download'),self.href.replace('.pdf','.doc'),
                     self.href.replace('.pdf','%2520.pdf'),self.href.replace('.pdf','%0A.pdf'),
                     self.href.replace('.pdf','%2f.pdf'),self.gateway+quote('附件1.pdf'),
                     self.gateway+quote('征求意见稿.pdf'),self.gateway+quote('内部资料.pdf')]:
            with self.subTest(href=href):self.reject(self.detail(href))
        for page in [self.page+'?id=123',self.page+'#x',self.page.replace('jtj.','www.'),
                     self.page.replace('https://','http://'),self.page.replace('dkjjzcwj','other'),
                     self.page.replace('a'*32,'a'*31),self.page.replace('2026','../2026')]:
            with self.subTest(page=page):self.reject(page=page)

    def test_visibility_identity_and_singular_attachment(self):
        raw=self.detail()
        self.reject(raw,title='绍兴市低空经济工作办法')
        for suffix in ['（意见稿）','（征求意见）','政策解读','清单','（上虞区）','（试行草案）','（内部）','（送审稿）']:
            t=self.title+suffix
            self.reject(self.detail(title=t),title=t)
        for marker in [self.anchor(),self.anchor(self.direct),'<iframe src="/a.pdf"></iframe>',
                       '<a href="/a.docx">附件</a>','<a hidden href="/other.pdf">另件</a>',
                       '<a href="/view" download>另件</a>','<base href="/">','<base target="_blank">',
                       '<h1>绍兴市低空飞行保障办法</h1>','<h2>'+self.title+'</h2>',
                       '联系人：示例','不予公开','来源：新昌县交通运输局','<meta http-equiv="refresh" content="0">']:
            with self.subTest(marker=marker):self.reject(self.detail(extra=marker))
        for href in [self.direct,self.href]:
            raw=self.detail(href)
            for item in [b'<a hidden ',b'<a class="d-none" ',b'<a style="display:none" ',
                         b'<a style="display:none" style="display:block" ',
                         b'<a onmouseover="x()" ',b'<a ping="/post" ',b'<a href="/x" ',
                         b'<a disabled ',b'<a aria-disabled="true" ',b'<a aria-hidden="true" ']:
                self.reject(raw.replace(b'<a ',item))
            self.reject(raw.replace(b'<h1>',b'<h1 hidden>'))
            self.reject(raw.replace('正式文件.pdf'.encode(),b''))

    def test_single_get_sealed_bytes_and_no_overwrite(self):
        for href in [self.href,self.direct]:
            self.send.reset_mock()
            self.send.side_effect=[Response(self.site+href,self.pdf,headers=[('Content-Type','application/pdf')])]
            dest=self.dest.with_name('direct.pdf') if href==self.direct else self.dest
            note=b._issued_fetch(self.detail(href),self.page,self.title,dest)
            req=self.send.call_args.args[0]
            self.assertEqual(('GET',self.site+href,None),(req.get_method(),req.full_url,req.data))
            self.assertFalse({'cookie','authorization','referer'}&{k.lower() for k in req.headers})
            self.assertEqual((200,'OK',len(self.pdf),hashlib.sha256(self.pdf).hexdigest()),
                             tuple(note[k] for k in ('HTTP','状态','响应字节','摘要')))
            self.assertEqual(self.pdf,dest.read_bytes())
            self.clean(note)
            with self.assertRaises(ValueError):b._issued_fetch(self.detail(href),self.page,self.title,dest)
            self.send.assert_called_once()

    def test_refused_truncated_challenge_cooling_or_redirect_do_not_write(self):
        url=self.site+self.href
        default=[('Content-Type','application/pdf')]
        for expected,code,body,headers in [
            ('REDIRECT',301,b'', [('Location','https://private.example/file.pdf?fileUrl=FIXTURE_NEVER_LOG')]),
            ('DENIED',403,b'FIXTURE_NEVER_LOG',default),('MISSING',404,b'',default),
            ('LIMITED',429,b'FIXTURE_NEVER_LOG',[('Retry-After','75')]),
            ('SERVER',503,b'FIXTURE_NEVER_LOG',[('Retry-After','FIXTURE_NEVER_LOG')]),
            ('CHALLENGE',200,b'<title>captcha</title>FIXTURE_NEVER_LOG',default),
            ('HELD',200,self.pdf,default+[('Retry-After','120')]),
            ('PARTIAL',206,self.pdf,default),('PARTIAL',200,self.pdf[:-7],default),
            ('PARTIAL',200,self.pdf,default+[('Content-Length',str(len(self.pdf)+7))]),
            ('LIMIT',200,self.pdf,default+[('Content-Length',str(33*1024**2))]),
            ('FORMAT',200,b'not a document',default),('FORMAT',200,self.pdf,[('Content-Type','text/html')]),
        ]:
            with self.subTest(expected=expected):
                self.send.reset_mock()
                self.send.side_effect=[Response(url,body,code,headers)]
                note=b._issued_fetch(self.detail(),self.page,self.title,self.dest)
                self.assertEqual((code,expected,0,''),tuple(note[k] for k in ('HTTP','状态','响应字节','摘要')))
                if code==429:self.assertEqual(note['Retry-After'],'75')
                if code==503:self.assertTrue(note['等待值异常'])
                self.clean(note)
                self.send.assert_called_once()
                self.assertFalse(self.dest.exists())

    def test_invalid_destination_no_request_and_storage_failure_no_replay(self):
        for path in [self.dest.parent/'none'/'response.bin',self.dest.parent/'CON.pdf',
                     self.dest.parent/'raw.bin:stream',self.dest.parent/'..'/'raw.pdf']:
            with self.assertRaises(ValueError):b._issued_fetch(self.detail(),self.page,self.title,path)
        self.send.assert_not_called()
        self.send.side_effect=[Response(self.site+self.href,self.pdf,headers=[('Content-Type','application/pdf')])]
        with patch('tempfile.mkstemp',side_effect=OSError('connector failure '+self.href)):
            got=b._issued_fetch(self.detail(),self.page,self.title,self.dest)
        self.assertEqual(('STORAGE',0,''),(got['状态'],got['响应字节'],got['摘要']))
        self.clean(got)
        self.send.assert_called_once()
        self.assertFalse(self.dest.exists())

    def test_redaction_of_transport_exceptions_and_mismatched_final_url(self):
        url=self.site+self.href
        response=Response(url,b'FIXTURE_NEVER_LOG',403,[('Retry-After','90')])
        for problem,status in [(URLError('connector failure '+url),'NETWORK'),
                (HTTPError(url,403,'connector failure '+url,response.headers,response),'DENIED'),
                (URLError(TimeoutError('connector failure '+url)),'TIMEOUT'),
                (Response('https://private.example/other.pdf',self.pdf),'INVALID')]:
            self.send.reset_mock()
            self.send.side_effect=[problem]
            note=b._issued_fetch(self.detail(),self.page,self.title,self.dest)
            self.assertEqual(note['状态'],status)
            self.clean(note)
            self.send.assert_called_once()
            self.assertFalse(self.dest.exists())
