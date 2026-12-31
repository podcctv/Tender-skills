"""Isolated owner dashboard, private end-of-run observations and member boundaries."""
import json
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import test_checkpoint
import test_transport
from test_automation import batch as b


class Health(unittest.TestCase):
    def setUp(self):
        self.fx=test_checkpoint.Checkpoint()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.c=self.fx.c
        self.run=self.fx.original['运行号']

    def run_health(self,s,reject=False):
        out=self.c.root/s
        result=self.c.cli('health','show',*self.c.auto_args('plan')[2:],'--out',out,reject=reject)
        if reject:return
        self.assertFalse(result['总表已更改'])
        return b.read(out/'运行健康.json')

    def test_owner_read_only_before_and_after(self):
        c=self.c
        self.fx.record()
        active=self.run_health('live')
        self.assertTrue(active['本机队列']['执行窗口占用'])
        self.assertEqual(active['本机收尾'],[])
        self.assertFalse(active['允许开工'])
        self.assertEqual(active['状态统计'],{'执行中':1})
        self.assertEqual(active['任务'][0]['执行端'],'负责人')
        c.auto('resume','--run',self.run)
        c.auto('finish','--run',self.run,'--pause-reason','用户暂停')
        db=b._collab_home()[0]/'automation.sqlite3'
        before=(db.read_bytes(),c.sheet.read_bytes())
        final=self.run_health('final')
        self.assertEqual(final['本机收尾'][0]['新增尝试数'],0)
        self.assertFalse(final['本机队列']['执行窗口占用'])
        self.assertNotIn('用户UID',str(final))
        self.assertNotIn(self.c.actor,str(final))
        self.assertNotIn(self.run,str(final))
        self.assertNotIn(str(self.c.work),str(final))
        self.run_health('final',reject=True)
        self.assertEqual(before,(db.read_bytes(),c.sheet.read_bytes()))

    def test_unobserved_is_unknown_not_zero(self):
        self.fx.record()
        self.c.auto('finish','--run',self.run,'--pause-reason','用户暂停')
        view=self.run_health('cold')
        self.assertIsNone(view['本机收尾'][0]['新增尝试数'])
        self.assertFalse(view['运行样本'])
        self.assertIsNone(view['计划已核'])

    def test_overdue_is_flagged_without_reassignment(self):
        self.c.now+=timedelta(hours=3)
        item=self.run_health('late')['任务'][0]
        self.assertEqual((item['状态'],item['关注项']),('执行中','已到期'))
        self.assertLess(item['租期余分钟'],0)

    def test_demo_escaping_and_no_live_requests(self):
        data=b._health_demo()
        data['任务'][0]['地区']='</script><script>alert(1)</script>'
        page=b._health_html(data)
        self.assertNotIn('>alert(1)',page)
        self.assertNotIn('innerHTML',page)
        self.assertNotIn('https://',page)
        self.assertIn('虚构演练',page)
        self.assertEqual(self.c.cli('health','selftest')['任务数'],12)

    def test_reserve_prevents_undeclared_new_work(self):
        r=self.fx.original
        file=self.c.root/'deadline.json'
        b.write(file,dict(运行号=self.run,来源='客户端实际截止',读取时间=self.c.now.isoformat(),
                          截止时间=(self.c.now+timedelta(seconds=45)).isoformat()))
        self.c.auto('heartbeat','--run',self.run,'--budget',file)
        self.c.auto('queue','--run',self.run,'--task',self.c.task,'--head',r['任务']['记录号'],
                    '--event','block','--result','暂缓','--evidence','待核',reject=True)
        self.assertTrue(self.c.auto('finish','--run',self.run,'--pause-reason','窗口不足')['已结束'])

    def test_recovery_is_specific_to_page_query_and_evidence(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            def make(i,**kw):
                path=root/f'{i}.txt'
                path.write_bytes(str(i).encode())
                x=dict(编号='检索日志:S0031',网址='https://example.org/list',方法='栏目',页码=1,
                       实际检索词='示例',结果='受阻' if i==1 else '进展',证据=path.name,摘要值=b.file_facts(root,path.name)['摘要值'])
                x.update(kw)
                return dict(x,记录号=b.digest(x),登记时间=(self.c.now+timedelta(seconds=i)).isoformat())
            prev=make(1)
            for kw in ({'页码':2},{'实际检索词':'其他'},{'请求指纹':'x'},{'依据号':'X'}):
                self.assertFalse(list(b._ops_resumed(root,[prev,make(2,**kw)])))
            self.assertTrue(list(b._ops_resumed(root,[prev,make(2)])))
            (root/prev['证据']).unlink()
            self.assertFalse(list(b._ops_resumed(root,[prev,make(2)])))


class Member(unittest.TestCase):
    def test_member_sweep_without_owner_writer(self):
        r=test_transport.Relay()
        self.addCleanup(r.doCleanups)
        r.setUp()
        claim=r.publish()
        r.send(claim)
        args=['--run',claim['运行号']]
        r.run_auto(r.worker,'resume',*args)
        end=r.run_auto(r.worker,'finish',*args,'--pause-reason','网络异常')
        items=r.run_auto(r.worker,'sweep',*args)
        self.assertEqual(items['异常待投递'],end['异常待投递'])
        self.assertFalse(items['允许开工'])
        r.send({'待投递或核对':items['异常待投递']})
        self.assertEqual(r.run_auto(r.worker,'sweep',*args)['异常待回读包数'],0)
