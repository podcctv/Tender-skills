"""Date-only tender and contract alerts. All source rows are synthetic."""
import copy
import json
import unittest
from test_automation import batch as b


class RenewalTests(unittest.TestCase):
    def setUp(self):
        self.row=dict(id='SIM',date='2026-01-12',code='330600',name='低空服务演练',number='SIM-1',
                      buyer='示例单位',lot=None,stage='合同',start='2026-01-01',end='2026-12-31',related=True)

    def alert(self,asof='2026-12-15',**fields):
        return b._renewal_scan([dict(self.row,**fields)],asof)['预警'][0]

    def test_calendar_reference(self):
        for start,span,expected in [('2024-02-29',12,'2025-02-28'),('2026-01-31',1,'2026-02-28'),
                                   ('2024-01-31',2,'2024-03-31'),('2024-01-01',12,'2025-01-01')]:
            a=self.alert(start=start,end=None,months=span)
            self.assertEqual(a['日期'],expected)
            self.assertIn('预计',a['类别'])
        self.assertEqual(self.alert(start='2026-01-01',end=None,months=12,asof='2026-12-31')['级别'],'P1')

    def test_missing_or_bad_inputs(self):
        for kwargs in [dict(start=None,months=12),dict(months=True),dict(months=0),
                       dict(months='12'),dict(months=-1),dict(months=2000),
                       dict(start='9999-12-01',months=1),dict(start='2026-02-29',months=1)]:
            a=self.alert(end=None,signed='2026-01-01',**kwargs)
            self.assertEqual((a['级别'],a['日期']),('待核',''))
        for stage in ['结果','公示','意向']:
            self.assertFalse(self.alert(stage=stage,months=12)['日期'])

    def test_exact_end_and_changes(self):
        self.assertEqual(self.alert(start=None)['日期'],'2026-12-31')
        self.assertEqual(self.alert(months=12)['日期'],'2026-12-31')
        self.assertEqual(self.alert(months=6)['级别'],'待核')
        self.assertEqual(self.alert(end='2025-12-31')['日期'],'')
        self.assertEqual(self.alert('2026-12-31')['类别'],'今日届满')
        self.assertEqual(self.alert('2027-01-01')['类别'],'届满后复核')
        self.assertEqual(self.alert('2026-12-24')['级别'],'P0')
        self.assertEqual(self.alert('2026-12-23')['下一提醒日'],'2026-12-24')

    def test_deadlines(self):
        row=dict(stage='采购',deadline='2026-12-16')
        self.assertEqual(self.alert('2026-12-01',**row)['下一提醒日'],'2026-12-09')
        self.assertEqual(self.alert('2026-12-09',**row)['级别'],'P0')
        self.assertEqual(self.alert('2026-12-16',**row)['类别'],'截止时刻待核')
        self.assertEqual(self.alert('2026-12-17',**row)['类别'],'补查结果')
        for d in [None,'2026-02-30','2026-01-11']:
            self.assertEqual(self.alert(stage='采购',deadline=d)['级别'],'待核')

    def test_replay_threshold_and_reappearance(self):
        def run(d,prior=None,present=True):
            return b._renewal_scan([self.row]*2 if present else [],d,prior)
        p=run('2026-12-15')
        saved=copy.deepcopy(p)
        self.assertEqual(len(p['本次提醒']),1)
        again=run('2026-12-16',json.loads(json.dumps(p)))
        self.assertEqual((again['本次提醒'],again['持续数']),([],1))
        self.assertEqual(p,saved)
        changed=run('2026-12-24',again)
        self.assertEqual(changed['升级数'],1)
        missing=run('2026-12-25',changed,False)
        self.assertEqual(missing['未见数'],1)
        missing2=run('2026-12-26',missing,False)
        self.assertEqual(missing2['未见数'],0)
        self.assertEqual(run('2026-12-27',missing2)['恢复数'],1)
        self.assertFalse(changed['已外发'])
        self.assertFalse(changed['允许自动派单'])

    def test_lot_and_region(self):
        rows=[dict(self.row,id='A',lot='01'),dict(self.row,id='B',lot='02'),
              dict(self.row,id='C',code='330604',lot='01')]
        p=b._renewal_scan(rows,'2026-12-25')
        self.assertEqual(len(p['本次提醒']),3)
        self.assertEqual(p,b._renewal_scan(rows[::-1],'2026-12-25'))
        amb=b._renewal_scan(rows+[self.row],'2026-12-25')
        self.assertEqual(sum(a['级别']=='待核' for a in amb['预警']),3)

    def test_correction_cutoff_and_termination(self):
        for stage in ('更正','终止'):
            rows=[self.row,dict(self.row,id='B',stage=stage,date='2026-12-21')]
            p=b._renewal_scan(rows,'2026-12-20')
            self.assertEqual(p['未来排除数'],1)
            q=b._renewal_scan(rows,'2026-12-21',p)
            self.assertEqual(q['预警'][0]['类别'],stage+'复核')
            r=b._renewal_scan([self.row],'2026-12-22',q)
            self.assertEqual(r['预警'][0]['级别'],'待核')
            self.assertFalse(r['预警'][0]['日期'])

    def test_renewed_and_disputed(self):
        updated=dict(self.row,id='B',stage='续签',date='2026-11-01',start='2027-01-01',end='2027-12-31')
        self.assertEqual(b._renewal_scan([self.row,updated],'2026-12-01')['预警'][0]['日期'],'2027-12-31')
        for changes in [dict(name='另一项目'),dict(stage='合同'),dict(date='2026-01-05'),dict(hold=True)]:
            out=b._renewal_scan([self.row,dict(updated,**changes)],'2026-12-01')
            self.assertEqual(out['预警'][0]['级别'],'待核')
        self.assertFalse(b._renewal_scan([dict(self.row,related=False)],'2026-12-01')['预警'])

    def test_newer_result_can_supersede_notice(self):
        p=b._renewal_scan([dict(self.row,id='A',stage='采购',deadline='2026-01-18')],'2026-01-15')
        q=b._renewal_scan([dict(self.row,id='B',stage='结果',date='2026-01-25')],'2026-01-26',p)
        self.assertEqual(q['预警'][0]['类别'],'补查合同')
        self.assertEqual(q['变更数'],1)

    def test_integrity_and_legacy(self):
        self.assertEqual(self.alert(stage='公示',number=None)['类别'],'补查结果')
        self.assertEqual(self.alert(stage='结果',hold=True)['级别'],'待核')
        p=b._renewal_scan([self.row],'2026-12-15')
        with self.assertRaises(ValueError):b._renewal_scan([],'2026-12-01',p)
        p['基准日']='2026-01-13'
        with self.assertRaises(ValueError):b._renewal_scan([],'2026-12-15',p)
        with self.assertRaises(ValueError):b._renewal_scan([self.row,dict(self.row,name='冲突')],'2026-12-15')
        self.assertEqual(b._renewal_selftest()['状态'],'通过')
