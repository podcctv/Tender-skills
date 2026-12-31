"""Synthetic shared CSV. No network, live user profile or remote writes."""
import argparse
import importlib.util
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'src/low-altitude-policy/scripts/batch.py'
SPEC = importlib.util.spec_from_file_location('batch_board', SCRIPT)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class BoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.parser = argparse.ArgumentParser()
        batch.board_parser(self.parser.add_subparsers())
        self.clock = datetime(2026,1,10,9,tzinfo=timezone(timedelta(hours=8)))
        timer = patch.object(batch,'_board_time',side_effect=lambda:self.clock)
        timer.start()
        self.addCleanup(timer.stop)
        self.sheet = None
        self.serial = 0
        self.apply('负责人','init','--space-id','space-a','--folder-id','folder-a',
                   '--target','资料库/团队资料/样例团队/示例根目录','--name','负责人')
        for who in ('甲','乙'):
            self.apply(who,'join','--name',who)
        self.published = self.apply('负责人','publish','--task','T1','--area','样例市',
                                    '--text','核对栏目和附件','--priority','P0','--to','甲')

    def path(self):
        self.serial += 1
        return self.root / f'readback-{self.serial}.csv'

    def call(self,who,action,*options,sheet=None,table='table-a'):
        home = self.root / who
        home.mkdir(exist_ok=True)
        argv = ['board',action,'--table-id',table]
        current = sheet or self.sheet
        if current:
            argv += ['--sheet',str(current)]
        args = self.parser.parse_args(argv + list(map(str,options)))
        with patch.dict(os.environ,{'HOME':str(home),'USERPROFILE':str(home)}):
            self.assertEqual(Path.home(),home)
            return batch.board_run(args)

    def draft(self,who,action,*options):
        out = self.path()
        old = self.sheet.read_bytes() if self.sheet else None
        result = self.call(who,action,*options,'--out',out)
        self.assertTrue(result['原表未改动'])
        if old is not None:
            self.assertEqual(old,self.sheet.read_bytes())
        self.assertEqual(result['记录号'],[r['记录号'] for r in batch.board_read(out)])
        return out

    def append(self,who,delta):
        # Simulate appending only the data rows in the team client and exporting again.
        raw = delta.read_bytes()
        if self.sheet:
            raw = self.sheet.read_bytes() + raw.partition(b'\n')[2]
        self.sheet = self.path()
        self.sheet.write_bytes(raw)
        reply = self.call(who,'verify','--delta',delta)
        self.assertEqual(reply['本机'],who)
        self.assertEqual(reply['已核条数'],1)
        return batch.board_read(delta)[0]

    def apply(self,who,action,*options):
        return self.append(who,self.draft(who,action,*options))

    def head(self,record):
        return ['--task',record['任务号'],'--head',record['记录号']]

    def reject(self,who,action,*options,**kwargs):
        out = self.path()
        with self.assertRaises(ValueError):
            self.call(who,action,*options,'--out',out,**kwargs)
        self.assertFalse(out.exists())

    def test_claim_requires_append_and_readback(self):
        self.assertEqual(self.call('甲','show')['可领取'],[self.published])
        self.assertEqual(self.call('乙','show')['可领取'],[])
        self.reject('乙','claim',*self.head(self.published))
        self.reject('乙','claim')
        self.reject('甲','join','--name','丙')
        delta = self.draft('甲','claim')
        pending = batch.board_read(delta)[0]
        self.reject('甲','verify','--delta',delta)
        self.reject('甲','renew',*self.head(pending))
        self.assertEqual(self.call('甲','show')['本人执行中'],[])
        claim = self.append('甲',delta)
        self.reject('乙','verify','--delta',delta)
        self.assertEqual(self.call('甲','show')['本人执行中'],[claim])
        self.reject('甲','claim',*self.head(self.published))
        self.reject('甲','claim',*self.head(claim))
        self.reject('乙','renew',*self.head(claim))
        self.clock += timedelta(minutes=10)
        renewed = self.apply('甲','renew',*self.head(claim))
        self.assertGreater(renewed['期限'],claim['期限'])
        self.reject('甲','verify','--delta',delta)
        self.reject('甲','submit',*self.head(claim),'--result','已查','--evidence','证据A')

    def test_return_rework_and_accept(self):
        claim = self.apply('甲','claim')
        self.reject('甲','submit',*self.head(claim),'--result','完成')
        sent = self.apply('甲','submit',*self.head(claim),'--result','首轮','--evidence','证据A')
        self.assertEqual(self.call('负责人','show')['待本人评判'],[sent])
        self.assertFalse(self.call('乙','show')['待本人评判'])
        self.reject('甲','accept',*self.head(sent),'--human','--comment','自行通过')
        self.reject('负责人','accept',*self.head(sent),'--comment','应先复核')
        self.reject('负责人','return',*self.head(sent),'--human')
        sent_back = self.apply('负责人','return',*self.head(sent),'--human','--comment','补附件')
        self.assertEqual((sent_back['轮次'],sent_back['状态']),('2','退回待补'))
        self.reject('负责人','accept',*self.head(sent),'--human','--comment','过时决定')
        second = self.apply('甲','claim',*self.head(sent_back))
        self.assertEqual(second['评语'],'补附件')
        new = self.apply('甲','submit',*self.head(second),'--result','已补附件','--evidence','证据B')
        done = self.apply('负责人','accept',*self.head(new),'--human','--comment','已核附件')
        self.assertEqual((done['状态'],done['轮次'],done['证据']),('已通过','2','证据B'))
        self.assertEqual(self.call('负责人','show')['任务状态'],{'已通过':1})
        self.reject('甲','claim')
        self.reject('负责人','accept',*self.head(new),'--human','--comment','重复验收')

    def test_block_and_reassign(self):
        claim = self.apply('甲','claim')
        blocked = self.apply('甲','block',*self.head(claim),'--result','网站暂时不可达','--evidence','日志A')
        self.assertEqual(self.call('负责人','show')['待本人评判'],[blocked])
        args = [*self.head(blocked),'--human','--to','乙','--comment','换端复核']
        self.reject('负责人','reassign',*args)
        self.reject('乙','reassign',*args,'--stopped')
        changed = self.apply('负责人','reassign',*args,'--stopped')
        self.assertEqual((changed['执行端'],changed['轮次']),('乙','2'))
        self.reject('甲','claim',*self.head(changed))
        self.reject('甲','submit',*self.head(claim),'--result','旧回执','--evidence','日志A')
        self.assertEqual(self.apply('乙','claim')['状态'],'执行中')

    def test_tamper_duplicate_branch_and_wrong_table(self):
        self.reject('甲','show',table='table-b')
        rows = batch.board_read(self.sheet)
        altered = dict(rows[-1],执行端='乙')
        edited = self.path()
        batch.board_write(edited,rows[:-1]+[altered])
        self.reject('甲','show',sheet=edited)
        duplicate = self.path()
        duplicate.write_bytes(self.sheet.read_bytes()+self.sheet.read_bytes().splitlines(keepends=True)[-1])
        self.reject('甲','show',sheet=duplicate)
        first = batch.board_read(self.draft('甲','claim'))[0]
        self.clock += timedelta(seconds=1)
        second = batch.board_read(self.draft('甲','claim'))[0]
        branch = self.path()
        batch.board_write(branch,rows+[first,second])
        self.reject('甲','show',sheet=branch)
        forged = self.path()
        unauthorized = batch._board_event(**dict(first,操作端='乙',记录号=''))
        batch.board_write(forged,rows+[unauthorized])
        self.reject('甲','show',sheet=forged)

    def test_expiry_boundary(self):
        delta = self.draft('甲','claim')
        claim = self.append('甲',delta)
        self.clock = datetime.fromisoformat(claim['期限'])
        self.reject('甲','verify','--delta',delta)
        status = self.call('甲','show')
        self.assertEqual(status['到期待确认'],['T1'])
        self.assertEqual(status['本人执行中'],[])
        self.reject('甲','renew',*self.head(claim))
        self.reject('甲','submit',*self.head(claim),'--result','已完成','--evidence','日志B')
        self.reject('乙','claim')
        self.reject('甲','claim')


    def test_unassigned_proposals_and_single_region(self):
        item=self.apply('甲','request','--task','T2','--area','样例市','--text','补充检索')
        self.assertEqual(item['状态'],'待发布')
        self.reject('乙','publish','--to','乙')
        self.reject('负责人','publish','--to','乙')
        self.reject('乙','request','--task','T2','--area','另一市','--text','重新申请')
        self.reject('甲','claim',*self.head(item))

    def test_object_and_cross_region_hint(self):
        import json
        claim=self.apply('甲','claim')
        data=self.root/'example.json'
        f=dict(发文地区='另一市',制发机关='示例机关',标题='示例文件',原文链接='https://example.gov.cn/document.html',
               已核=True,大小=120,摘要值='a'*64,文件标识='f1',远端路径='资料库/团队资料/样例团队/示例根目录/市级/doc.pdf')
        data.write_text(json.dumps(f),encoding='utf8')
        self.reject('甲','index',*self.head(claim),'--data',data)
        self.apply('甲','hint',*self.head(claim),'--data',data)
        f['发文地区']='样例市'
        data.write_text(json.dumps(f),encoding='utf8')
        self.apply('甲','index',*self.head(claim),'--data',data)
        self.assertEqual(self.call('甲','index',*self.head(claim),'--data',data)['状态'],'已登记')
        f.update(摘要值='b'*64,文件标识='f2',远端路径='资料库/团队资料/样例团队/示例根目录/市级/doc2.pdf')
        data.write_text(json.dumps(f),encoding='utf8')
        self.apply('甲','index',*self.head(claim),'--data',data)
        state=batch._board_state(batch.board_read(self.sheet),'table-a')
        self.assertEqual([v['历史'] for v in state['索引']],[True,False])
        self.assertEqual(len(self.call('负责人','show')['待查线索']),1)


if __name__ == '__main__':
    unittest.main()
