"""Offline replay of sealed acquisition output. No renderer, credentials or public requests."""
from datetime import datetime, timedelta, timezone
import hashlib
import os
import unittest
from unittest.mock import patch

import test_acquire as fixtures
from test_automation import batch as b


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class ColumnHandoff(unittest.TestCase):
    def setUp(self):
        self.c=c=fixtures.Acquire()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.now=datetime(2027,1,2,10,0,0,tzinfo=timezone(timedelta(hours=8)))
        clock=patch.object(b,'_board_time',return_value=self.now)
        self.clock=clock.start()
        self.addCleanup(clock.stop)
        self.item=b._acq_sample('transport')['items'][0]
        self.entry=b._city_transport
        self.url=self.entry.rsplit('/',1)[0]+'/art/2026/art_'+'4'*32+'.html'
        self.title='绍兴市低空经济模拟办法'
        self.article=f'<a href="{self.url}">{self.title}</a>'
        self.nav='<a href="/index.html">低空经济导航</a>'
        self.other='https://jtj.sx.gov.cn/index.html'
        self.body='<div>'+self.nav+self.article+'</div>'
        self.visible=[dict(标题='低空经济导航',链接=self.other),dict(标题=self.title,链接=self.url)]

    def capture(self,render=True,body=None,visible=None,text=None):
        c=self.c
        body=self.body if body is None else body
        rows=self.visible if visible is None else visible
        def chromium(url,d,**kwargs):
            d.mkdir()
            source=c.shell.encode()
            dom=body.encode()
            data=(text or '低空经济导航\n'+self.title).encode()
            (d/'response.bin').write_bytes(source)
            (d/'dom.txt').write_bytes(dom)
            (d/'text.txt').write_bytes(data)
            (d/'unit0.bin').write_bytes(dom)
            units=[dict(网址='https://jtj.sx.gov.cn/api-gateway/publish/front/build/unit',
                        路径='unit0.bin',摘要值=sha(dom),大小=len(dom))]
            log=dict(网页HTTP=200,状态='已取渲染结果，未取附件',时间='2027-01-02T02:00:00.150Z',
                     阻止请求=3,拦截分类={'RESOURCE':3},渲染诊断=dict(组件脚本声明=1,组件脚本加载=1,
                     组件请求=1,组件放行=1,组件非GET=0,脚本错误=0),动态响应=units,响应摘要=sha(source),
                     DOM摘要=sha(dom),可见文本摘要=sha(data),有可见文本=True,待现场核=0)
            b.write(d/'结果.json',log)
            b.write(d/'可见条目.json',rows)
            b.write(d/'候选.json',dict(页面=url,导航=[self.other,self.url],附件=[],待现场核=0,可见条目=rows))
            return dict(log,异常='',成功=True,附件=[],可见条目=rows)
        c.send.side_effect=[c.answer(self.entry,c.shell if render else body)]
        with patch.dict(b._acq_run.__globals__,_browser_capture=chromium):
            c.request(self.item,runtime=render)
        return c.dest

    def reseal(self,d):
        files=b._acq_files(d)
        b._fetchpublic_save(d/'seal.json',dict(files=files,sha256=b._fp(files)))
        b._acq_verify(d)

    def reject(self,d,entry=None):
        with self.assertRaisesRegex(ValueError,'^CITY_HANDOFF ') as error:
            b._handoff_open(d,entry or self.entry)
        self.assertNotIn('PRIVATE',str(error.exception))
        self.assertNotIn(str(d),str(error.exception))

    def test_static_and_rendered_replay_no_network_or_changes(self):
        for render in (False,True):
            d=self.capture(render)
            before=b._acq_files(d)
            seal=b._acq_verify(d)[-1]
            raw,rows,proof=b._handoff_open(d,self.entry)
            self.assertEqual(raw,self.body.encode())
            self.assertEqual(rows,self.visible[1:] if render else None)
            self.assertEqual(proof,dict(栏目封签=seal,栏目摘要=sha(raw),读取时间=self.now.isoformat(),可见本栏数=1))
            self.assertEqual(b._acq_files(d),before)
            self.assertEqual(b._acq_verify(d)[-1],seal)
        self.assertEqual(self.c.send.call_count,2)

    def test_stale_and_future(self):
        d=self.capture()
        self.clock.return_value=self.now+timedelta(seconds=86399)
        b._handoff_open(d,self.entry)
        for delta in (-1,86400):
            self.clock.return_value=self.now+timedelta(seconds=delta)
            with self.assertRaisesRegex(ValueError,'^CITY_STALE '):
                b._handoff_open(d,self.entry)

    def test_static_and_dynamic_shell_and_missing_visible_intersection(self):
        self.reject(self.capture(False,body=self.nav))
        self.reject(self.capture(body=self.nav+'<script>empty()</script>',visible=self.visible[:1]))
        self.reject(self.capture(visible=self.visible[:1]))
        self.reject(self.capture(body=self.body+self.article.replace(self.title,'低空冲突标题')))
        self.reject(self.capture(visible=[dict(链接=self.url,标题='绍兴市低空经济另一个名字')]))
        self.reject(self.capture(text='低空经济导航'))
        self.reject(self.capture(text='请先登录 '+self.title))

    def test_changed_directory_entry_and_alias(self):
        d=self.capture()
        self.reject(d,self.entry+'?PRIVATE=1')
        self.reject(d/'raw'/'..')
        p=d/'B002/dom.txt'
        p.write_bytes(self.nav.encode())
        self.reject(d)
        self.reseal(d)
        self.reject(d)
        d=self.capture(False)
        (d/'extra').write_bytes(b'PRIVATE')
        self.reseal(d)
        self.reject(d)

    def test_sealed_hard_link(self):
        d=self.capture(False)
        try:os.link(d/'raw/001.bin',d.parent/'alias')
        except OSError:self.skipTest('No hard links on this filesystem')
        self.reject(d)

    def test_resealed_false_events(self):
        d=self.capture()
        path=d/'attempts.json'
        for i,patches in (
                (0,{'Retry-After':'1'}),(0,{'等待值异常':True}),(0,{'工具':'内置Chromium'}),
                (0,{'发起时间':'2027-01-02T10:00:01+08:00'}),(0,{'开始':'2027-01-02T10:00:00'}),
                (1,{'网址':self.entry+'?PRIVATE=1'}),(1,{'暂停同站':True}),(1,{'最早复查':'需人工确认'}),
                (1,{'HTTP':429}),(1,{'DOM摘要':'3'*64}),(1,{'异常':'TIMEOUT'}),(1,{'目标':'fake'}),
                (1,{'记录数':True}),(1,{'工具':'HTTPS'}),(1,{'跳转主机':'PRIVATE'})):
            with self.subTest(i=i,fields=patches):
                rows=[dict(e) for e in self.c.events]
                rows[i].update(patches)
                b._fetchpublic_save(path,rows)
                self.reseal(d)
                self.reject(d)

    def test_resealed_false_summary_or_capture(self):
        d=self.capture()
        for rel,field,value in (
                ('summary.json','历史凭据',['a'*64]),
                ('summary.json','暂停来源',{'jtj.sx.gov.cn':'需人工确认'}),
                ('summary.json','授权主机',['jtj.sx.gov.cn','www.sx.gov.cn']),
                ('summary.json','核准摘要','0'*64),('B002/候选.json','可见条目',self.visible[:1]),
                ('B002/结果.json','时间','2027-01-02T02:05:00.000Z'),
                ('B002/结果.json','Retry-After','60'),('B002/结果.json','网页HTTP',403),
                ('B002/结果.json','异常','ACCESS_CHALLENGE')):
            with self.subTest(file=rel,field=field):
                before=(d/rel).read_bytes()
                b._fetchpublic_save(d/rel,dict(b.read(d/rel),**{field:value}))
                self.reseal(d)
                self.reject(d)
                (d/rel).write_bytes(before)
        b._fetchpublic_save(d/'queue.json',[])
        self.reseal(d)
        self.reject(d)

    def test_resealed_dynamic_response_changed_or_out_of_scope(self):
        d=self.capture()
        unit=d/'B002/unit0.bin'
        unit.write_bytes(b'changed')
        self.reseal(d)
        self.reject(d)
        d=self.capture()
        for file in ('B002/结果.json','attempts.json'):
            body=b.read(d/file)
            record=body[1] if isinstance(body,list) else body
            record['动态响应'][0]['网址']+='?PRIVATE=1'
            b._fetchpublic_save(d/file,body)
        self.reseal(d)
        self.reject(d)

    def test_changed_plan_resealed_with_new_summary(self):
        d=self.capture()
        plan=b.read(d/'plan.json')
        plan['items'][0]['group']='Q-C06'
        b._fetchpublic_save(d/'plan.json',plan)
        summary=b.read(d/'summary.json')
        summary.update(b._acq_plan(plan,['jtj.sx.gov.cn']))
        b._fetchpublic_save(d/'summary.json',summary)
        self.reseal(d)
        self.reject(d)
