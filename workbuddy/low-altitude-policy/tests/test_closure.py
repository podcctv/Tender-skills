"""Synthetic WorkBuddy, real CLI flow, no network requests."""
import json
import unittest
from pathlib import Path
import test_primary122
import test_cyclesearch

b=test_primary122.b


class Closure(unittest.TestCase):
    setUp=test_primary122.PrimaryDownload.setUp
    cmd=test_primary122.PrimaryDownload.cmd
    start=test_primary122.PrimaryDownload.start
    args=test_primary122.PrimaryDownload.args
    fetch=test_primary122.PrimaryDownload.fetch
    reply=test_primary122.PrimaryDownload.reply
    record=test_primary122.PrimaryDownload.record

    def status(self,status,net=0):
        view=self.cmd('closure')
        self.assertEqual(view['状态统计'],{status:1},view)
        self.assertEqual(view['净新增入库数'],net)
        self.assertEqual(view['明细'][0]['计入新增'],bool(net))
        for name in ('允许执行','允许上传','允许直接写表','允许提交','总表已更改'):
            self.assertFalse(view[name])
        text=json.dumps(view,ensure_ascii=False)
        for token in (self.info['原文链接'],self.ticket['采集号'],self.c.binding['节点'],str(self.folder)):
            self.assertNotIn(token,text)
        return view

    def ready(self):
        self.reply()
        receipt=self.fetch()
        return self.record(receipt)['新件版本']

    def test_each_transition_and_immutable_replay(self):
        self.assertEqual(self.status('待取件')['尝试数'],0)
        self.reply()
        receipt=self.fetch()
        active=self.status('已取待核')
        self.assertTrue(active['栏目在途'])
        self.assertEqual((active['工具取件数'],active['尝试数']),(1,0))
        version=self.record(receipt)['新件版本']
        verified=self.status('待归档')
        self.assertEqual((verified['合格新件数'],verified['尝试数']),(1,1))
        ticket,download=self.batch.send_one(version)
        node=self.f.remote.pop()
        self.status('待独立回读')
        self.f.remote.append(node)
        self.status('待核销')
        settled=self.h.s.solo('settle','--ticket',ticket,'--download',download,version=version)
        waiting=self.status('已核销待登记')
        self.assertIn('无表头单行18格',waiting['单写者流程'])
        identity=self.c.auto('queue',*self.f.local,'--event','index','--data',Path(settled['索引输入']))
        self.f.send('--packet',self.c.packet(identity,'登记'))
        self.c.auto('resume','--run',self.f.run)
        self.status('在册待复验')
        self.h.s.solo('verify','--download',download,version=version)
        before=self.status('闭环新增',1)
        self.assertEqual(self.status('闭环新增',1),before)
        self.get.assert_called_once()
        (self.path/'response.bin').write_bytes(b'changed after approval')
        self.status('暂停对账')

    def test_tampering_or_duplicate_file_blocks_new_credit(self):
        version=self.ready()
        self.batch.roundtrip(version)
        self.status('闭环新增',1)
        node=self.f.remote[0]
        self.f.remote.append(dict(node,文件标识='duplicate',远端路径=node['远端路径']+'.copy'))
        self.status('暂停对账')
        self.f.remote.pop()
        self.cmd('closure',snapshot={'远端文件':[]},reject=True)
        marker,=(self.folder/'logs').glob('intake-ok-*.json')
        marker.write_text('{}',encoding='utf-8')
        self.status('暂停对账')
        marker.unlink()
        self.status('在册待复验')

    def test_quarantined_download_does_not_count(self):
        self.reply()
        receipt=self.fetch()
        self.review['标题']='省级政策征求意见稿'
        self.assertEqual(self.record(receipt)['新件状态'],'隔离')
        result=self.status('隔离')
        self.assertEqual((result['工具取件数'],result['合格新件数']),(1,0))

    def test_non_pdf_success_does_not_count(self):
        self.reply(body=b'<html>generic response</html>',content='text/html')
        self.assertFalse(self.fetch()['已取得原件'])
        self.assertEqual(self.status('取件未通过')['工具取件数'],0)

    def test_limited_observation_never_counts_as_acquisition(self):
        args=test_cyclesearch.ColumnVisit.feed(self,self.ticket,HTTP状态=429,**{'Retry-After':'3600'})
        self.cmd('record',*args)
        out=self.status('受阻')
        self.assertEqual((out['尝试数'],out['工具取件数'],out['合格新件数']),(1,0,0))

    def test_existing_other_policy_same_hash_does_not_close_this_ticket(self):
        self.ready()
        target=b._closure_report.__globals__
        inner=target['_closure_item']
        def collision(*args):
            folder,binding,job,order,state,remote,rows,pin,cur=args
            other=dict(类型='原件',结果='other',数据=json.dumps({'文件':{'摘要值':pin['摘要值']}}))
            return inner(folder,binding,job,order,state,remote,[other,*rows],pin,cur)
        from unittest.mock import patch
        with patch.dict(target,_closure_item=collision):
            self.assertEqual(self.status('暂停对账')['明细'][0]['代码'],'INDEX_CONFLICT')
        self.status('待归档')
