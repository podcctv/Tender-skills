"""Scoped one-shot public reads. No network, real credentials or shared files."""
from email.message import Message
import hashlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
from urllib.parse import quote

import test_automation as auto
b=auto.batch


class Response(io.BytesIO):
    def __init__(self,url,body=b'<html>sample</html>',code=200,headers=()):
        super().__init__(body)
        self.url=url
        self.code=code
        self.headers=Message()
        for k,v in headers:self.headers[k]=v
    def geturl(self):return self.url
    def getcode(self):return self.code


class RealTransportTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name).resolve()
        self.path=self.root/'new.bin'
        self.url='https://www.sx.gov.cn/col/col1229/index.html'
        intercept=patch('urllib.request.build_opener')
        self.opener=intercept.start();self.addCleanup(intercept.stop)
        self.send=self.opener.return_value.open
        self.send.side_effect=AssertionError('unexpected request')

    def get(self,body=b'ok',code=200,headers=(),url=None):
        self.send.side_effect=[Response(url or self.url,body,code,headers)]
        return b._real_get(self.url,self.path)

    gateway='https://jtj.sx.gov.cn/api-gateway/portal/document/download?fileUrl='
    page='https://jtj.sx.gov.cn/col/abc/index.html'

    def test_gateway_outer_get_only_after_explicit_page_context(self):
        for idx,target in enumerate(('/uploads/2026/abc123.pdf',
                    'https://www.sx.gov.cn/full/abc.pdf',
                    'https://zjjcmspublic.oss-cn-hangzhou-zwynet-d01-a.internet.cloud.zj.gov.cn/jcms_files/2026/abc.pdf')):
            part=quote(target,safe='')
            name=quote('绍兴市低空飞行服务保障办法（试行）.pdf',safe='')
            url=self.gateway+part+'&fileName='+name
            simple=self.gateway.replace('/api-gateway/portal','')+target+'&fileName=policy.pdf'
            self.assertEqual(b._real_gateway(simple,self.page),simple)
            self.assertEqual(b._real_gateway(url,self.page),url)
            with self.assertRaises(ValueError):b._real_get(url,self.path)
            self.send.side_effect=[Response(url,b'%PDF-1.7\n%%EOF',headers=[('Content-Type','application/pdf')])]
            result=b._real_get(url,self.root/f'raw{idx}.bin',gateway_page=self.page)
            self.assertEqual(result['状态'],'OK')
            self.assertEqual(self.send.call_args.args[0].full_url,url)
            self.assertNotIn('fileUrl',json.dumps(result))
        self.assertEqual(self.send.call_count,3)

    def test_gateway_wrong_origin_or_excess_query(self):
        url=self.gateway+'/uploads/a.pdf&fileName=policy.pdf'
        for page in ('https://www.sx.gov.cn/col/abc/index.html','https://jtj.sx.gov.cn/abc.pdf',
                     self.page+'?token=private','http://jtj.sx.gov.cn/index.html',None):
            with self.assertRaises(ValueError):b._real_get(url,self.path,gateway_page=page)
        for wrong in (url.replace('jtj.','www.'),url.replace('/portal/','/admin/'),url.replace('/portal/','/../'),
                      url.replace('/portal/','/portal%2fwatch/'),url.replace('/portal/','/a/b/c/d/'),
                      url.replace('fileName=policy.pdf','fileName=a%2Fb.pdf'),
                      url.replace('policy.pdf','..%2Fa.pdf'),url.replace('policy.pdf','cmd.exe'),
                      url.replace('policy.pdf','CON.pdf'),url.replace('policy.pdf','13812345678.pdf'),
                      url.replace('fileName=policy.pdf','id=4'),url+'&fileUrl=/b.pdf',
                      url+'&sign=private',url+'#part1',url.replace('policy.pdf','bad%0a.pdf')):
            with self.subTest(wrong=wrong),self.assertRaises(ValueError):
                b._real_get(wrong,self.path,gateway_page=self.page)
        self.opener.assert_not_called()

    def test_gateway_rejects_nested_or_ambiguous_targets(self):
        for nested in ('/x.pdf?token=private','/a/b.php','/a/../b.pdf','/.//a.pdf',
            '//www.sx.gov.cn/a.pdf','http://jtj.sx.gov.cn/a.pdf','https://127.0.0.1/a.pdf',
            'https://other.gov.cn/a.pdf','https://jtj.sx.gov.cn:8443/a.pdf',
            'https://evil.example@www.sx.gov.cn/a.pdf','/user/download/test.pdf',
            '/doc/https://jtj.sx.gov.cn/b.pdf','/a/%2e%2e/b.pdf','/admin/x.pdf',
            '/a/secret.pdf','/private/data.pdf','/x%2Fy.pdf','/x%252Fy.pdf',
            '/a/%5Cb.pdf','/a/b.pdf#no','/a/b.pdf&other=a.pdf'):
            for encoded in (nested,quote(nested,safe='')):
                url=self.gateway+encoded+'&fileName=policy.pdf'
                with self.subTest(target=encoded),self.assertRaises(ValueError):
                    b._real_get(url,self.path,gateway_page=self.page)
        self.opener.assert_not_called()

    def test_gateway_denial_or_redirect_no_direct_target_fallback(self):
        url=self.gateway+'%2Fuploads%2F2026%2Fabc123.pdf&fileName=policy.pdf'
        for status,expected in [(301,'REDIRECT'),(403,'DENIED'),(429,'LIMITED')]:
            h=[('Location','https://files.example.org/?token=private'),('Retry-After','600')]
            self.send.side_effect=[Response(url,b'denied',status,h)]
            result=b._real_get(url,self.root/f'{status}.bin',gateway_page=self.page)
            self.assertEqual(result['状态'],expected)
            self.assertEqual(result['Retry-After'],'600')
            self.assertNotIn('private',json.dumps(result))
        self.assertEqual(self.send.call_count,3)
        self.assertTrue(all(c.args[0].full_url==url for c in self.send.call_args_list))

    def test_allowed_urls(self):
        for url in (
            self.url+'?page=1&pageSize=50',
            'https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/index.html',
            'https://www.sx.gov.cn/module/download/downfile.jsp?classid=0&filename='+'a'*32+'.pdf',
            'https://www.caac.gov.cn/cms_files/filemanager/2113174473/caachistory/XXGK/XXGK/GFXWJ/202506/P020250605590603980218.pdf',
            'https://minyi.zjzwfw.gov.cn/dczjnewls/upload/attachment/'+'b'*32+'.pdf',
            'https://www.test.gov.cn/file/%E6%A0%B7%E4%BE%8B.pdf',
            'https://www.sxcfjt.net/notice/detail.html?id=1',
            'https://sxcfjt.net/notice/index.html',
            'https://www.ccgp.gov.cn/cggg/dfgg/zbgg/202601/t20260102_123.htm',
            'https://zfcg.czt.zj.gov.cn/site/detail?articleId=1'):
            self.assertEqual(b._real_url(url),url)

    def test_sensitive_or_wrong_address_not_requested(self):
        for url in ('http://www.sx.gov.cn/a','https://www.sx.gov.cn.evil.org/path',
                    'https://user@www.sx.gov.cn/path','https://www.test.gov.cn:443/a',
                    'https://www.test.gov.cn/../a','https://www.test.gov.cn/%2E%2E/a',
                    'https://www.test.gov.cn/a%2Fb','https://www.test.gov.cn/%250a',
                    'https://www.test.gov.cn/%74oken','https://www.test.gov.cn/%FF',
                    'https://www.test.gov.cn/login/auth','https://www.test.gov.cn/admin/add',
                    'https://www.test.gov.cn/a?filename=secret.pdf','https://www.test.gov.cn/a?fileid=1&fileId=1',
                    'https://www.test.gov.cn/a?token=private','https://www.test.gov.cn/a?page=1+1',
                    'https://www.test.gov.cn/\nsecret','https://www.test.gov.cn/a#session',
                    'https://www.test.gov.cn/a?','https://www.test.gov.cn/a?%69d=42',
                    'https://-www.gov.cn/path','https://www.sxcfjt.net/admin',
                    'https://www.sxcfjt.net/notice/detail.html?id=01','https://www.ccgp.gov.cn/private'):
            with self.subTest(url=url),self.assertRaises(ValueError):b._real_get(url,self.path)
        self.opener.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_one_anonymous_get(self):
        raw=b'<p>render</p>'
        info=self.get(raw,headers=[('Content-Type','text/html; charset=UTF-8'),
                      ('Content-Length',str(len(raw))),('Set-Cookie','test=private')])
        self.assertEqual((info['状态'],info['HTTP'],info['类型'],info['字符集']),('OK',200,'text/html','utf-8'))
        self.assertNotIn('private',json.dumps(info))
        self.assertEqual(self.path.read_bytes(),raw)
        self.assertEqual((info['摘要'],info['响应字节']),(hashlib.sha256(raw).hexdigest(),len(raw)))
        req=self.send.call_args.args[0]
        self.assertEqual(req.get_method(),'GET')
        for name in ('Cookie','Authorization','Referer','Proxy-authorization'):self.assertIsNone(req.get_header(name))
        self.assertEqual(req.get_header('Accept-encoding'),'identity')
        self.assertGreater(self.send.call_args.kwargs['timeout'],0)
        with self.assertRaises(ValueError):b._real_get(self.url,self.path)
        self.assertEqual(self.send.call_count,1)

    def test_no_redirect_even_same_origin(self):
        for target,host in [('/a?secret=private','www.sx.gov.cn'),
                            ('https://files.test.gov.cn/doc?key=private','files.test.gov.cn'),
                            ('https://private@files.test.gov.cn/a',None),
                            ('https://other.example.org/?token=private',None)]:
            h=Message()
            h['Location']=target
            self.send.side_effect=[urllib.error.HTTPError(self.url,301,'private',h,io.BytesIO(b'moved'))]
            info=b._real_get(self.url,self.path)
            self.assertIsNone(self.opener.call_args.args[0].redirect_request(None,None,None,None,None,None))
            self.assertEqual((info['状态'],info['HTTP'],info.get('跳转主机')),('REDIRECT',301,host))
            self.assertNotIn('private',json.dumps(info))
            self.assertFalse(self.path.exists())
        self.assertEqual(self.send.call_count,4)

    def test_denial_proof_and_wait_metadata(self):
        for index,code in enumerate((401,403,407,451,408,429,404,410,503)):
            self.path=self.root/f'{index}.bin'
            h=Message();h['Retry-After']='120'; h['Set-Cookie']='session=secret'
            self.send.side_effect=[urllib.error.HTTPError(self.url,code,'secret',h,io.BytesIO(b'not available'))]
            info=b._real_get(self.url,self.path)
            self.assertEqual(info['HTTP'],code)
            self.assertEqual(info['状态'],('DENIED' if code in (401,403,407,451) else 'LIMITED' if code==429
                 else 'MISSING' if code in (404,410) else 'TIMEOUT' if code==408 else 'SERVER'))
            self.assertEqual(info['Retry-After'],'120')
            self.assertNotIn('secret',json.dumps(info))
            self.assertEqual(self.path.read_bytes(),b'not available')
        self.path=self.root/'wait.bin'
        valid='Mon, 01 Jan 2024 01:02:03 GMT'
        for values in ((valid,),('120','240'),('private',),('Sun, 99 Jan 2024 01:02:03 GMT',)):
            info=self.get(b'',429,[('Retry-After',x) for x in values])
            self.assertEqual((info['状态'],info['传输状态']),('LIMITED','PARTIAL'))
            self.assertNotIn('private',json.dumps(info))
            if values==(valid,):self.assertEqual(info['Retry-After'],valid)
            else:self.assertTrue(info['等待值异常'])

    def test_rejected_responses_never_saved_as_complete(self):
        for headers,code in [
          ([('Content-Range','bytes 0-20/100')],'PARTIAL'),
          ([('Content-Length','99')],'PARTIAL'),([('Content-Length','2'),('Content-Length','2')],'INVALID'),
          ([('Content-Length','2'),('Transfer-Encoding','chunked')],'INVALID'),
          ([('Content-Type','text/html'),('Content-Type','application/pdf')],'INVALID'),
          ([('Content-Encoding','gzip')],'INVALID'),([('Transfer-Encoding','gzip')],'INVALID'),
          ([('Content-Length',str(32*1024**2+1))],'LIMIT')]:
            self.assertEqual(self.get(headers=headers)['状态'],code)
        self.assertEqual(self.get(b'')['状态'],'PARTIAL')
        self.assertEqual(self.get(b'partial',206)['状态'],'PARTIAL')
        self.assertEqual(self.get(b'%PDF-1.7\ntruncated')['状态'],'PARTIAL')
        self.assertEqual(self.get(url='https://www.test.gov.cn/other')['状态'],'INVALID')
        self.assertFalse(self.path.exists())

    def test_bounds_by_payload(self):
        large=b'x'*(8*1024**2+1)
        self.assertEqual(self.get(large,headers=[('Content-Type','application/pdf')])['状态'],'LIMIT')
        self.assertFalse(self.path.exists())
        raw=b'%PDF-1.7\n'+large+b'\n%%EOF\n'
        self.assertEqual(self.get(raw,headers=[('Content-Type','text/html')])['状态'],'LIMIT')
        info=self.get(raw,headers=[('Content-Type','application/octet-stream')])
        self.assertEqual(info['状态'],'OK')
        self.assertEqual(info['摘要'],hashlib.sha256(raw).hexdigest())

    def test_network_failure_no_partial_bytes_or_server_message(self):
        for exc,code in [(TimeoutError('private'),'TIMEOUT'),(urllib.error.URLError('private'),'NETWORK'),
                         (http.client.IncompleteRead(b'private'),'PARTIAL')]:
            self.send.side_effect=[exc]
            info=b._real_get(self.url,self.path)
            self.assertEqual(info['状态'],code)
            self.assertNotIn('private',json.dumps(info))
            self.assertFalse(self.path.exists())

    def test_destination_must_be_new_and_private(self):
        for path in (self.root/'not-created'/'raw.bin',self.root/'..'/'new.bin',
                     self.root/'COM1.bin',self.root/'file:other',self.root/'trailing.'):
            with self.assertRaises(ValueError):b._real_get(self.url,path)
        self.opener.assert_not_called()

    def test_concurrent_destination_never_overwritten(self):
        def other(*args,**kwargs):
            self.path.write_bytes(b'first')
            return Response(self.url,b'second')
        self.send.side_effect=other
        info=b._real_get(self.url,self.path)
        self.assertEqual(info['状态'],'STORAGE')
        self.assertEqual(self.path.read_bytes(),b'first')
        self.assertEqual(list(self.root.iterdir()),[self.path])


if __name__=='__main__':unittest.main()
