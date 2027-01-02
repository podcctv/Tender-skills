"""Local intake planning and review, including an independent native text extraction."""
import hashlib
import unittest
from pathlib import Path
from unittest.mock import patch

import test_cityflow as city
b=city.b


class Screen(unittest.TestCase):
    def setUp(self):
        self.c=c=city.CityFlow()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.source=c.c.root/'scraped.txt'
        self.source.write_bytes(c.listing.encode())
        self.sha=hashlib.sha256(self.source.read_bytes()).hexdigest()

    def test_saved_list_cannot_sign_or_take(self):
        c=self.c
        args=('--input',self.source,'--sha256',self.sha)
        a=c.c.cli('acquire','shortlist','--kind','栏目','--page',c.entry,*args)
        self.assertEqual(a['候选数'],1)
        self.assertFalse(a['允许上传'] or a['末页确认'])
        info=c.cmd('screen','--entry',c.entry,*args)
        self.assertEqual(info['待查数'],1)
        self.assertFalse(info['允许签发'] or info['允许采集'] or info['已联网'])
        self.source.write_bytes(b'changed')
        c.cmd('screen','--entry',c.entry,*args,reject=True)
        c.get.assert_not_called()

    def test_dedup_and_scope(self):
        c=self.c
        m=dict(来源主机=['jtj.sx.gov.cn'],起始次数={})
        team=dict(索引={'index':dict(标题=c.title)})
        matrix,ready=b._city_vote(c.folder,None,m,team,b.read(c.folder/'plan.json'),self.source.read_bytes(),c.entry)
        self.assertFalse(ready)
        self.assertEqual({x['代码'] for x in matrix},{'CITY_EXISTING','CITY_REGION'})
        c.get.assert_not_called()

    def test_local_detail_and_holds(self):
        c=self.c
        for text in (c.detail,c.detail.replace('文号：','引用文号：')):
            data=text.encode()
            self.source.write_bytes(data)
            item=c.c.cli('acquire','shortlist','--page',c.page,'--input',self.source,'--kind','详情',
                         '--sha256',hashlib.sha256(data).hexdigest())
            self.assertEqual(item.get('本件文号'),c.number if text==c.detail else None)
            self.assertNotIn('原文链接',item)
        c.get.assert_not_called()

    def test_gate_with_native_pdf_extractor_when_installed(self):
        c=self.c
        if not Path('/usr/bin/pdftotext').is_file():
            self.assertTrue(c.c.cli('cycle','citytest')['离线通过'])
            return
        c.serve()
        self.assertTrue(c.scout()['已取得原件'])
        args=('--run',c.f.run,'--pdftotext','/usr/bin/pdftotext')
        preview=c.cmd('qualify',*args)
        self.assertTrue(preview.get('核验号'),preview)
        self.assertFalse(preview.get('新件输入'))
        ready=c.cmd('qualify',*args,'--expect',preview['核验号'],'--confirm-public')
        rec=c.cmd('record','--record',ready['尝试输入'],'--discovery',ready['新件输入'])
        self.assertEqual(rec['新件状态'],'已核待归档',rec)
        c.batch.roundtrip(rec['新件版本'])
        self.assertEqual(c.cmd('closure')['净新增入库数'],1)

    def test_429_preserves_wait_and_never_launches_browser(self):
        c=self.c
        c.get.side_effect=[city.Response(c.entry,b'retry',429,[('Retry-After','120')])]
        with patch.dict(b._city_run.__globals__,_browser_capture=lambda *args,**kw:self.fail()):
            item=c.scout('--node','node','--core','core','--chromium','built-in')
        self.assertEqual(item['代码'],'LIMITED')
        self.assertEqual(b.read(c.folder/item['尝试输入'])['记录'][0]['Retry-After'],'120')
        c.failed_visit(item,1)
