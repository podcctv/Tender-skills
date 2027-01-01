"""One client, simulated fresh sheet and directory, and synthetic HTTPS observations."""
import json
from datetime import timedelta
import unittest
from unittest.mock import patch

import test_cycle

b = test_cycle.b


class ColumnVisit(unittest.TestCase):
    setUp = test_cycle.Cycle.setUp
    cmd = test_cycle.Cycle.cmd
    start = test_cycle.Cycle.start

    def feed(self,ticket,**changes):
        item=dict(编号=ticket['编号'],方法='政府公开栏目',结果='受阻',原因='HTTP 429',
                  网址='https://example.gov.cn/list',下一步='等待窗口后核验',证据='evidence/probe.txt')
        item.update(changes)
        if not (self.folder/'evidence/probe.txt').exists():
            (self.folder/'evidence/probe.txt').write_bytes(b'HTTP/1.1 429 Too Many Requests\r\nRetry-After: 3600\r\n')
        obj=dict(范围号=ticket['范围号'],采集号=ticket['采集号'],记录=[item])
        (self.folder/'logs/observation.json').write_text(json.dumps(obj),encoding='utf-8')
        return '--record','logs/observation.json'

    def journal(self):
        return b.read(self.folder/'续查/任务进度.json')

    def test_collect_once_with_embargo_and_no_replay(self):
        self.start('--group','S0001','--backlog','0')
        before={name:(self.folder/name).read_bytes() for name in ('plan.json','results.json','栏目任务.json')}
        self.assertEqual(self.cmd('next')['动作'],'采集')
        ticket=self.cmd('take')
        self.assertTrue(ticket['允许采集'])
        self.assertNotIn('令牌',str(ticket))
        repeat=self.cmd('take')
        self.assertFalse(repeat['允许采集'])
        self.assertNotIn('采集号',repeat)
        feed=self.feed(ticket,HTTP状态=429,**{'Retry-After':'3600'})
        answer=self.cmd('record',*feed)
        self.assertTrue(answer['已登记'] and answer['已释放'])
        self.assertFalse(answer['允许采集'] or answer['允许上传'] or answer['待审核入库'])
        info=self.cmd('next')['本轮调度']
        self.assertEqual((info['本轮已查'],info['累计已查'],info['检索调度']['等待数']),(1,1,1))
        self.assertEqual(b._board_deadline(info['检索调度']['最早重试时间']),self.c.now+timedelta(hours=1))
        self.cmd('record',*feed,reject=True)
        records=self.journal()['尝试记录'][ticket['编号']]
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['记录号'],answer['尝试记录号'])
        self.assertEqual(records[0]['摘要值'],b.file_facts(self.folder,'evidence/probe.txt')['摘要值'])
        self.assertTrue(b._evidencecare_match(self.folder,records[0],scope=ticket['范围号']))
        self.assertEqual(before,{name:(self.folder/name).read_bytes() for name in before})

    def test_only_current_grant_can_append(self):
        self.start('--group','S0001','--backlog','0')
        old=self.cmd('take')
        self.assertTrue(self.cmd('release')['已释放'])
        self.assertFalse(self.cmd('release')['已释放'])
        ticket=self.cmd('take')
        self.assertNotEqual(old['采集号'],ticket['采集号'])
        self.cmd('record',*self.feed(old),reject=True)
        for changes in [dict(编号='检索日志:S0002'),dict(子任务号='C1'),dict(证据='logs/team.json'),
                        dict(网址='http://example.org/'),dict(HTTP状态=403,结果='进展'),dict(登记时间='2026-01-01')]:
            self.cmd('record',*self.feed(ticket,**changes),reject=True)
        self.assertFalse(self.journal()['尝试记录'])
        self.assertTrue(self.cmd('release')['已释放'])

    def test_old_run_lease_is_not_adopted_or_stolen(self):
        self.start('--group','S0001','--backlog','0')
        old=self.cmd('take')
        self.assertTrue(self.c.auto('finish','--run',self.f.run,'--pause-reason','用户暂停')['已结束'])
        later=self.c.tick()
        self.assertNotEqual(later['运行号'],self.f.run)
        self.f.run=later['运行号']
        self.assertFalse(self.cmd('take')['允许采集'])
        self.cmd('release',reject=True)
        self.cmd('record',*self.feed(old),reject=True)
        with patch('time.time',return_value=old['到期']+1):
            ticket=self.cmd('take')
            self.assertTrue(ticket['允许采集'])
            self.assertNotEqual(ticket['采集号'],old['采集号'])
            self.assertTrue(self.cmd('release')['已释放'])
        self.assertFalse(self.journal()['尝试记录'])

    def test_scope_and_progress_handoff(self):
        self.start('--all-groups','--backlog','0')
        self.f.collab('take','--kind','栏目','--key',b._fp(['栏目','示例省/演示市']),
                      '--run','1'*32,reject=True)
        ticket=self.cmd('take')
        content=self.folder/'evidence/probe.txt'
        content.write_text('虚构公开栏目演练，尚需进一步核验。',encoding='utf-8')
        answer=self.cmd('record',*self.feed(ticket,原因='新线索',结果='进展'))
        self.assertTrue(answer['已释放'] and answer['待审核入库'])
        self.assertFalse(answer['已认定检索完成'])
        second=self.cmd('take')
        self.assertNotEqual(ticket['编号'],second['编号'])
        self.cmd('record',*self.feed(second),reject=True)
        self.assertTrue(self.cmd('release')['已释放'])
        self.assertEqual(len(self.journal()['尝试记录']),1)
        self.assertFalse(self.f.remote)

    def test_mutation_after_take_stops_record(self):
        self.start('--group','S0001','--backlog','0')
        ticket=self.cmd('take')
        path=self.folder/'results.json'
        original=path.read_bytes()
        path.write_bytes(original+b'\n')
        self.cmd('record',*self.feed(ticket),reject=True)
        self.assertFalse(self.journal()['尝试记录'])
        self.assertTrue(self.cmd('release')['已释放'])

    def test_finish_existing_observation_during_shutdown_margin(self):
        self.start('--group','S0001','--backlog','0')
        left=self.cmd('next')['有效余秒']
        self.c.now+=timedelta(seconds=left-130)
        ticket=self.cmd('take')
        self.assertTrue(ticket['允许采集'])
        self.c.now+=timedelta(seconds=15)
        self.assertEqual(self.cmd('next')['动作'],'收尾')
        self.assertTrue(self.cmd('record',*self.feed(ticket))['已登记'])

    def test_alternate_archive_search_then_archive(self):
        self.start('--group','S0001','--per-run','2','--max-attempts','1')
        self.assertEqual(self.cmd('next')['动作'],'归档')
        self.batch.roundtrip('V002')
        self.assertEqual(self.cmd('next')['下一编号'],'检索日志:S0001')
        ticket=self.cmd('take')
        self.assertTrue(self.cmd('record',*self.feed(ticket))['已释放'])
        self.batch.roundtrip('V005')
        final=self.cmd('report')
        self.assertEqual(final['动作'],'收尾')
        self.assertEqual(final['本轮调度']['累计已查'],1)

    def test_newly_ready_sibling_does_not_displace_reserved_group(self):
        self.start('--group','S0001','--group','S0002','--backlog','0')
        first=self.cmd('take')
        self.cmd('record',*self.feed(first,HTTP状态=429))
        ticket=self.cmd('take')
        (self.folder/'evidence/second.txt').write_bytes(b'new response')
        self.cmd('record',*self.feed(ticket,证据='evidence/second.txt',原因='新线索',结果='进展'))
        self.assertTrue(self.c.auto('finish','--run',self.f.run,'--pause-reason','用户暂停')['已结束'])
        self.c.now+=timedelta(seconds=899)
        self.f.run=self.c.tick()['运行号']
        ticket=self.cmd('take')
        self.assertEqual(ticket['编号'],'检索日志:S0002')
        self.c.now+=timedelta(seconds=10)
        (self.folder/'evidence/third.txt').write_bytes(b'newer response')
        result=self.cmd('record',*self.feed(ticket,证据='evidence/third.txt',原因='新线索',结果='进展'))
        self.assertEqual(result['编号'],ticket['编号'])
        self.assertTrue(result['已登记'])

    def test_search_after_closed_batch_preserves_unrelated_gap(self):
        self.h.s.make_unrelated_gap()
        self.batch.start()
        for version in ('V002','V005'):
            self.batch.roundtrip(version)
        self.assertEqual(self.original('report')['未结数'],0)
        self.assertTrue(self.c.auto('finish','--run',self.f.run,'--pause-reason','用户暂停')['已结束'])
        self.h.delta=self.c.root/'continue.csv'
        args=('--backlog','0','--all-groups','--max-attempts','2','--hours','4')
        scan=self.cmd('preview',*args)
        self.assertEqual(scan['历史缺证数'],1)
        self.assertIn('S0002',scan['建议检索组'])
        self.assertNotIn('S0001',scan['建议检索组'])
        self.assertEqual(scan['建议版本'],[])
        order=self.cmd('stage',*args,'--human','--expect',scan['清单号'],'--out',self.h.delta)
        self.assertEqual(order['差量行数'],1)
        self.f.send('--delta',self.h.delta,'--human')
        self.c.now+=timedelta(minutes=160)
        tick=self.c.tick()
        f=self.f
        f.run=tick['运行号']
        row=f.send('--packet',self.c.packet(tick,'恢复'))
        f.head=row['记录号']
        f.job=['--task',self.c.task,'--head',f.head]
        f.local=[*f.job,'--run',f.run]
        self.assertTrue(self.c.auto('resume','--run',f.run)['允许开工'])
        ticket=self.cmd('take')
        self.assertTrue(ticket['允许采集'])
        self.assertNotEqual(ticket['编号'],'检索日志:S0001')
        result=self.cmd('record',*self.feed(ticket,HTTP状态=429))
        self.assertTrue(result['已登记'] and result['已释放'])
        report=self.cmd('report')
        self.assertEqual((report['历史缺证数'],report['已复验数'],report['索引数'],report['实物数']),(1,0,2,2))
