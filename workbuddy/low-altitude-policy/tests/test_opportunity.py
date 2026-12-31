"""Regression tests against the actual offline CLI, including its embedded form."""
import copy
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/'src'/'low-altitude-policy'/'scripts'
COMPAT = [SCRIPTS/'batch.py','opportunity']
COMMAND = [sys.executable,'-I','-B','-X','utf8',*(
    COMPAT if 'def op_main(' in (SCRIPTS/'batch.py').read_text(encoding='utf-8')
    else [SCRIPTS/'opportunity.py'])]


def invoke(*args, ok=True):
    proc = subprocess.run([*COMMAND,*args], capture_output=True, encoding='utf-8', timeout=20)
    if ok:
        if proc.returncode:
            raise AssertionError(proc.stderr)
        return json.loads(proc.stdout)
    if proc.returncode == 0:
        raise AssertionError('unsafe or malformed input accepted')
    return proc.stderr


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, obj):
    path.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8')


class OpportunityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.demo = Path(temp.name)/'样例'
        cls.summary = invoke('demo','--out',cls.demo)
        cls.sample = cls.demo/'示例批次'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = load(self.sample/'results.json')
        self.docs = self.data['文件版本']
        self.rows = self.data['项目事件']
        self.n = 0
        (self.root/'evidence').mkdir()
        for file in (self.sample/'evidence').iterdir():
            (self.root/'evidence'/file.name).write_bytes(file.read_bytes())

    def scan(self, day='2030-02-02', cfg=None, source=None, ok=True):
        self.n += 1
        self.dest = self.root/f'本轮{self.n}'
        if not source:
            source = self.root/'results.json'
            save(source,self.data)
        opts = []
        if cfg is not None:
            rules = self.root/'rules.json'
            save(rules,cfg)
            opts = ['--rules',rules]
        invoke('scan',source,'--as-of',day,'--out',self.dest,*opts,ok=ok)
        if not ok:
            self.assertFalse(self.dest.exists())
            return {}
        self.report = load(self.dest/'商机研判.json')
        return {x['事件号']:x for x in self.report['线索']}

    def test_selftest_and_demo(self):
        self.assertTrue(invoke('--selftest')['虚构示例'])
        self.assertEqual(self.summary['线索数'],9)
        initial = self.scan()
        self.assertEqual(initial['04']['同队列评分'],70)
        self.assertEqual(self.report,load(self.demo/'商机研判.json'))
        with (self.dest/'补查清单.csv').open(encoding='utf-8-sig') as f:
            self.assertEqual([r['事件号'] for r in csv.DictReader(f)],['09'])
        invoke('demo','--out',self.demo,ok=False)

    def test_separate_parent_lots_and_amounts(self):
        self.rows[0]['金额'] = 3000.27
        self.rows[4]['项目号'] = 'P01'
        c = self.scan()
        self.assertEqual(c['01']['证据链'][0]['金额'],'3000.27')
        self.assertEqual(c['03']['证据链'][-1]['金额'],'38')
        self.assertEqual(c['03']['处理队列'],'存量跟踪')
        self.assertEqual(c['05']['处理队列'],'投标评估')
        self.assertNotIn('总金额',self.report)
        self.assertNotIn('02',c)
        self.assertEqual(len(c['03']['证据链']),2)

    def test_time_and_duplicate_safety(self):
        c = self.scan('2030-01-25')
        self.assertEqual(list(c),['02'])
        self.assertEqual(len(self.report['未来事件']),9)
        self.assertEqual(c['02']['处理队列'],'补查')  # 核验时间晚于基准日
        self.assertEqual(self.scan('2030-02-16')['05']['处理队列'],'补查')
        self.assertEqual(self.scan('2030-02-17')['05']['处理队列'],'结果待查')
        self.rows.append(copy.deepcopy(self.rows[4]))
        self.scan(ok=False)

    def test_unverified_data_never_become_bids(self):
        self.rows[4]['资格符合'] = 'true'
        self.rows[3]['主体已核'] = False
        self.docs[0]['应取附件数'] = 1
        self.data['资金批次'][0]['原文已核'] = False
        (self.root/'evidence/08.txt').write_bytes(b'changed')
        c = self.scan()
        for i in ('01','04','05','08','10'):
            self.assertEqual(c[i]['处理队列'],'补查')
            self.assertIsNone(c[i]['同队列评分'])
        self.assertIn('SHA-256',' '.join(c['08']['待核']))

    def test_no_test_source_in_production_or_unchecked_owner_domain(self):
        self.data.pop('虚构示例')
        self.docs[3]['原文链接'] = 'https://www.example.com/project'
        self.docs[3]['主体官网已核'] = False
        self.docs[4]['原文链接'] = 'https://www.example.gov.cn/project?token=secret'
        c = self.scan()
        self.assertEqual(c['04']['处理队列'],'补查')
        self.assertEqual(c['05']['证据链'][0]['原文链接'],'')
        self.assertEqual(c['01']['处理队列'],'补查')

    def test_no_scope_no_award_propagation(self):
        self.rows[2]['标包'] = ''
        c = self.scan()
        self.assertEqual(c['01']['处理队列'],'补查')
        self.assertNotEqual(c['02']['处理队列'],'投标评估')
        self.assertEqual(c['05']['处理队列'],'投标评估')

    def test_superseded_and_after_award(self):
        original = self.rows[4]
        self.rows.append(dict(original,事件号='11',日期='2030-02-02',阶段='更正',
                              更正对象='05',更正后阶段='招标公告',截止日='2030-02-01'))
        self.assertEqual(self.scan()['11']['处理队列'],'结果待查')
        self.rows[-1]['更正对象']='04'
        self.assertEqual(self.scan()['11']['处理队列'],'补查')
        self.rows[-1].update(项目号='P01',标包='云资源',更正对象='03',截止日='2030-02-20')
        self.assertEqual(self.scan()['11']['处理队列'],'补查')

    def test_new_round_and_terminal_separation(self):
        self.rows.append(dict(self.rows[4],事件号='11',日期='2030-02-02',轮次='2'))
        c = self.scan()
        self.assertEqual(c['05']['处理队列'],'补查')
        self.assertEqual(c['11']['处理队列'],'投标评估')

    def test_no_spurious_renewal_application_or_generic_matches(self):
        self.rows[7].pop('合同开始')
        self.data['资金批次'][0].update(阶段='招标公告',采购方式='公开招标',截止日='2030-02-22')
        self.rows[4]['项目名称']='普通楼宇'
        self.data['条款'][4]['原文短摘']='新建普通楼宇'
        c = self.scan()
        self.assertTrue(all(c[k]['处理队列']=='补查' for k in ['05','08','10']))

    def test_noncompeting_bids_and_same_day_conflicts(self):
        self.rows[4]['采购方式'] = '单一来源'
        self.assertEqual(self.scan()['05']['处理队列'],'排除')
        self.rows.append(dict(self.rows[4],事件号='11',采购方式='公开招标'))
        self.assertEqual(self.scan()['11']['处理队列'],'补查')

    def test_removal_and_csv_injection(self):
        self.rows[4]['采购人']=' =1+2'
        opts = invoke('rules')
        opts['排除词']=['机巢']
        c = self.scan(cfg=opts)
        self.assertEqual(c['05']['处理队列'],'排除')
        with (self.dest/'商机清单.csv').open(encoding='utf-8-sig') as f:
            row = next(x for x in csv.DictReader(f) if x['事件号']=='05')
        self.assertEqual(row['主体'],"'=1+2")
        opts['权重']['进入条件']=30
        self.scan(cfg=opts,ok=False)

    def test_export_tables_and_empty_plan(self):
        export = self.root/'核查'
        export.mkdir()
        for n,key in [(2,'文件版本'),(4,'条款'),(6,'资金批次'),(7,'项目事件')]:
            keys = sorted(set().union(*(set(r) for r in self.data[key])))
            with (export/f'{n:02}_{key}.csv').open('w',encoding='utf-8-sig',newline='') as f:
                writer = csv.DictWriter(f, fieldnames=keys)
                writer.writeheader()
                for row in self.data[key]:
                    if key == '文件版本':
                        row = dict(row, 原文链接='https://example.gov.cn/'+row['版本号'])
                    writer.writerow(row)
        c = self.scan(source=export)
        self.assertEqual(c['05']['处理队列'],'投标评估')
        self.assertEqual(c['10']['处理队列'],'申报评估')
        self.data={'项目事件':[],'资金批次':[],'条款':[]}
        self.assertEqual(self.scan(),{})

    def test_issuer_not_implementation_and_negative_words(self):
        self.rows[4].pop('实施地区')
        self.data['条款'][9]['原文短摘'] = '本期不再申报'
        cards = self.scan()
        self.assertEqual(cards['05']['地区'],'')
        self.assertEqual(cards['05']['处理队列'],'补查')
        self.assertEqual(cards['10']['处理队列'],'补查')

    def test_clause_without_project_is_not_a_bid(self):
        self.rows.pop(4)
        c = self.scan()
        self.assertEqual(c['C05']['处理队列'],'地区观察')
        self.assertEqual(c['C05']['同队列评分'],None)


if __name__ == '__main__':
    unittest.main()
