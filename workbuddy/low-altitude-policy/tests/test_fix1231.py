"""Sealed but empty is not a successful column retrieval. Use no real network."""
import hashlib
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import test_acquire as fixtures
from test_automation import batch as b


class Binding(unittest.TestCase):
    def setUp(self):
        self.c=c=fixtures.Acquire()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.entry=b._city_transport
        self.item=b._acq_sample('transport')['items'][0]
        self.path=self.entry.rsplit('/',1)[0]+'/art/2026/art_'+'a'*32+'.html'
        self.title='绍兴市低空经济飞行保障模拟方案'
        self.nav='<a href="/index.html">低空经济政策导航</a><a href="/col/other/art/2026/art_2.html">低空经济模拟意见</a>'
        self.article=f'<li><a href="{self.path}">{self.title}</a></li>'

    def run_once(self,body,visible,*,bad=False):
        c=self.c
        def render(url,d,**kwargs):
            self.assertEqual(url,self.entry)
            d.mkdir()
            original=c.shell.encode()
            (d/'dom.txt').write_bytes(body.encode())
            (d/'text.txt').write_text('低空经济政策栏目',encoding='utf-8')
            (d/'response.bin').write_bytes(original)
            return dict(网页HTTP=200,异常='',成功=True,附件=[],待现场核=0,阻止请求=11,
                        可见条目=visible,渲染诊断={'组件请求':1},拦截分类={'RESOURCE':11},
                        DOM摘要='1'*64 if bad else hashlib.sha256(body.encode()).hexdigest(),
                        响应摘要=hashlib.sha256(original).hexdigest())
        c.send.side_effect=[c.answer(url=self.entry,data=c.shell)]
        with patch.dict(b._acq_run.__globals__,_browser_capture=render):
            report=c.request(self.item,runtime=True)
        self.assertEqual(c.send.call_count,1)
        checked=b._acq_run(SimpleNamespace(action='verify',folder=c.dest))
        self.assertEqual(checked['留存核对'],'通过')
        self.assertFalse(checked['允许自动归档'] or checked['末页确认'] or checked['已核新增入库数'])
        self.assertEqual(report['已发起'],2)
        return report,c.events[-1]

    def test_no_list_for_navigation_even_if_sealed(self):
        r,e=self.run_once(self.nav+'<script>render()</script>',[{'标题':'低空经济导航','链接':'https://jtj.sx.gov.cn/index.html'}])
        self.assertFalse(r['有可读结果'])
        self.assertEqual((e['结果'],e['记录数'],e['可见条目数']),('DYNAMIC',0,1))
        self.assertEqual(e['拦截分类'],{'RESOURCE':11})
        self.assertEqual(e['渲染诊断'],{'组件请求':1})

    def test_visible_intersection_and_candidates(self):
        r,e=self.run_once(self.nav+self.article,[{'标题':self.title,'链接':self.path}])
        self.assertTrue(r['有可读结果'])
        self.assertEqual((e['结果'],e['通用记录数'],e['记录数']),('LIST',2,1))
        rows,info=b._city_members((self.nav+self.article).encode(),self.entry)
        self.assertEqual(info['本栏文章数'],1)
        self.assertEqual([x['详情链接'] for x in rows if x['状态']=='候选'],[self.path])
        self.assertIn('CITY_MEMBERSHIP',[x['代码'] for x in rows])

    def test_no_visible_article(self):
        r,e=self.run_once(self.nav+self.article,[])
        self.assertFalse(r['有可读结果'])
        self.assertEqual((e['本栏核对']['本栏文章数'],e['记录数']),(1,0))
        rows,_=b._city_members(self.article.encode(),self.entry,[])
        self.assertEqual(rows[0]['代码'],'CITY_MEMBERSHIP')

    def test_changed_dom_is_not_a_readable_target(self):
        r,e=self.run_once(self.nav+self.article,[{'标题':self.title,'链接':self.path}],bad=True)
        self.assertFalse(r['有可读结果'])
        self.assertEqual(e['结果'],'PARSE')

    def test_source_restriction_takes_precedence(self):
        for code in ('CHALLENGE','REDIRECT'):
            self.assertEqual(b._acq_column(dict(结果=code),self.entry,b'invalid'),dict(结果=code))

    def test_single_host_and_static_inspect(self):
        c=self.c
        p=c.root/'I.json'
        b._acq_run(SimpleNamespace(action='sample',profile='transport',out=p))
        inp=b.read(p)
        self.assertEqual(inp['items'],[self.item])
        self.assertEqual(self.item['urls'],[self.entry])
        data=(self.nav+self.article).encode()
        raw=c.root/'private.bin'
        raw.write_bytes(data)
        result=b._acq_run(SimpleNamespace(action='inspect',input=raw,sha256=hashlib.sha256(data).hexdigest(),
                            page=self.entry,code='330600',keyword='低空',kind='栏目'))
        self.assertEqual((result['记录数'],result['通用记录数']),(1,2))
        self.assertFalse(result['允许自动归档'] or result['末页确认'])
        c.send.assert_not_called()
