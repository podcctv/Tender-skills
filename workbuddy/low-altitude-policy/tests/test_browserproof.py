"""Synthetic public browser manifests. Chrome test intercepts every request locally."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import os
import tempfile
import unittest
import zipfile
from test_automation import batch as b


class BrowserProof(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)
        self.out=self.root/'demo'
        self.p=self.out/'清单.json'
        self.parser=argparse.ArgumentParser()
        b._browser_parser(self.parser.add_subparsers())
        self.call('demo','--out',self.out)
        self.d=b.read(self.p)

    def call(self,*args):
        return b._browser_run(self.parser.parse_args(['browser',*map(str,args)]))

    def review(self):
        self.p.write_text(json.dumps(self.d),encoding='utf-8')
        return b._browser_review(self.p)

    def test_demo(self):
        self.assertEqual(self.call('selftest')['状态'],'通过')
        stats=self.call('review',self.p,'--out',self.root/'review')
        self.assertEqual(stats['候选数'],4)
        self.assertEqual(stats['字节通过数'],1)
        self.assertEqual(stats['异常链接数'],2)
        self.assertEqual(stats['未尝试'],1)
        self.assertFalse(stats['允许自动归档'])
        self.assertFalse(stats['允许栏目结案'])
        self.assertEqual(b.read(self.out/'浏览器核对.json'), b.read(self.root/'review/浏览器核对.json'))
        with self.assertRaises(FileExistsError):self.call('kit','--out',self.out)

    def test_private_and_unbound(self):
        old=self.d['页面']
        for link in ['https://guest@offline.example.gov.cn/','https://a.example.org/a',
                     old+'?token=hide', old+'?id=123&id=0',old+'#secret',old+'?filename=../doc.pdf']:
            with self.subTest(link=link),self.assertRaises(ValueError):
                self.d['页面']=link
                self.review()
        self.d['页面']=old
        row=self.d['回读'][0]
        for k,v in [('浏览器HTTP',206),('来源页',old+'a'),('入口','a'),('观察时间','unknown'),
                    ('直连HTTP',403.0),('cookie','private')]:
            with self.subTest(k=k),self.assertRaises(ValueError):
                self.d['回读'][0]={**row,k:v}
                self.review()

    def test_content_and_conflict(self):
        row=self.d['回读'][0]
        for k,v in [('MIME','text/html'), ('大小',b._browser_limit+1), ('摘要值','a'*64),
                    ('路径','../file.pdf'),('大小',1)]:
            self.d['回读'][0]={**row,k:v}
            self.assertEqual(self.review()['附件'],[])
        other=copy.deepcopy(row)
        data=(self.out/row['路径']).read_bytes().replace(b'1.4',b'1.5')
        digest=hashlib.sha256(data).hexdigest()
        other.update(路径='evidence/'+digest+'.pdf',摘要值=digest)
        (self.out/other['路径']).write_bytes(data)
        self.d['回读']=[row,row]
        self.assertEqual(len(self.review()['附件']),1)
        self.d['回读'].append(other)
        self.assertEqual(self.review()['汇总']['同址冲突数'],1)
        self.assertEqual(self.review()['附件'],[])

    def test_container(self):
        row=self.d['回读'][0]
        for name,ok in [('word/document.xml',True), ('ppt/presentation.xml',False),('../escape',False)]:
            z=self.root/'doc'
            with zipfile.ZipFile(z,'w') as f:
                f.writestr('[Content_Types].xml','')
                f.writestr(name,'')
            h=hashlib.sha256(z.read_bytes()).hexdigest()
            row.update(类型='docx',MIME='application/octet-stream',路径='evidence/'+h+'.docx',摘要值=h,大小=z.stat().st_size)
            z.rename(self.out/row['路径'])
            self.assertEqual(bool(self.review()['附件']),ok)

    def test_js_offline(self):
        chrome=os.environ.get('BROWSERPROOF_CHROME')
        if not chrome:self.skipTest('optional Chromium unavailable')
        try:from playwright.sync_api import sync_playwright
        except ImportError:self.skipTest('optional Playwright unavailable')
        root='https://offline.example.gov.cn/'
        fake_pdf=(self.out/self.d['回读'][0]['路径']).read_bytes()
        hits=[]
        def local(route):
            r=route.request
            hits.append((r.method,r.url))
            if r.url==root:
                return route.fulfill(content_type='text/html',body='''
                  <iframe src="inner"></iframe><a href="/other.pdf?token=secret">private</a>
                  <a href="/blocked.pdf">403</a><a href="/html.pdf">login</a>
                  <a href="/fake.pdf">HTML</a><a href="/part.pdf">partial</a>
                  <a href="/go.pdf">redirect</a><a href="/ignored.pdf?filename=cookie.pdf">secret</a>
                  <a href="/%E7%A7%98%E9%92%A5.pdf?sign=private">secret</a>
                  <a href="/%2Fdoc.pdf">encoded path</a><a href="/f.pdf?filename=accesskey.pdf">secret</a>
                  <a href="https://other.gov.cn/no.pdf">other</a>
                  <a href="javascript:void(0)">unknown</a>''')
            if r.url==root+'inner':
                return route.fulfill(content_type='text/html',body='<iframe src="/viewer.html?file=%2Fdoc.pdf"></iframe>')
            if r.url.startswith(root+'viewer.html'):return route.fulfill(content_type='text/html',body='viewer')
            if r.url==root+'go.pdf':return route.fulfill(status=302,headers={'Location':root+'doc.pdf'})
            if r.url==root+'doc.pdf':return route.fulfill(content_type='application/pdf',body=fake_pdf)
            if r.url==root+'blocked.pdf':return route.fulfill(status=403,body='forbidden')
            if r.url==root+'html.pdf':return route.fulfill(status=200,content_type='text/html',body='login')
            if r.url==root+'fake.pdf':return route.fulfill(status=200,content_type='application/pdf',body='<html>denied</html>')
            if r.url==root+'part.pdf':return route.fulfill(status=206,content_type='application/pdf',body=fake_pdf)
            return route.abort()
        self.call('kit','--out',self.root/'kit')
        js=(self.root/'kit'/'browser.js').read_text(encoding='utf-8')
        with sync_playwright() as pw:
            shell=pw.chromium.launch(executable_path=chrome,headless=True)
            try:
                context=shell.new_context(service_workers='block',offline=True,accept_downloads=True)
                context.route('**/*',local)
                page=context.new_page()
                page.goto(root)
                before=len(hits)
                observed=page.evaluate(js)
                self.assertEqual(len(hits),before)
                self.assertNotIn('secret',json.dumps(observed))
                self.assertNotIn('other.gov.cn',json.dumps(observed))
                self.assertEqual(len(observed['候选']),6)
                by_file={x['链接'].split('/')[-1]:dict(x,确认单件=True,类型='pdf',页面=root,直连HTTP=403)
                         for x in observed['候选']}
                choice=by_file['doc.pdf']
                self.assertEqual(choice['来源页'],root+'inner')
                self.assertEqual(choice['入口'],'viewer')
                for bad in [dict(choice,确认单件=False),dict(choice,链接=root+'injected.pdf'),dict(choice,页面=root+'inner')]:
                    with self.assertRaisesRegex(Exception,'重新发现'):page.evaluate(js,bad)
                self.assertEqual(len(hits),before)
                with page.expect_download(timeout=5000) as dl:
                    capture=page.evaluate(js,choice)
                self.assertEqual(capture['回读'][0]['结果'],'待本地回读')
                evidence=self.root/'evidence'
                evidence.mkdir()
                dl.value.save_as(evidence/dl.value.suggested_filename)
                p=self.root/'现场.json'
                b.write(p,capture)
                self.assertEqual(self.call('review',p,'--out',self.root/'verified')['直连403浏览器200'],1)
                for file,status,reason in [('blocked.pdf',403,'响应受限或不完整'),('html.pdf',200,'响应类型异常'),
                                           ('fake.pdf',200,'内容异常'),('part.pdf',206,'响应受限或不完整')]:
                    bad=page.evaluate(js,by_file[file])['回读'][0]
                    self.assertEqual((bad['浏览器HTTP'],bad['结果']),(status,reason))
                    self.assertNotIn('路径',bad)
                self.assertEqual(page.evaluate(js,by_file['go.pdf'])['回读'][0]['结果'],'请求失败')
                self.assertEqual(len(hits)-before,6)
                if os.environ.get('BROWSERPROOF_LARGE')=='1':
                    # Synthesize the network stream in Chromium so the driver never buffers 219 MiB.
                    page.evaluate("""() => {
                      window.fetch = async url => {
                        let i=0;
                        const body = new ReadableStream({pull(c) {
                          const chunk = new Uint8Array(1024*1024);
                          if (!i) chunk.set(new TextEncoder().encode('%PDF-1.7 1 0 obj <<>> endobj'));
                          if (++i===219) chunk.set(new TextEncoder().encode('%%EOF'),chunk.length-5);
                          c.enqueue(chunk);
                          if (i===219) c.close();
                        }});
                        const r = new Response(body,{headers:{'Content-Type':'application/pdf'}});
                        Object.defineProperty(r,'url',{value:url});
                        return r;
                      };
                    }""")
                    with page.expect_download(timeout=60000) as big:
                        large=page.evaluate(js,choice)
                    self.assertEqual(large['回读'][0]['大小'],219*1024*1024)
                    big.value.save_as(evidence/big.value.suggested_filename)
                    p=self.root/'large.json'
                    b.write(p,large)
                    self.assertEqual(self.call('review',p,'--out',self.root/'large')['字节通过数'],1)
                page.evaluate("() => {document.title='用户登录'}")
                with self.assertRaisesRegex(Exception,'授权'):page.evaluate(js)
                page.evaluate("""() => {document.title='public';document.body.innerHTML='<input type="password">'}""")
                with self.assertRaisesRegex(Exception,'授权'):page.evaluate(js)
                self.assertTrue(all(method=='GET' and url.startswith(root) for method,url in hits))
            finally:shell.close()


if __name__=='__main__':unittest.main()
