"""Offline owner workflow including real byte copies and row authorization. No live write."""
from datetime import timedelta
import json
import unittest
import test_cycle
from test_discoverycheck import _discovery_example

b=test_cycle.b


class NewPolicy(unittest.TestCase):
    setUp=test_cycle.Cycle.setUp
    cmd=test_cycle.Cycle.cmd
    start=test_cycle.Cycle.start
    args=('--new-limit','1','--source-host','example.gov.cn','--backlog','0','--group','S0001','--max-attempts','1')

    def find(self,n='901',change=None,*,reject=False,lookup=True):
        ticket=self.cmd('take')
        self.assertTrue(ticket['允许采集'])
        job=self.c.board('show')['最新任务'][0]
        item,review,_=_discovery_example(self.folder,job,'V'+n)
        item.update(编号=ticket['编号'],子任务号=ticket['子任务号'])
        if lookup and not reject and 'example.gov.cn' in ticket['来源主机'] and ticket['新件剩余']:
            before='logs/k'+n+'.json'
            info={k:review[k] for k in ('标题','本件文号','制发机关','发文地区','原文链接','详情链接')}
            b.write(self.folder/before,dict(info,采集号=ticket['采集号']))
            self.assertTrue(self.cmd('lookup','--candidate',before)['可核对主件'])
        if change:change(review,item)
        source=dict(范围号=ticket['范围号'],采集号=ticket['采集号'],记录=[item])
        visit='logs/v'+n+'.json'
        rel='logs/d'+n+'.json'
        b.write(self.folder/visit,source)
        b.write(self.folder/rel,review)
        return self.cmd('record','--record',visit,'--discovery',rel,reject=reject)

    def test_complete(self):
        initial=(self.folder/'results.json').read_bytes()
        view=self.start(*self.args)
        self.assertEqual(view['本轮调度']['新件上限'],1)
        outcome=self.find()
        self.assertEqual(outcome['新件状态'],'已核待归档',outcome)
        self.assertTrue(outcome['已登记'] and outcome['已释放'])
        self.assertFalse(outcome['允许上传'])
        vid=outcome['新件版本']
        queue=self.cmd('next')
        self.assertEqual((queue['动作'],queue['下一件']),('归档',vid))
        self.assertEqual(queue['本轮调度']['累计已查'],1)
        self.assertEqual(self.cmd('export','--out',self.c.root/'early.json')['已导出新件'],0)
        self.batch.roundtrip(vid)
        self.assertFalse(self.c.auto('resume','--run',self.f.run)['允许开工'])
        done=self.cmd('report')
        self.assertEqual(done['动作'],'收尾')
        self.assertEqual((done['已复验数'],done['新件已复验'],len(self.f.remote)),(1,1,1))
        self.assertEqual(done['新件明细'][0]['尝试记录号'],outcome['尝试记录号'])
        out=self.c.root/'combined.json'
        self.assertEqual(self.cmd('export','--out',out)['已导出新件'],1)
        merged=b.read(out)
        self.assertEqual(merged['文件版本'][-1]['版本号'],vid)
        self.assertEqual(merged['本指令新件'][0]['索引记录号'],done['新件明细'][0]['索引记录号'])
        self.assertEqual((self.folder/'results.json').read_bytes(),initial)
        self.assertEqual(self.cmd('export','--history','--out',self.c.root/'series.json')['已导出新件'],1)
        self.h.s.solo('authorize','--ticket','0'*32,version=vid,reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'],1)

    def test_legacy_zero_does_not_expand(self):
        self.start('--group','S0001','--backlog','0')
        self.find(reject=True)
        self.assertFalse(b.read(self.folder/'续查/任务进度.json')['尝试记录'])
        self.assertTrue(self.cmd('release')['已释放'])
        self.assertEqual(self.cmd('report')['批准数'],0)
        self.h.no_ticket()

    def test_approval_seals_hosts_and_limit(self):
        self.assertTrue(self.c.cli('cycle','newtest')['离线通过'])
        for pair in [('--new-limit','1'),('--source-host','example.gov.cn'),
                     ('--new-limit','1','--source-host','*.gov.cn'),
                     ('--new-limit','21','--source-host','example.gov.cn')]:
            self.cmd('preview','--group','S0001',*pair,reject=True)
        old=self.cmd('preview',*self.args)
        self.cmd('stage',*self.args,'--source-host','different.gov.cn','--human','--expect',old['清单号'],
                 '--out',self.h.delta,reject=True)
        self.assertFalse(self.h.delta.exists())

    def test_invalid_evidence_isolated_then_next_group(self):
        self.start(*self.args[:-2],'--group','S0002')
        bad=self.find(change=lambda r,_:r['逐项核验'].update(允许公开=False))
        self.assertEqual((bad['新件状态'],bad['新件代码']),('隔离','NEW_REVIEW'))
        self.assertTrue(bad['已登记'] and bad['已释放'])
        step=self.cmd('next')
        self.assertEqual(step['下一编号'],'检索日志:S0002')
        self.assertEqual(step['本轮调度']['新件已用'],0)
        self.assertEqual(step['预筛隔离'][-1]['代码'],'NEW_REVIEW')
        good=self.find('902')
        self.assertEqual(good['新件状态'],'已核待归档')
        self.batch.roundtrip(good['新件版本'])
        self.assertEqual(len(self.f.remote),1)
        self.assertEqual(self.cmd('report')['新件已复验'],1)

    def test_unapproved_host_never_archives(self):
        self.start('--source-host','elsewhere.gov.cn','--new-limit','1',*self.args[4:])
        result=self.find()
        self.assertEqual(result['新件代码'],'NEW_HOST')
        self.assertFalse(result['允许上传'])
        self.assertEqual(self.cmd('next')['动作'],'收尾')
        view=self.c.auto('resume','--run',self.f.run)
        self.assertFalse(view['允许开工'])
        self.assertIn('NEW_HOST',[x['代码'] for x in view['归档隔离']])
        self.h.no_ticket()

    def test_changed_page_before_send(self):
        self.start(*self.args)
        vid=self.find()['新件版本']
        plan=self.cmd('next','--plan')['单件计划']
        html=self.folder/'evidence/notice901.html'
        old=html.read_bytes()
        html.write_bytes(old+b' ')
        self.h.s.solo('authorize','--ticket',plan['查重运行号'],version=vid,reject=True)
        self.assertEqual(self.cmd('next')['本批隔离数'],1)
        html.write_bytes(old)
        self.assertEqual(self.cmd('next')['动作'],'收尾')
        self.h.no_ticket()

    def test_changed_review_after_send(self):
        self.start(*self.args)
        vid=self.find()['新件版本']
        ticket,download=self.batch.send_one(vid)
        (self.folder/'logs/d901.json').write_text('{}',encoding='utf8')
        self.assertEqual(self.cmd('next')['动作'],'暂停对账')
        self.h.s.solo('settle','--ticket',ticket,'--download',download,version=vid,reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'],0)
        self.assertEqual(len(self.f.remote),1)

    def test_limits_keep_separate_counters(self):
        self.start(*self.args[:-2],'--group','S0002')
        vid=self.find()['新件版本']
        self.batch.roundtrip(vid)
        second=self.find('902')
        self.assertEqual(second['新件状态'],'待另批')
        after=self.cmd('next')
        self.assertEqual(after['本轮调度']['新件已用'],1)
        self.assertEqual(after['动作'],'收尾')
        self.assertEqual(after['新件已复验'],1)
        self.assertEqual(self.c.board('show')['当前原件索引数'],1)

    def test_expired_original_ticket_allows_only_reconciliation(self):
        import test_crossrun
        self.start(*self.args,'--hours','1')
        vid=self.find()['新件版本']
        ticket,download=self.batch.send_one(vid)
        test_crossrun.CrossRun.restart(self)
        self.assertEqual(self.cmd('next','--plan')['单件计划']['原运行号'],ticket)
        self.h.s.solo('authorize','--ticket',ticket,version=vid,reject=True)
        ack=self.h.s.solo('settle','--ticket',ticket,'--download',download,version=vid)
        packet=self.c.auto('queue',*self.f.local,'--event','index','--data',ack['索引输入'])
        row=self.f.send('--packet',self.c.packet(packet,'登记'))
        self.assertTrue(self.c.auto('resume','--run',self.f.run)['允许开工'])
        self.assertEqual(self.h.s.solo('verify','--download',download,version=vid)['记录号'],row['记录号'])
        self.assertEqual(self.cmd('report')['新件已复验'],1)
        self.assertEqual(len(self.f.remote),1)

    def test_first_ticket_remains_visible_until_new_order(self):
        self.start(*self.args,'--hours','1')
        self.find()
        self.assertTrue(self.c.auto('finish','--run',self.f.run,'--pause-reason','用户暂停')['已结束'])
        self.c.now+=timedelta(minutes=181)
        tick=self.c.tick()
        self.assertFalse(tick['允许开工'])
        self.assertFalse(tick.get('待投递或核对'))
        self.assertEqual(self.cmd('report')['未结数'],1)
        self.assertTrue(self.cmd('preview',*self.args)['可签发'])
        self.h.no_ticket()

    def test_lookup_before_download_does_not_spend_or_upload(self):
        self.start(*self.args)
        t=self.cmd('take')
        info=dict(采集号=t['采集号'],标题='演示归档办法',本件文号='样例〔2024〕2号',制发机关='演示机关',
                  发文地区='示例省/演示市',详情链接='https://example.gov.cn/detail.html',
                  原文链接='https://example.gov.cn/demo.pdf')
        def lookup(name,eligible,**changes):
            rel='logs/'+name+'.json'
            b.write(self.folder/rel,dict(info,**changes))
            ans=self.cmd('lookup','--candidate',rel)
            self.assertEqual(ans['可核对主件'],eligible)
            self.assertFalse(ans['允许上传'] or ans['已释放'])
        lookup('same',False)
        lookup('changed',False,原文链接='https://example.gov.cn/update.pdf')
        lookup('missing',True,标题='新市级低空经济发展实施方案',本件文号='演〔2024〕5号',原文链接='https://example.gov.cn/fresh.pdf')
        self.assertEqual(self.cmd('report')['本轮调度']['累计已查'],0)
        self.assertTrue(self.cmd('release')['已释放'])


    def test_missing_precheck_cannot_promote(self):
        self.start(*self.args)
        answer=self.find(lookup=False)
        self.assertEqual(answer['新件代码'],'NEW_LOOKUP')
        self.assertTrue(answer['已登记'])
        self.assertEqual(self.cmd('next')['动作'],'收尾')
        self.assertEqual(self.cmd('report')['新件统计'],{'隔离':1})
        self.h.no_ticket()

    def test_prior_verified_export_is_not_new_authority(self):
        self.start(*self.args,'--hours','1')
        self.batch.roundtrip(self.find()['新件版本'])
        self.assertTrue(self.c.auto('finish','--run',self.f.run)['已结束'])
        self.c.now+=timedelta(minutes=75)
        args=('--backlog','0','--group','S0002')
        preview=self.cmd('preview',*args)
        delta=self.c.root/'next.csv'
        self.cmd('stage',*args,'--expect',preview['清单号'],'--human','--out',delta)
        self.f.send('--delta',delta,'--human')
        self.assertEqual(self.cmd('export','--out',self.c.root/'current.json')['已导出新件'],0)
        self.assertEqual(self.cmd('export','--history','--out',self.c.root/'both.json')['已导出新件'],1)
        self.assertEqual(self.cmd('report')['批准数'],0)
