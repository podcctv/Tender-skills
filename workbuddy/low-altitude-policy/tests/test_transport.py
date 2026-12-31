"""One laptop, two isolated profiles and a simulated team folder. No network."""
import argparse
import hashlib
import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from test_autobind import batch as b


class Relay(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.top=Path(td.name).resolve()
        self.owner=self.top/'owner'
        self.worker=self.top/'worker'
        self.table='board-id'
        self.dest='资料库/团队资料/示例团队/示例目录'
        self.clock=b._board_time()
        time=patch.object(b,'_board_time',side_effect=lambda:self.clock)
        time.start()
        self.addCleanup(time.stop)
        self.parser=argparse.ArgumentParser()
        b.auto_parser(self.parser.add_subparsers())
        for home in (self.worker,self.owner):
            (home/'active').mkdir(parents=True)
        with self.profile(self.owner):
            node=b._collab_home()[1]
        self.rows=[b._board_event(类型='配置',动作='初始化',状态='生效',操作端='示例负责人',
                    时间=self.clock.isoformat(),数据=dict(表标识=self.table,目标=self.dest,
                    节点=node,空间标识='space',根目录标识='folder'))]
        self.run_auto(self.owner,'bind')
        self.person=self.run_auto(self.worker,'bind')['成员名']

    def profile(self,home):
        return patch.dict(os.environ,{'HOME':str(home),'USERPROFILE':str(home)})

    def doc(self,name,data):
        path=self.top/name
        path.write_text(json.dumps(data),encoding='utf-8')
        return path

    def run_auto(self,home,action,*extra):
        csv=self.top/'ledger.csv'
        csv.unlink(missing_ok=True)
        b.board_write(csv,self.rows)
        facts=self.doc('facts.json',dict(读取时间=self.clock.isoformat(),空间标识='space',
                     根目录标识='folder',表标识=self.table,子表标识='tab',目标=self.dest,
                     收件目录=self.dest+'/协作收件',收件目录标识='drop',收件目录唯一=True,
                     工作空间=str(home/'active'),用户UID=home.name,类型='在线CSV',完整=True,可读=True,
                     可归档=True,可投递=True,可追加=home==self.owner,
                     总表摘要=hashlib.sha256(csv.read_bytes()).hexdigest()))
        args=['auto',action,'--workspace',home/'active','--facts',facts,'--sheet',csv,*extra]
        if action=='bind':
            args+=['--table-id',self.table,'--space-id','space','--folder-id','folder',
                   '--tab-id','tab','--initial-id',self.rows[0]['记录号']]
        with self.profile(home):
            return b.auto_run(self.parser.parse_args(list(map(str,args))))

    def send(self,info,uid='worker',remote=None,repeat=False):
        pkt=Path(info['待投递或核对'][0]['文件'])
        shadow=self.top/pkt.name
        shadow.write_bytes(pkt.read_bytes())
        origin=self.doc('source.json',dict(父目录标识='drop',空间标识='space',文件名=pkt.name,
                    文件标识='remote-id',原上传人已核=True,唯一=True,未被他人修改=True,
                    上传人UID=uid,读取时间=self.clock.isoformat(),远端原件=remote,
                    摘要值=hashlib.sha256(shadow.read_bytes()).hexdigest()))
        n=len(self.rows)+2
        win=dict(表标识=self.table,子表标识='tab',容量行数=100,容量列数=26,目标区域=f'A{n}:R{n}',
                 读取时间=self.clock.isoformat(),已用区域=f'A1:R{n-1}',目标全空=True)
        window=self.doc('window.json',win)
        cmd=['--packet',shadow,'--window',window,'--origin',origin]
        with self.assertRaises(ValueError):
            self.run_auto(self.worker,'prepare',*cmd)
        response=self.run_auto(self.owner,'prepare',*cmd)
        if repeat:
            self.assertFalse(response['允许写入'])
            return
        self.assertTrue(response['允许写入'])
        self.rows.append(b.read(shadow)['行'])
        self.doc('window.json',dict(win,已用区域=f'A1:R{n}',目标全空=False))
        self.assertFalse(self.run_auto(self.owner,'confirm',*cmd)['允许写入'])

    def publish(self):
        join=self.run_auto(self.worker,'tick')
        self.assertFalse(join['允许开工'])
        with self.assertRaises(ValueError):
            self.send(join,'someone-else')
        self.run_auto(self.worker,'finish','--run',join['运行号'])
        again=self.run_auto(self.worker,'tick')
        self.assertEqual(join['待投递或核对'],again['待投递或核对'])
        self.send(again)
        self.send(again,repeat=True)
        self.run_auto(self.worker,'finish','--run',again['运行号'])
        self.rows.append(b._board_event(类型='任务',动作='发布',操作端='示例负责人',执行端=self.person,
                    任务号='A1',状态='待领取',时间=self.clock.isoformat(),任务内容='示例任务',
                    轮次='1',优先级='P0',地区='示例省'))
        owner=self.run_auto(self.owner,'tick')
        self.assertFalse(owner['允许开工'])
        self.assertNotIn('待投递或核对',owner)
        self.run_auto(self.owner,'finish','--run',owner['运行号'])
        claim=self.run_auto(self.worker,'tick')
        self.assertFalse(claim['允许开工'])
        return claim

    def test_member_to_review(self):
        claim=self.publish()
        self.send(claim)
        run=claim['运行号']
        ok=self.run_auto(self.worker,'resume','--run',run)
        self.assertTrue(ok['允许开工'])
        job=ok['任务']
        args=['queue','--run',run,'--task','A1','--head',job['记录号'],'--event']
        obj=dict(标题='示例文件',制发机关='示例局',发文地区='示例省',原文链接='https://example.gov.cn/news',
                 文件标识='file-a',远端路径=self.dest+'/省级/示例省/示例.pdf',大小=10,摘要值='a'*64,已核=True)
        idx=self.run_auto(self.worker,*args,'index','--data',self.doc('item.json',obj))
        with self.assertRaises(ValueError):
            self.send(idx,remote=dict(obj,大小=9))
        submit=[*args,'submit','--result','完成示例','--evidence','证据甲']
        wait=self.run_auto(self.worker,*submit)
        self.assertEqual(wait['待投递或核对'],idx['待投递或核对'])
        self.send(idx,remote=obj)
        self.send(self.run_auto(self.worker,*submit))
        self.run_auto(self.worker,'finish','--run',run)
        self.assertFalse(self.run_auto(self.worker,'tick')['允许开工'])
        self.assertEqual(self.run_auto(self.owner,'tick')['待评判数'],1)
        self.assertEqual(self.rows[-1]['状态'],'待验收')

    def test_reassignment_retires_unsent_claim(self):
        claim=self.publish()
        prev=self.rows[-1]
        self.rows.append(b._board_event(**{**prev,'记录号':'','上一记录':prev['记录号'],
                     '动作':'改派','轮次':'2','执行端':'示例负责人','评语':'模拟改派'}))
        with self.assertRaises(ValueError):
            self.send(claim)
        new=self.run_auto(self.worker,'resume','--run',claim['运行号'])
        self.assertFalse(new['允许开工'])
        self.assertEqual(new['失效待核'],[claim['新生成']])

    def test_expired_request(self):
        claim=self.publish()
        self.clock+=timedelta(hours=3)
        with self.assertRaises(ValueError):
            self.send(claim)
        new=self.run_auto(self.worker,'tick')
        self.assertNotEqual(new['新生成'],claim['新生成'])
        self.assertFalse(new['允许开工'])

    def test_second_profile_cannot_register_the_owner_account(self):
        identity=self.run_auto(self.owner,'bind')
        fake=dict(identity,成员名=b.auto_member(self.table,identity['用户摘要']),节点='d'*32)
        event=b._auto_join(fake)
        with self.assertRaisesRegex(ValueError,'账号已作为负责人'):
            b._auto_move(identity,self.rows,event,uid_hash=identity['用户摘要'])

    def test_early_renewal_allows_one_owner_cycle(self):
        claim=self.publish()
        self.send(claim)
        run=claim['运行号']
        self.assertTrue(self.run_auto(self.worker,'resume','--run',run)['允许开工'])
        with self.assertRaisesRegex(ValueError,'续期未延长'):
            self.run_auto(self.worker,'queue','--run',run,'--task','A1','--head',
                          self.rows[-1]['记录号'],'--event','renew')
        self.run_auto(self.worker,'finish','--run',run)
        self.clock+=timedelta(minutes=60)
        renewal=self.run_auto(self.worker,'tick')
        self.assertEqual(renewal['待投递或核对'][0]['动作'],'续期')
        self.run_auto(self.worker,'finish','--run',renewal['运行号'])
        self.clock+=timedelta(minutes=30)
        self.send(renewal)
        self.assertTrue(self.run_auto(self.worker,'tick')['允许开工'])
