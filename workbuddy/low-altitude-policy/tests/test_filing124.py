"""CLI with a local board, mocked official source, independent drive copy and real hash evidence."""
import unittest
import json
from unittest.mock import patch

import test_acquire
import test_cityflow as city
import test_issuedfile
from test_transport122 import Response

b=city.b


class Filing(unittest.TestCase):
    def setUp(self):
        self.x=x=city.CityFlow()
        self.addCleanup(x.doCleanups)
        x.setUp()
        self.href=test_issuedfile.CityIssuedFile.href
        self.detail=x.detail.replace('/main901.pdf',self.href.replace('&','&amp;')).replace(
            '<p>文号：'+x.number+'</p>','').replace('<p>发布机构：'+x.agency+'</p>','<p>来源：市交通运输局</p>')
        self.status=200
        self.data=x.pdf
        x.get.side_effect=self.send
        self.handoff=self.capture(x.listing)
        self.screen=self.preview()
        self.key=self.screen['首选目标号']
        self.assertTrue(self.key,self.screen)

    def capture(self,listing):
        c=test_acquire.Acquire()
        c.setUp()
        try:
            c.send.side_effect=[c.answer(self.x.entry,listing)]
            c.request(b._acq_sample('transport')['items'][0])
            target=self.x.c.root/'handoff'
            import shutil
            shutil.copytree(c.dest,target)
            return target
        finally:c.doCleanups()

    def preview(self,reject=False):
        return self.x.cmd('screen','--entry',self.x.entry,'--handoff',self.handoff,reject=reject)

    def send(self,req,*args,**kwargs):
        x=self.x
        self.assertEqual(req.get_method(),'GET')
        if x.get.call_count==1:
            self.assertEqual(req.full_url,x.page)
            body,mime,status=self.detail.encode(),'text/html; charset=utf-8',200
        else:
            self.assertEqual(x.get.call_count,2)
            self.assertEqual(req.full_url,x.origin+self.href)
            body,mime,status=self.data,'application/pdf',self.status
        return Response(req.full_url,body,status,[('Content-Type',mime),('Content-Length',str(len(body)))])

    def scout(self,*extra,reject=False,key=None):
        return self.x.scout('--target-key',key or self.key,'--handoff',self.handoff,
                            '--allow-public-file',*extra,reject=reject)

    def test_one_verified_addition(self):
        x=self.x
        initial=(x.folder/'results.json').read_bytes()
        self.assertEqual(self.screen['待查数'],1)
        self.assertFalse(self.screen['已联网'])
        x.get.assert_not_called()
        info=self.scout()
        self.assertTrue(info['已取得原件'],info)
        self.assertIn('本件文号',info['待核'])
        self.scout(reject=True)
        pre=x.qualify()
        self.assertTrue(pre.get('核验号'),pre)
        self.assertFalse(pre['允许上传'])
        x.qualify('--confirm-public','--expect','a'*64,reject=True)
        final=x.qualify('--confirm-public','--expect',pre['核验号'])
        pkt=b.read(x.folder/final['新件输入'])
        self.assertEqual(pkt['详情链接'],pkt['原文链接'])
        self.assertEqual(pkt['本件文号'],x.number)
        outcome=x.cmd('record','--record',final['尝试输入'],'--discovery',final['新件输入'])
        self.assertEqual(outcome['新件状态'],'已核待归档',outcome)
        self.assertEqual(x.cmd('closure')['净新增入库数'],0)
        x.batch.roundtrip(outcome['新件版本'])
        for _ in range(2):
            done=x.cmd('closure')
            self.assertEqual(done['净新增入库数'],1,done)
            self.assertEqual(done['状态统计'],{'闭环新增':1})
        self.assertEqual(self.preview()['待查数'],0)
        self.assertEqual(len(x.f.remote),1)
        self.assertEqual(list(x.batch.drive.values()),[x.pdf])
        self.assertIn('/国家/浙江省/绍兴市/'+x.title+'/',x.f.remote[0]['远端路径'])
        self.assertEqual(x.get.call_count,2)
        self.assertEqual((x.folder/'results.json').read_bytes(),initial)
        for value in [self.screen,info,pre,final,pkt,done,x.c.sheet.read_text('utf-8-sig')]:
            self.assertNotIn('FIXTURE_NEVER_LOG',str(value))

    def test_missing_status_holds_even_with_number(self):
        x=self.x
        self.detail=self.detail.replace('<p>有效性：现行有效</p>','')
        self.assertTrue(self.scout()['已取得原件'])
        info=x.qualify()
        self.assertEqual(info['代码'],'CITY_VALIDITY')
        self.assertEqual(info['首页线索']['文号线索'],x.number)
        self.assertNotIn('新件输入',info)
        x.cmd('record','--record',info['尝试输入'])
        self.assertEqual(x.cmd('closure')['净新增入库数'],0)
        self.assertEqual(self.preview()['待查数'],0)
        x.h.no_ticket()

    def test_bad_target_and_mixed_mode(self):
        self.scout(key='a'*64,reject=True)
        self.scout('--supplement-only',reject=True)
        self.scout('--allow-gateway',reject=True)
        self.x.scout('--handoff',self.handoff,'--target-key',self.key,reject=True)
        (self.handoff/'raw/001.bin').write_bytes(b'changed')
        self.scout(reject=True)
        self.x.get.assert_not_called()

    def test_403(self):
        self.status=403
        result=self.scout()
        self.assertFalse(result['已取得原件'])
        self.assertEqual(result['结果'],'受阻')
        self.x.cmd('record','--record',result['尝试输入'])
        self.assertEqual(self.x.cmd('closure')['净新增入库数'],0)
        self.assertEqual(self.x.get.call_count,2)

    def test_swapped_response(self):
        info=self.scout()
        (self.x.folder/info['原件路径']).with_name('response.bin').write_bytes(b'altered')
        self.x.qualify(reject=True)
        self.x.h.no_ticket()

    def test_sibling_and_scope(self):
        self.assertTrue(b._filing_selftest()['离线通过'])
        self.detail=self.detail.replace(self.x.title,'绍兴市低空经济其他政策办法')
        info=self.scout()
        self.assertFalse(info['已取得原件'])
        self.assertEqual(self.x.get.call_count,1)
        self.x.h.no_ticket()

    def test_container_is_only_a_supplement(self):
        x=self.x
        saved=b._filing_inventory
        r=dict(标题=x.title,本件文号=x.number,原件定位='市政府公报 第十一期',公开归档=True,发文地区=b._municipal_table)
        def inventory(*args):
            local,team=saved(*args)
            return local+[r],team
        with patch.dict(b._filing_screen.__globals__,_filing_inventory=inventory):
            pre=self.preview()
            self.assertEqual((pre['待查数'],pre['补件待核数']),(0,1))
            key=pre['首选目标号']
            self.assertNotEqual(key,self.key)
            self.scout(reject=True)
            self.scout(key=key,reject=True)
            x.get.assert_not_called()
            result=self.scout('--supplement-only',key=key)
            self.assertTrue(result['仅补查'])
            info=x.qualify()
            self.assertEqual(info['代码'],'CITY_SUPPLEMENT')
            self.assertNotIn('核验号',info)
            x.qualify('--confirm-public','--expect','b'*64,reject=True)
            x.cmd('record','--record',info['尝试输入'])
            self.assertEqual(x.cmd('closure')['净新增入库数'],0)
            self.assertFalse(x.f.remote)

    def test_number_must_be_nonempty(self):
        new=dict(标题=self.x.title,本件文号='')
        old=dict(标题='绍兴市低空经济模拟意见',本件文号='无文号')
        self.assertFalse(b._filing_match(new,old))
        self.assertTrue(b._filing_match(dict(new,本件文号=self.x.number),dict(old,本件文号=self.x.number)))
        self.assertTrue(b._filing_match(new,dict(old,标题=self.x.title)))

    def test_equal_public_urls_require_a_sealed_download(self):
        x=self.x
        self.scout()
        pre=x.qualify()
        final=x.qualify('--confirm-public','--expect',pre['核验号'])
        # Simulate a lost response after the local review, before attempting queue registration.
        (x.folder/b.read(x.folder/final['新件输入'])['原件路径']).with_name('response.bin').unlink()
        out=x.cmd('record','--record',final['尝试输入'],'--discovery',final['新件输入'])
        self.assertEqual(out['新件状态'],'隔离',out)
        x.h.no_ticket()
