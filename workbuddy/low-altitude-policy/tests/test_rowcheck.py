"""Read-only checks against synthetic SQLite journals, never a real workspace."""
import csv
import hashlib
import json
import sqlite3
import unittest
from datetime import timedelta
from pathlib import Path

import test_automation as fixture
b=fixture.batch


class RowCheck(unittest.TestCase):
    def setUp(self):
        c=self.c=fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.delta=c.root/'delta.csv'
        self.g=c.root/'grant.json'
        c.board('publish','--task',c.task,'--to',c.actor,'--out',self.delta)
        self.src=('--delta',self.delta,'--human')
        self.args=('rowcheck','payload','--workspace',c.work,'--sheet',c.sheet,
                   '--facts',c.facts,'--window',c.window,'--grant',self.g)
        self.home=b._collab_home()[0]

    def prepare(self):
        c=self.c
        self.grant=c.auto('prepare',*self.src,*c.window_args(False))
        self.path=Path(self.grant['写入文件'])
        b.write(self.g,self.grant)

    def probe(self,reject=False):
        def contents():
            return {p:p.read_bytes() for p in self.home.rglob('*') if p.is_file()}
        before=contents()
        result=self.c.cli(*self.args,reject=reject)
        self.assertEqual(before,contents())
        if not reject:
            self.assertTrue(result['写前复核通过'])
            self.assertFalse(result['允许写入'])
            self.assertNotIn('数据行',result)
            self.assertNotIn('写入文件',result)

    def locate(self,step):
        result=self.c.cli('rowcheck','locate','--step',step,'--sheet',self.c.sheet)
        self.assertFalse(result['允许写入'])
        self.assertEqual(result['目标行'],result['目标起始行索引']+1)
        return result['目标区域']

    def test_realistic_coordinates_and_ack(self):
        c=self.c
        for step in ('prepare','resolve'):
            self.assertEqual(self.locate(step),'A4:R4')
        self.prepare()
        self.probe()
        self.probe()
        with c.sheet.open('ab') as f:
            f.write(self.path.read_bytes()+b'\r\n')
        self.assertEqual(self.locate('confirm'),'A4:R4')
        self.assertEqual(self.locate('prepare'),'A5:R5')
        self.probe(True)
        c.window_args(True)
        win=b.read(c.window)
        win['目标单元格']=[next(csv.reader([self.grant['数据行']]))]
        c.window.write_text(json.dumps(win),encoding='utf-8')
        ack=c.auto('confirm',*self.src,'--window',c.window)
        self.assertTrue(ack['整表前缀已核'] and ack['尾行18列已核'])
        self.assertEqual(ack['已核条数'],1)
        self.assertFalse(ack['需另造差量'])
        self.probe(True)

    def test_files_and_raw_inputs(self):
        self.prepare()
        for path in (self.g,self.c.window,self.c.facts,self.c.sheet,self.path):
            before=path.read_bytes()
            path.write_bytes(before+(b' ' if path!=self.g else b'bad'))
            self.probe(True)
            path.write_bytes(before)
        for k,v in [('目标行',9),('目标区域','A3:R3'),('含表头',True),('状态','替换')]:
            self.g.write_text(json.dumps({**self.grant,k:v}),encoding='utf-8')
            self.probe(True)
        self.path.write_bytes(self.delta.read_bytes())
        altered=dict(self.grant,写入SHA256=hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.g.write_text(json.dumps(altered),encoding='utf-8')
        self.probe(True)
        self.assertEqual(b.writer_pending(self.c.binding),self.grant['记录号'])

    def test_expired_resolved_reprepared(self):
        c=self.c
        self.prepare()
        old=self.g.read_bytes()
        c.now+=timedelta(seconds=61)
        self.probe(True)
        c.auto('resolve',*self.src,*c.window_args(False),'--stopped')
        self.probe(True)
        c.now+=timedelta(seconds=1)
        self.g.unlink()
        self.prepare()
        self.probe()
        self.g.write_bytes(old)
        self.probe(True)

    def test_empty_cells(self):
        c=self.c
        c.window_args(False)
        win=b.read(c.window)
        for bad in ([None]*17,[None]*17+[False],[' ']*18,[None]*17+[0]):
            c.window.write_text(json.dumps(dict(win,目标单元格=bad)),encoding='utf-8')
            c.auto('prepare',*self.src,'--window',c.window,reject=True)
        c.window.write_text(json.dumps(dict(win,目标单元格=[None,'']*9)),encoding='utf-8')
        b.write(self.g,c.auto('prepare',*self.src,'--window',c.window))
        self.probe()

    def test_proof_mismatch(self):
        self.prepare()
        db=sqlite3.connect(self.home/'board-writer.sqlite3')
        try:
            db.execute("UPDATE attempts SET proof='mismatch'")
            db.commit()
        finally:
            db.close()
        self.probe(True)

    def test_expiring_source_lease_blocks_renewal(self):
        c=self.c
        work=c.claim()
        c.finish(work)
        c.now=b._board_deadline(work['任务']['期限'])-timedelta(seconds=15)
        pending=c.packet(c.tick(),'续期')
        self.grant=c.auto('prepare','--packet',pending,*c.window_args(False))
        b.write(self.g,self.grant)
        self.probe()
        c.now+=timedelta(seconds=16)
        self.probe(True)
        self.assertEqual(b.writer_pending(c.binding),self.grant['记录号'])

    def test_changes_to_live_writer_and_node(self):
        self.prepare()
        journal=self.home/'board-writer.sqlite3-journal'
        journal.write_bytes(b'')
        self.probe(True)
        journal.unlink()
        node=self.home/'node.json'
        node.write_text(json.dumps(dict(节点='f'*32)),encoding='utf-8')
        self.probe(True)
