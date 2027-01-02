"""Offline reproduction of a script-declared unit, without live CMS data."""
import html
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_automation import batch as b


class RenderAudit(unittest.TestCase):
    def test_log_is_aggregate_only(self):
        meta=dict(组件脚本声明=1,组件脚本加载=1,组件请求=3,组件放行=1,组件非GET=1,脚本错误=0)
        good=dict(阻止请求=2,拦截分类={'UNIT_QUERY':1,'METHOD':1},渲染诊断=meta)
        self.assertEqual(b._browser_diagnostics({}),{})
        self.assertEqual(b._browser_diagnostics(good)['渲染诊断'],meta)
        for bad in (dict(阻止请求=1),dict(拦截分类={'untrusted':2}),dict(渲染诊断=None),
                    dict(渲染诊断=dict(meta,组件请求=True)),dict(渲染诊断=dict(meta,组件放行=5)),
                    dict(渲染诊断=dict(meta,unknown=0)),dict(渲染诊断=dict(meta,组件请求=1))):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                b._browser_diagnostics({**good,**bad})


if all(os.environ.get('BROWSER122_'+k) for k in ('NODE','CORE','CHROMIUM')):
    class HanwebRender(unittest.TestCase):
        """Real headless Chromium with both Playwright transport and browser network offline."""
        host='jtj.sx.gov.cn'
        origin='https://'+host
        page=origin+'/col/col1229265925/dkjjzcwj/index.html'
        endpoint='/api-gateway/jpaas-publish-server/front/page/build/unit'
        js='/cms_files/default/script/AuthorizedRead/unitbuild.js?v=6.5.1.1'
        meta=dict(parseType='bulid',webId='ExampleWeb326',tplSetId='ExampleTemplate',
                  pageType='column',tagId='栏目列表1',editType='null',pageId='12345')

        def capture(self,script,*,meta=None,url=None,status=200,attrs=True):
            trace=self.root/'trace.jsonl'
            props=(f'id="{"a"*32}" webId="{self.meta["webId"]}" parseType="bulid" '
                   f'url="{self.endpoint}" queryData="{html.escape(json.dumps(meta or self.meta,ensure_ascii=False))}"')
            body=('<!doctype html><meta charset="utf-8"><body><a href="/index.html">导航</a><ul id="out"></ul>'
                  f'<script src="{self.js}" {props if attrs else ""}></script></body>')
            rows=''.join(f'<li><a href="/art/{i}.html">低空政策测试第{i}条</a></li>' for i in range(17))
            mock="""http={get:async(s)=>{
                fs.appendFileSync(TRACE,JSON.stringify({doc,unit,declared})+'\\n');
                return {status:()=>unit?STATUS:200,
                    headers:()=>({'content-type':doc?'text/html; charset=utf-8':unit?'application/json':'text/javascript'}),
                    url:()=>s,body:()=>Buffer.from(doc?PAGE:unit?JSON.stringify({rows:ROWS}):CODE)}},
                    dispose:async()=>{}};"""
            mock=mock.replace('TRACE',json.dumps(str(trace))).replace('STATUS',str(status))
            mock=mock.replace('ROWS',json.dumps(rows)).replace('PAGE',json.dumps(body)).replace('CODE',json.dumps(script))
            js=b._browser_capture_js.replace('acceptDownloads:true','offline:true,acceptDownloads:true')
            js=js.replace('http=await request.newContext();',mock)
            self.assertNotIn('request.newContext(',js)
            self.assertIn('offline:true',js)
            with patch.dict(b._browser_capture.__globals__,{'_browser_capture_js':js}):
                result=b._browser_capture(url or self.page,self.root/'capture',hosts=[self.host],
                    node=os.environ['BROWSER122_NODE'],playwright=os.environ['BROWSER122_CORE'],
                    chromium=os.environ['BROWSER122_CHROMIUM'])
            return result,[json.loads(x) for x in trace.read_text().splitlines()]

        def setUp(self):
            td=tempfile.TemporaryDirectory()
            self.addCleanup(td.cleanup)
            self.root=Path(td.name).resolve()

        code="""const e=document.currentScript, data=JSON.parse(e.getAttribute('queryData'));
          const url=e.getAttribute('url'), args=new URLSearchParams(data);
          fetch(url+'?'+args).then(r=>r.json()).then(r=>document.querySelector('#out').innerHTML=r.rows).catch(()=>{});
        """

        def test_script_attribute_and_flat_query(self):
            r,calls=self.capture(self.code)
            self.assertTrue(r['成功'],r)
            self.assertEqual(len(calls),3)
            self.assertTrue(calls[1]['declared'] and calls[2]['unit'])
            self.assertEqual(r['渲染诊断'],dict(组件脚本声明=1,组件脚本加载=1,组件请求=1,组件放行=1,组件非GET=0,脚本错误=0))
            self.assertEqual(len(r['动态响应']),1)
            self.assertEqual(r['动态响应'][0]['网址'],self.origin+self.endpoint)
            self.assertEqual(len([x for x in r['可见条目'] if '/art/' in x['链接']]),17)
            self.assertFalse(r['允许栏目结案'])
            self.assertFalse(r['允许自动归档'])

        def test_encoded_query_and_rejections(self):
            r,calls=self.capture("""const e=document.currentScript, data=e.getAttribute('queryData'),
                u=e.getAttribute('url'), q='?queryData='+encodeURIComponent(data);
                for(const suffix of ['&token=DoNotLogThis','&page=2','&unitId=unknown','&extra=123','&page=1&page=1']){
                  fetch(u+q+suffix).catch(()=>{});
                }
                fetch(u+q.replace('12345','54321')).catch(()=>{});
                // A literal in this script cannot supersede the element's unit binding.
                fetch('/api-gateway/jpaas-publish-server/front/page/build/unit?unitId=42').catch(()=>{});
                fetch(u+q,{method:'POST'}).catch(()=>{});
                fetch('/api-gateway/other/public/build/'+'unit'+q).catch(()=>{});
                fetch('/not-approved.json').catch(()=>{});
                fetch(u+q+'&unitId='+e.id).then(r=>r.json()).then(r=>document.querySelector('#out').innerHTML=r.rows);
             """)
            self.assertTrue(r['成功'],r)
            self.assertEqual(len(calls),3)
            self.assertEqual(r['拦截分类'],dict(METHOD=1,UNIT_QUERY=7,UNIT_SOURCE=1,UNLISTED_DATA=1))
            self.assertEqual(r['阻止请求'],10)
            self.assertEqual(r['渲染诊断']['组件放行'],1)
            self.assertEqual(r['渲染诊断']['组件非GET'],1)
            log=(self.root/'capture'/'结果.json').read_text(encoding='utf-8')
            for text in ('DoNotLogThis','queryData','unknown','ExampleTemplate','54321'):
                self.assertNotIn(text,log)

        def test_reject_unsafe_declaration_and_wrong_entry(self):
            for i,kw in enumerate([dict(meta=dict(self.meta,secret='private')),dict(attrs=False),
                                   dict(url=self.origin+'/other.html')]):
                with self.subTest(i=i):
                    r,calls=self.capture(self.code,**kw)
                    self.assertTrue(r['成功'],r)
                    self.assertEqual(r['拦截分类'],dict(ASSET_URL=1))
                    self.assertEqual(r['渲染诊断']['组件脚本声明'],0)
                    self.assertEqual(len(calls),1)
                    self.assertFalse(r['动态响应'])
                    self.assertEqual(len(r['可见条目']),1)
                    (self.root/'trace.jsonl').rename(self.root/f'trace{i}')
                    (self.root/'capture').rename(self.root/f'out{i}')

        def test_denied_no_retry(self):
            r,calls=self.capture(self.code,status=403)
            self.assertEqual(len(calls),3)
            self.assertFalse(r['成功'])
            self.assertEqual(r['异常'],'ACCESS_403')
            self.assertEqual(r['可见条目'],[])
            self.assertFalse(r['动态响应'])
