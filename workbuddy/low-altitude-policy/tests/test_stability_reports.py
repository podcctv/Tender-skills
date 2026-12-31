"""Exercise the CLI through a fresh simulated binding, never an installed user profile."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_automation as fixture
import test_checkup
b=fixture.batch


class Reports(unittest.TestCase):
    def setUp(self):
        self.c=c=fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()

    def document(self,folder):
        js=(folder/'运行报告.json').read_text(encoding='utf-8')
        md=(folder/'运行报告.md').read_text(encoding='utf-8')
        for item in ('sample-owner',self.c.actor,self.c.table,self.c.binding['节点'],'private-run','demo-id',
                     '示例省','模拟结果','示例证据第七页',str(self.c.work),'policy-event-1'):
            self.assertNotIn(item,md+js)
        return json.loads(js),md

    def test_finish_reports_once_and_counts_only_new_rows(self):
        c=self.c
        work=c.claim()
        end=c.auto('finish','--run',work['运行号'],'--pause-reason','用户暂停')
        self.assertTrue(end['报告已生成'])
        folder=Path(end['报告目录'])
        doc,md=self.document(folder)
        self.assertEqual(doc['总表变化']['新增行数'],1)
        self.assertEqual(doc['总表变化']['分类行数'],{'任务':1})
        self.assertEqual(doc['总表变化']['新增记录'][0]['表格行号'],5)
        self.assertTrue(doc['本轮']['首尾版本一致'])
        self.assertIn('暂停原因 用户暂停',md)
        self.assertNotIn(work['运行号'],md)
        before=test_checkup.files(folder.parent)
        again=c.auto('finish','--run',work['运行号'])
        self.assertTrue(again['重复结束'])
        self.assertEqual(before,test_checkup.files(folder.parent))

    def test_io_failure_is_not_a_failed_finish(self):
        c=self.c
        root,_=b._collab_home(readonly=True)
        (root/'reports').write_bytes(b'file')
        v=c.tick()
        self.assertIn('报告提醒',v)
        summary=c.auto('finish','--run',v['运行号'])
        self.assertTrue(summary['已结束'])
        self.assertIn('报告提醒',summary)
        self.assertFalse(c.tick().get('异常待投递'))

    def test_readonly_with_raw_history_and_old_snapshot(self):
        c=self.c
        old=c.root/'before.csv'
        old.write_bytes(c.sheet.read_bytes())
        c.publish()
        folder=c.root/'report'
        args=['checkup',*c.auto_args('plan')[2:],*test_checkup.Checkup.clocks(self),
              '--previous',old,'--report-out',folder]
        state=b._collab_home(readonly=True)[0]
        before=test_checkup.files(state)
        result=c.cli(*args)
        self.assertEqual(result['总表变化']['新增行数'],1)
        self.assertEqual(test_checkup.files(state),before)
        doc,md=self.document(folder)
        self.assertEqual(doc['核对']['运行记录']['定时成功次数'],1)
        self.assertIn('样本内定时 1 次',md)
        saved=test_checkup.files(folder)
        c.cli(*args,reject=True)
        self.assertEqual(test_checkup.files(folder),saved)
        self.assertEqual(test_checkup.files(state),before)
        data=b.board_read(old)
        data[0]['地区']='演练省'
        bad=c.root/'bad.csv'
        b.board_write(bad,data)
        c.cli(*args[:-4],'--previous',bad,'--report-out',c.root/'bad',reject=True)
        self.assertFalse((c.root/'bad').exists())

    def test_original_packet_verification_without_headered_delta(self):
        c=self.c
        c.publish()
        v=c.tick()
        packet=c.packet(v,'领取')
        c.append('--packet',packet)
        args=['board','verify','--table-id',c.table,*c.auto_args('plan')[2:],'--packet',packet]
        self.assertEqual(c.cli(*args)['已核条数'],1)
        c.cli(*args,'--delta',c.sheet,reject=True)
        raw=b.read(packet)
        raw['行']['操作端']='其他'
        packet.write_text(json.dumps(raw),encoding='utf-8')
        c.cli(*args,reject=True)

    def test_version_proof_binds_code_and_task_body(self):
        c=self.c
        path=c.root/'test-preflight.json'
        live=c.root/'low-altitude-policy'
        inv=live/'references'
        inv.mkdir(parents=True)
        (live/'scripts').mkdir()
        files={'scripts/batch.py':b'# demo','SKILL.md':b'version: "2.3.4"\n<!-- POLICY_TASK -->\ntest\n'}
        for k,v in files.items():(live/k).write_bytes(v)
        b.write(inv/'release-files.json',dict(version='2.3.4',name=live.name,
                                              files={k:hashlib.sha256(v).hexdigest() for k,v in files.items()}))
        meta=dict(active_version='2.3.4',installed='2.3.4',local='2.3.3',remote='2.3.4',selftest='passed',
                  status='updated',skill=live.name,instructions='test',target=str(live),
                  instructions_path=str(live/'SKILL.md'))
        with patch.dict(b._stable_source.__globals__,REF=inv):
            b.write(path,meta)
            self.assertEqual(b._stable_source(path)['预检状态'],'updated')
            for field in ('target','instructions_path','active_version','instructions','remote','selftest','status'):
                path.write_text(json.dumps({**meta,field:'other'}),encoding='utf-8')
                self.assertNotIn('预检状态',b._stable_source(path))
            (live/'scripts/batch.py').write_bytes(b'# wrong')
            with self.assertRaises(ValueError):b._stable_source(path)

    def test_demo_no_binding_required_and_nothing_accepted(self):
        c=self.c
        out=c.root/'demo'
        state=b._collab_home(readonly=True)[0]
        before=test_checkup.files(state)
        self.assertTrue(c.cli('stability','selftest')['离线通过'])
        c.cli('stability','demo','--out',out)
        doc,md=self.document(out)
        self.assertTrue(doc['虚构示例'])
        self.assertEqual(doc['总表变化']['新增行数'],8)
        self.assertIn('连续限流 2 次',md)
        self.assertEqual(before,test_checkup.files(state))


    def test_start_tamper_never_surfaces_or_reopens_window(self):
        c=self.c
        work=c.tick()
        root,_=b._collab_home(readonly=True)
        start=root/'reports'/work['运行号']/'开始.json'
        start.write_text(json.dumps({**b.read(start),'总表摘要':'0'*64}),encoding='utf-8')
        end=c.auto('finish','--run',work['运行号'])
        self.assertTrue(end['已结束'])
        self.assertIn('报告提醒',end)
        self.assertNotIn('报告目录',end)
        self.assertTrue(c.auto('finish','--run',work['运行号'])['重复结束'])

    def test_finish_reports_client_sample_separately(self):
        c=self.c
        work=c.tick()
        end=c.auto('finish','--run',work['运行号'],*test_checkup.Checkup.clocks(self))
        doc,md=self.document(Path(end['报告目录']))
        self.assertEqual(doc['核对']['运行记录']['定时次数'],1)
        self.assertIn('客户端触发来源另核',md)


    def test_demo_rejects_managed_directories(self):
        root,_=b._collab_home(readonly=True)
        for parent in (root,b.REF.parent):
            self.c.cli('stability','demo','--out',parent/'private-test',reject=True)
            self.assertFalse((parent/'private-test').exists())
