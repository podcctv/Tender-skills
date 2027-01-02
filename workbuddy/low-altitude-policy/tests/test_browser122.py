"""Offline tests. The optional headless suite replaces the GET transport with fixed bytes."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_automation import batch as b


class OneBrowser(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve()
        self.host='unit.example.gov.cn'
        self.site='https://'+self.host+'/'
        self.page=self.site+'detail.html'
        self.pdf=self.site+'only.pdf'
        self.runtime=dict(node=self.root/'node',playwright=self.root/'playwright-core',
                          chromium=self.root/'ms-playwright/chromium-1234/win/chrome.exe')
        self.g=b._browser_capture.__globals__

    def capture(self,**kwargs):
        settings=dict(self.runtime,page=self.page,out=self.root/'capture',hosts=[self.host])
        settings.update(kwargs)
        return b._browser_capture(**settings)

    def test_omit_permission(self):
        parser=argparse.ArgumentParser()
        b._browser_parser(parser.add_subparsers())
        args=['browser','capture','--node','node','--core','playwright-core','--chromium','chrome',
              '--page',self.page,'--source-host',self.host,'--out','private']
        for extra in ([],['--live','--pdf',self.pdf,'--auto-pdf']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(args+extra)
        with patch('subprocess.run') as invoke:
            report=b._browser_run(parser.parse_args(args+['--live']))
            self.assertEqual(report['异常'],'DEPENDENCY')
            invoke.assert_not_called()

    def test_public_scope(self):
        with patch('subprocess.run') as invoke:
            for kw in [
                    dict(hosts='unit.example.gov.cn'),dict(hosts=['*.gov.cn']),dict(hosts=['other.gov.cn']),
                    dict(page=self.site+'admin/item.html'),dict(page=self.page+'?token=abc'),
                    dict(page=self.page+'?page=1&page=1'),dict(page=self.page+'?pageSize=9999999999'),
                    dict(pdf=self.pdf+'?fileid=1&id=1&fileid=1'),dict(pdf='https://other.gov.cn/doc.pdf'),
                    dict(pdf=self.pdf,auto_pdf=True),dict(pdf=self.site+'remove.pdf'),
                    dict(resources=['https://other.gov.cn/a.json']),dict(resources=[self.pdf]),
                    dict(resources=[self.site+'a.json?fileid=x']),dict(resources=[self.site+'a.json']*2)]:
                with self.subTest(kw=kw):
                    result=self.capture(**kw)
                    self.assertEqual(result['异常'],'SCOPE')
                    self.assertFalse(result['允许自动归档'])
                    self.assertFalse(result['成功'])
            self.assertEqual(self.capture()['异常'],'DEPENDENCY')
            invoke.assert_not_called()
        self.assertEqual(b._browser_inputs(self.page+'?page=1&pageSize=20',[self.host],self.pdf,False,
                           [self.site+'data.json?pageNo=2']),self.host)

    def test_no_system_browser(self):
        for bad in (self.root/'Google'/'Chrome'/'chrome.exe',Path('chrome'),Path('browser-use'),
                     Path('chrome://inspect'),self.root/'Microsoft'/'Edge'/'msedge.exe'):
            with patch('subprocess.run') as invoke:
                result=self.capture(chromium=bad)
                invoke.assert_not_called()
                self.assertEqual(result['异常'],'DEPENDENCY')
                self.assertFalse(result['已核原件'])

    def test_preserve_existing_and_timeout(self):
        with patch.dict(self.g,{'_browser_runtime':lambda *args:tuple(self.runtime.values())}), \
             patch('subprocess.run',side_effect=subprocess.TimeoutExpired('node',145)) as invoke, \
             patch.dict(os.environ,{'NODE_OPTIONS':'preload','PLAYWRIGHT_BROWSERS_PATH':'wrong'}):
            self.assertEqual(self.capture(out=self.root)['异常'],'OUT')
            self.assertEqual(self.capture(out=self.root/'no'/'../new')['异常'],'OUT')
            invoke.assert_not_called()
            self.assertEqual(self.capture()['异常'],'TIMEOUT')
            self.assertEqual(self.capture()['异常'],'OUT')
            invoke.assert_called_once()
            event=invoke.call_args.kwargs
            self.assertFalse(event['shell'])
            self.assertNotIn('NODE_OPTIONS',event['env'])
            self.assertNotIn('PLAYWRIGHT_BROWSERS_PATH',event['env'])
            self.assertNotIn(b'remote-debugging',event['input'])

    def test_get_evidence_replay(self):
        def mock_capture(*args,**kwargs):
            out=self.root/'capture'
            b._browser_demo(out)
            rows=b.read(out/'清单.json')
            rows.update(页面=self.page,候选=[dict(来源页=self.page,链接=self.pdf,入口='a')],待现场核=0)
            rows['回读']=[dict(rows['回读'][0],来源页=self.page,链接=self.pdf,入口='a',直连HTTP=None)]
            (out/'清单.json').write_text(json.dumps(rows),encoding='utf-8')
            evidence='正文'.encode('utf-8')
            digest=hashlib.sha256(evidence).hexdigest()
            for name in ('response.bin','dom.txt','text.txt'):
                (out/name).write_bytes(evidence)
            b.write(out/'结果.json',dict(响应摘要=digest,DOM摘要=digest,可见文本摘要=digest,
                       网页HTTP=200,原件HTTP=200,动态响应=[]))
            b.write(out/'候选.json',dict(页面=self.page,导航=[],附件=rows['候选'],待现场核=0))
            return subprocess.CompletedProcess(args,0)
        with patch.dict(self.g,{'_browser_runtime':lambda *args:tuple(self.runtime.values())}), \
             patch('subprocess.run',side_effect=mock_capture):
            bad=self.capture(pdf=self.site+'another.pdf')
            self.assertFalse(bad['成功'])
            self.assertEqual(bad['已核原件'],[])
            (self.root/'capture').rename(self.root/'old')
            good=self.capture(pdf=self.pdf)
            self.assertTrue(good['成功'])
            self.assertEqual(len(good['已核原件']),1)
            self.assertFalse(good['已核原件'][0]['公开归档'])

    def test_redirect_or_denial(self):
        def denied(*args,**kwargs):
            b.write(self.root/'capture'/'结果.json',dict(网页HTTP=429,异常='ACCESS_429',动态响应=[],
                                                        **{'Retry-After':'7200'}))
            return subprocess.CompletedProcess(args,2)
        with patch.dict(self.g,{'_browser_runtime':lambda *args:tuple(self.runtime.values())}), \
             patch('subprocess.run',side_effect=denied) as invoke:
            result=self.capture(auto_pdf=True)
            self.assertFalse(result['成功'])
            self.assertEqual(result['网页HTTP'],429)
            self.assertEqual(result['Retry-After'],'7200')
            self.assertEqual(result['异常'],'ACCESS_429')
            self.assertFalse(result['已核原件'])
            invoke.assert_called_once()


if all(os.environ.get('BROWSER122_'+k) for k in ('NODE','CORE','CHROMIUM')):
    class HeadlessCapture(unittest.TestCase):
        """Run a real, offline Chromium only when local runtimes are explicitly supplied."""
        def test_fixture(self):
            host='unit.example.gov.cn'
            site='https://'+host+'/'
            fakepdf=b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n'
            dynamic="""<!doctype html><body><script>
              fetch("/list.json?page=2").then(r=>r.json()).then(obj=>{
                 document.body.insertAdjacentHTML('beforeend','<p>'+obj.text+'</p>'+
                     '<a href="/doc.pdf">附件</a><a href="/next.html">更多</a>');
              });</script>"""
            for i,(html,status,auto,expected) in enumerate([
                    (dynamic,200,True,''),
                    ('<a href="/doc.pdf">一</a><a href="/other.pdf">二</a>',200,True,'NO_UNIQUE_VISIBLE_PDF'),
                    ('<a href="/doc.pdf">文</a>',301,False,'REDIRECT_STOP'),
                    ('<a href="/doc.pdf">文</a>',403,False,'ACCESS_403'),
                    ('<input type=password><a href="/doc.pdf">文</a>',200,False,'ACCESS_CHALLENGE'),
                    ('<iframe src="viewer.html?file=%2Fdoc.pdf"></iframe>',200,False,'')]):
                with self.subTest(i=i), tempfile.TemporaryDirectory() as td:
                    g=b._browser_capture.__globals__
                    fake=b._browser_capture_js.replace('acceptDownloads:true','offline:true,acceptDownloads:true')
                    mock="""http={
                        get:async(s)=>({status:()=>target?STATUS:200,
                          headers:()=>({'content-type':doc?'text/html; charset=utf-8':target?'application/pdf':'application/json'}),
                          url:()=>s,body:()=>Buffer.from(doc?PAGE:target?PDF:JSON.stringify({text:'已加载'}))}),
                        dispose:async()=>{}};"""
                    mock=mock.replace('STATUS',str(status)).replace('PAGE',json.dumps(html)).replace('PDF',json.dumps(list(fakepdf)))
                    fake=fake.replace('http=await request.newContext();',mock)
                    self.assertNotIn('request.newContext(',fake)
                    self.assertIn('offline:true',fake)
                    out=Path(td).resolve()/'new'
                    with patch.dict(g,{'_browser_capture_js':fake}):
                        result=b._browser_capture(site+'foo.html',out,hosts=[host],pdf=None if auto else site+'doc.pdf',
                            auto_pdf=auto,resources=[site+'list.json?page=2'] if i==0 else [],
                            node=os.environ['BROWSER122_NODE'],playwright=os.environ['BROWSER122_CORE'],
                            chromium=os.environ['BROWSER122_CHROMIUM'])
                    self.assertEqual(result['异常'],expected)
                    self.assertEqual(result['成功'],not expected)
                    if i==0:
                        self.assertEqual(len(result['动态响应']),1)
                        self.assertEqual(result['导航'],[site+'next.html'])
                        self.assertIn('已加载',(out/'text.txt').read_text(encoding='utf-8'))
                    if expected:self.assertFalse((out/'evidence').exists())
                    else:self.assertEqual((out/result['已核原件'][0]['路径']).read_bytes(),fakepdf)

        def test_hanweb_public_get(self):
            site='https://jtj.sx.gov.cn'
            page=site+'/col/col1229265925/dkjjzcwj/index.html'
            links=[{'标题':'低空政策测试第%d条'%i,'链接':site+'/art/2026/art_%d.html'%i} for i in range(1,18)]
            listing=''.join('<li><a href="{链接}">{标题}</a><span>2026-07-24</span></li>'.format(**row) for row in links)
            extra='<a href="https://other.gov.cn/hidden.html">外站</a><a href="/inline.html" hidden>隐藏</a>'
            extra+='<a href="/private.html?token=no">敏感</a><a href="/formula.html">=formula</a>'
            script="""<script>
            const target='/api-gateway/jpaas-publish-server/interface/build/unit';
            for(const other of ['?unitId=8&token=abc','?unitId=5&target=else','?unitId=98&unitId=123']){
              fetch(target+other).catch(()=>{});
            }
            fetch(target+'?unitId=9',{method:'POST'}).catch(()=>{});
            fetch(target+'?unitId=10&webId=11&columnId=1229265925&pageSize=20').then(r=>r.json()).then(r=>{
              document.getElementById('items').innerHTML=r.rows;
            });</script>"""
            shell='<!doctype html><meta charset="utf-8"><body><ul id="items"></ul>'+extra+script
            for i,(url,html,status,expect) in enumerate([
                (page,shell,200,True),
                (page,shell,403,False),
                (site+'/other.html',shell,200,False),
                (page,'<!doctype html><body><ul>'+listing+'</ul>'+extra,200,True),
            ]):
                with self.subTest(i=i), tempfile.TemporaryDirectory() as td:
                    g=b._browser_capture.__globals__
                    fake=b._browser_capture_js.replace('acceptDownloads:true','offline:true,acceptDownloads:true')
                    stub="""http={get:async(s)=>({status:()=>doc?200:STATUS,
                        headers:()=>({'content-type':doc?'text/html; charset=utf-8':'application/json'}),
                        url:()=>s,body:()=>Buffer.from(doc?PAGE:JSON.stringify({rows:ROWS}))}),
                        dispose:async()=>{}};"""
                    fake=fake.replace('http=await request.newContext();',stub.replace('STATUS',str(status)).replace('PAGE',json.dumps(html)).replace('ROWS',json.dumps(listing)))
                    self.assertNotIn('request.newContext(',fake)
                    self.assertIn('offline:true',fake)
                    out=Path(td).resolve()/'new'
                    with patch.dict(g,{'_browser_capture_js':fake}):
                        result=b._browser_capture(url,out,hosts=['jtj.sx.gov.cn'],
                            node=os.environ['BROWSER122_NODE'],playwright=os.environ['BROWSER122_CORE'],
                            chromium=os.environ['BROWSER122_CHROMIUM'])
                    self.assertEqual(len(result['动态响应']),1 if i==0 else 0)
                    if not expect:
                        self.assertEqual(result['可见条目'],[])
                        if status==403:
                            self.assertFalse(result['成功'])
                            self.assertEqual(result['异常'],'ACCESS_403')
                        continue
                    self.assertTrue(result['成功'],result['异常'])
                    self.assertEqual(result['可见条目'],links)
                    self.assertEqual(b.read(out/'可见条目.json'),links)
                    self.assertFalse(result['允许栏目结案'])
                    view=b._acq_scan((out/'dom.txt').read_bytes(),url,{'keyword':'低空','kind':'栏目'})
                    self.assertEqual(view['结果'],'LIST',view)
                    self.assertFalse(view['末页确认'])
