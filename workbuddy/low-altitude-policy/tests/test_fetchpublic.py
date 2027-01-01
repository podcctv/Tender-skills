"""All HTTPS is mocked. Verify scoped reads, safe interruption and reviewability."""
import argparse
from email.message import Message
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import test_automation as auto
b=auto.batch


class Response(io.BytesIO):
    def __init__(self,url,data=b'<html>sample</html>',status=200,headers=()):
        super().__init__(data)
        self.url=url
        self.code=status
        self.headers=Message()
        for k,v in headers:self.headers[k]=v
    def geturl(self):return self.url
    def getcode(self):return self.code


class PublicFetchTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.out=self.root/'take'
        self.sheet=self.root/'plan.json'
        state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
        route=b._guide_plan(state,'浙江省/绍兴市',['Q-B02'])['路线'][0]
        self.nav=dict(group='Q-B02',kind='导航',url=route['本级入口'][0]['入口'])
        self.one=dict(group='Q-E06',kind='采购',url='https://www.sxcfjt.net/notice/detail.html?id=99')
        self.two=dict(group='Q-E06',kind='公告列表',url='https://www.sxcfjt.net/notice/index.html')
        open_patch=patch('urllib.request.build_opener');sleep_patch=patch('time.sleep')
        self.opener=open_patch.start();self.addCleanup(open_patch.stop)
        self.wait=sleep_patch.start();self.addCleanup(sleep_patch.stop)
        self.send=self.opener.return_value.open
        self.send.side_effect=AssertionError('unexpected request')

    def take(self,items,**override):
        self.sheet.unlink(missing_ok=True)
        b.write(self.sheet,{**dict(code='330600',year=2026,items=items),**override})
        return b._fetchpublic_run(argparse.Namespace(input=self.sheet,out=self.out))

    def test_all_checked_before_first_request(self):
        for bad in [
            dict(self.one,url='https://www.sxcfjt.net/notice/detail.html?id=99&token=private'),
            dict(self.one,url='http://www.sxcfjt.net/notice/detail.html?id=99'),
            dict(self.one,url='https://www.sxcfjt.net.example.org/notice/detail.html?id=99'),
            dict(self.nav,url='https://unlisted.example.gov.cn/'),dict(self.nav,kind='原件'),
            dict(self.one,headers={}),dict(self.one,group='X2')]:
            with self.assertRaises(ValueError):self.take([self.nav,bad])
        with self.assertRaises(ValueError):self.take([self.nav],code='330604')
        with self.assertRaises(ValueError):self.take([self.one],code='330604')
        with self.assertRaises(ValueError):self.take([self.nav]*11)
        with self.assertRaises(ValueError):self.take([])
        self.opener.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_dedup_and_evidence_roundtrip(self):
        alias=dict(self.one,url=self.one['url'].replace('www.',''))
        self.send.side_effect=[Response(alias['url']),Response(self.nav['url'])]
        stats=self.take([alias,self.one,self.one,self.nav])
        self.assertEqual((stats['独立地址数'],stats['已发起'],stats['完整200数']),(2,2,2))
        self.wait.assert_called_once_with(2)
        for c in self.send.call_args_list:
            req=c.args[0]
            self.assertEqual(req.get_method(),'GET')
            self.assertIsNone(req.data)
            self.assertIsNone(req.get_header('Cookie'))
            self.assertIsNone(req.get_header('Authorization'))
            self.assertGreater(c.kwargs['timeout'],0)
        scope,items=b._collect_input(self.out/'observations.json')
        self.assertEqual(scope['地区代码'],'330600')
        self.assertEqual([e['kind'] for e in items],['采购','导航'])
        self.assertEqual(items[0]['content'],b'<html>sample</html>')
        self.assertFalse(stats['允许自动验收'] or stats['允许自动归档'] or stats['总表已更改'])
        with self.assertRaises(FileExistsError):self.take([self.nav])
        self.assertEqual(self.send.call_count,2)

    def test_same_host_denial_stops_and_other_domain_continues(self):
        for n,status in enumerate([401,403,429,503]):
            self.out=self.root/('round'+str(n))
            headers=Message();headers['Set-Cookie']='session=confidential'
            err=urllib.error.HTTPError(self.one['url'],status,'confidential',headers,io.BytesIO(b'blocked'))
            self.send.side_effect=[err,Response(self.nav['url'])]
            stats=self.take([self.one,self.two,self.nav])
            self.assertEqual((stats['已发起'],stats['同主机暂缓数'],stats['完整200数']),(2,1,1))
            _,items=b._collect_input(self.out/'observations.json')
            self.assertEqual([e['status'] for e in items],[status,200])
            self.assertFalse(items[0]['origin_verified'])
            for p in self.out.glob('*.json'):self.assertNotIn(b'confidential',p.read_bytes())

    def test_failures_leave_no_partial_evidence_or_secrets(self):
        url=self.one['url']
        errors=[Response(url,data=b''),Response(url,status=206),Response(url,data=b'a'*(8*1024**2+1)),
                Response(url,headers=[('Content-Length','1')]),
                Response(url,headers=[('Content-Length','1'),('Content-Length','2')]),
                Response(url,headers=[('Content-Encoding','gzip')]),
                Response('https://invalid.example.org/private'),urllib.error.URLError('secret=private')]
        for n,err in enumerate(errors):
            self.out=self.root/('round'+str(n))
            self.send.side_effect=[err]
            stats=self.take([self.one,self.two])
            self.assertEqual((stats['已保存响应数'],stats['同主机暂缓数']),(0,1))
            self.assertFalse((self.out/'observations.json').exists())
            self.assertNotIn(b'private',(self.out/'访问记录.json').read_bytes())
            self.assertFalse(list((self.out/'raw').iterdir()))

    def test_no_redirect_and_no_location_in_logs(self):
        headers=Message();headers['Location']='https://elsewhere.example.org/?token=confidential'
        self.send.side_effect=[urllib.error.HTTPError(self.one['url'],302,'redirect',headers,io.BytesIO(b'found'))]
        self.take([self.one])
        self.assertIsNone(self.opener.call_args.args[0].redirect_request(None,None,None,None,None,None))
        self.assertEqual(self.send.call_count,1)
        _,items=b._collect_input(self.out/'observations.json')
        self.assertEqual(items[0]['status'],302)
        self.assertEqual(items[0]['final_url'],self.one['url'])
        for p in self.out.glob('*.json'):self.assertNotIn(b'confidential',p.read_bytes())

    def test_interrupt_retains_completed_responses(self):
        self.send.side_effect=[Response(self.two['url']),KeyboardInterrupt()]
        status=self.take([self.two,self.one,self.nav])
        self.assertIn('中断',status['状态'])
        _,items=b._collect_input(self.out/'observations.json')
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]['url'],self.two['url'])
        self.assertEqual(self.send.call_count,2)


if __name__=='__main__':unittest.main()
