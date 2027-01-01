"""Single owner synthetic workbook. Only the simulated client may append."""
import argparse
import csv
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import test_automation as fixture

b=fixture.batch


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        c=self.c=fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.home=b._collab_home()[0]
        self.g=c.root/'grant.json'
        self.delta=c.root/'owner-publish.csv'
        c.board('publish','--task',c.task,'--to',c.actor,'--out',self.delta)
        self.source=['--delta',self.delta,'--human']

    def state(self):
        return {p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.home.rglob('*') if p.is_file()}

    def probe(self,recover=False,reject=False,refresh=True):
        c=self.c
        inputs=c.auto_args('confirm')[2:] if refresh else ['--workspace',c.work,'--facts',c.facts,'--sheet',c.sheet]
        extras=['--window',c.window,'--grant',self.g,*self.source] if recover else []
        before=self.state()
        sheet=c.sheet.read_bytes()
        result=c.cli('reconcile','recover' if recover else 'inspect',*inputs,*extras,reject=reject)
        self.assertEqual(sheet,c.sheet.read_bytes())
        if reject or not recover:
            self.assertEqual(before,self.state(),'No live state writes on inspect or rejected proofs')
        if not reject:
            for k in ('允许写入','允许开工','允许自动重发','总表已更改'):
                self.assertIs(result[k],False)
            for token in ('数据行','写入文件',str(self.c.root),self.c.observation['用户UID']):
                self.assertNotIn(token,json.dumps(result,ensure_ascii=False))
        return result

    def prepare(self):
        c=self.c
        self.grant=c.auto('prepare',*self.source,*c.window_args(False))
        self.path=Path(self.grant['写入文件'])
        b.write(self.g,self.grant)

    def append(self):
        with self.c.sheet.open('ab') as stream:
            stream.write(self.path.read_bytes()+b'\r\n')
        self.window()

    def window(self):
        self.c.window_args(True)
        win=b.read(self.c.window)
        # This test fixture supplies a synthetic independent read. Never infer these cells in production.
        win['目标单元格']=[next(csv.reader([self.grant['数据行']]))]
        self.c.window.write_text(json.dumps(win),encoding='utf-8')

    def test_private_automatic_recovery_and_no_replay(self):
        c=self.c
        self.prepare()
        self.append()
        self.g.unlink()
        lookup=lambda: ('reconcile','resume',*c.auto_args('confirm')[2:],'--window',c.window)
        before=c.sheet.read_bytes()
        raw=self.delta.read_bytes()
        self.delta.write_bytes(raw+b'\n')
        c.cli(*lookup(),reject=True)
        self.delta.write_bytes(raw)
        self.assertTrue(c.cli(*lookup())['本机已确认'])
        self.assertEqual(self.probe()['状态'],'本机无在途写入')
        c.cli(*lookup(),reject=True)
        self.assertEqual(c.sheet.read_bytes(),before)

    def test_lost_response_older_than_prepare_window_and_confirmed_replay(self):
        c=self.c
        self.assertTrue(c.cli('reconcile','selftest')['离线通过'])
        self.assertEqual(self.probe()['状态'],'本机无在途写入')
        self.prepare()
        pending=self.probe()
        self.assertEqual(pending['状态'],'未见目标行')
        self.assertFalse(pending['需实测尾行'])
        self.assertEqual(pending['目标区域'],'A4:R4')
        self.probe(True,True)
        self.assertEqual(b.writer_pending(c.binding),self.grant['记录号'])
        c.now+=timedelta(minutes=15)
        self.append()
        ready=self.probe()
        self.assertEqual(ready['在途记录号'],self.grant['记录号'])
        self.assertTrue(ready['需实测尾行'])
        for replay in (False,True):
            r=self.probe(True)
            self.assertTrue(r['本机已确认'] and r['整表前缀已核'] and r['尾行18列已核'])
            self.assertIs(r['重复确认'],replay)
            self.assertEqual(r['回读结果'],'输入回读一致')
            self.assertFalse(b.writer_pending(c.binding))
            self.assertEqual(self.probe()['状态'],'本机无在途写入')

    def test_missing_window_cells_and_wrong_target_must_not_confirm(self):
        c=self.c
        self.prepare()
        self.append()
        original=b.read(c.window)
        for edit in [dict(目标区域='A3:R3'),dict(已用区域='A1:R5'),dict(子表标识='foreign'),
                     dict(容量行数=3),dict(容量列数=17),dict(目标全空=True),
                     dict(目标单元格=['']*18),dict(目标单元格=original['目标单元格'][0][:-1]),
                     dict(读取时间=(c.now-timedelta(seconds=1)).isoformat())]:
            c.window.write_text(json.dumps({**original,**edit}),encoding='utf-8')
            self.probe(True,True)
        c.window_args(True)
        self.probe(True,True)
        self.window()
        c.now+=timedelta(seconds=61)
        self.probe(True,True)
        self.assertEqual(b.writer_pending(c.binding),self.grant['记录号'])

    def test_changed_grant_body_delta_missing_human_stale_or_foreign_binding(self):
        c=self.c
        self.prepare()
        self.append()
        for path,damage in [(self.g,json.dumps(dict(self.grant,状态='edited')).encode()),
                           (self.path,self.delta.read_bytes()),(self.delta,self.path.read_bytes())]:
            raw=path.read_bytes()
            path.write_bytes(damage)
            self.probe(True,True)
            path.write_bytes(raw)
        self.source.pop()
        self.probe(True,True)
        self.source.append('--human')
        c.now+=timedelta(seconds=181)
        self.window()
        self.probe(True,True,refresh=False)
        c.observation['用户UID']='new-account'
        self.probe(True,True)
        self.assertEqual(b.writer_pending(c.binding),self.grant['记录号'])

    def test_wrong_tail_or_extra_rows_and_unseen_history(self):
        c=self.c
        self.prepare()
        base=c.sheet.read_bytes()
        other=c.root/'other.csv'
        c.now+=timedelta(seconds=1)
        c.board('publish','--task',c.task,'--to',c.actor,'--out',other)
        with c.sheet.open('ab') as stream:
            stream.write(other.read_bytes().partition(b'\n')[2])
        self.window()
        self.assertFalse(self.probe()['需实测尾行'])
        self.probe(True,True)
        c.sheet.write_bytes(base)
        self.append()
        normal=c.sheet.read_bytes()
        with closing(sqlite3.connect(self.home/'boards.sqlite3')) as con,con:
            con.execute('INSERT INTO known VALUES(?,?)',(b._fp(c.table),'unexpected-id'))
        self.assertEqual(self.probe()['状态'],'历史行减少')
        self.probe(True,True)
        with closing(sqlite3.connect(self.home/'boards.sqlite3')) as con,con:
            con.execute("DELETE FROM known WHERE rid='unexpected-id'")
        with c.sheet.open('ab') as stream:
            stream.write(self.path.read_bytes()+b'\r\n')
        self.probe(True,True)
        c.sheet.write_bytes(normal)
        self.assertTrue(self.probe(True)['本机已确认'])

    def test_cancelled_grant_cannot_be_reactivated(self):
        c=self.c
        self.prepare()
        c.now+=timedelta(seconds=2)
        c.auto('resolve',*self.source,*c.window_args(False),'--stopped')
        self.append()
        self.probe(True,True)
        self.assertFalse(b.writer_pending(c.binding))

    def test_packet_claim_does_not_open_or_resume(self):
        c=self.c
        c.publish()
        view=c.tick()
        packet=c.packet(view,'领取')
        self.source=['--packet',packet]
        self.prepare()
        self.append()
        copied=c.root/packet.name
        copied.write_bytes(packet.read_bytes())
        self.source[1]=copied
        self.probe(True,True)
        self.source[1]=packet
        self.assertTrue(self.probe(True)['本机已确认'])
        self.assertTrue(c.auto('resume','--run',view['运行号'])['允许开工'])

    def test_lost_or_mismatched_outbox_and_expired_claim_stay_pending(self):
        c=self.c
        c.publish()
        packet=c.packet(c.tick(),'领取')
        self.source=['--packet',packet]
        self.prepare()
        self.append()
        with closing(sqlite3.connect(self.home/'automation.sqlite3')) as con:
            original=con.execute('SELECT * FROM outbox').fetchone()
            with con:
                con.execute('DELETE FROM outbox')
            self.probe(True,True)
            with con:
                con.execute('INSERT INTO outbox VALUES(?,?,?)',(*original[:2],'{}'))
            self.probe(True,True)
            with con:
                con.execute('UPDATE outbox SET rowdata=?',(original[2],))
        c.now+=timedelta(hours=3)
        self.assertFalse(self.probe()['需实测尾行'])
        self.window()
        self.probe(True,True)
        self.assertEqual(b.writer_pending(c.binding),self.grant['记录号'])

    def test_issue_ack_retry_removes_only_exact_residual(self):
        c=self.c
        work=c.claim()
        for item in work.get('异常待投递',[]):
            c.append('--packet',Path(item['文件']))
        args=argparse.Namespace(cmd='auto',workspace=c.work,action='prepare',run=work['运行号'])
        b._capture_error(args,ValueError('空行不符，请复核'))
        packet,=c.auto('resume','--run',work['运行号'])['异常待投递']
        self.source=['--packet',Path(packet['文件'])]
        self.prepare()
        self.append()
        # Crash between the writer commit and issue acknowledgement.
        c.auto_args('confirm')
        a=argparse.Namespace(action='confirm',window=c.window)
        rows=b.board_read(c.sheet)
        b.auto_write(a,c.binding,rows,[rows[-1]])
        self.assertFalse(b.writer_pending(c.binding))
        self.assertEqual(self.probe()['状态'],'本机无在途写入')
        r=self.probe(True)
        self.assertTrue(r['重复确认'])
        self.assertEqual((r['异常已核销包数'],r['异常待回读包数']),(1,0))
        self.assertEqual(self.probe(True)['异常已核销包数'],0)


if __name__=='__main__':
    unittest.main()
