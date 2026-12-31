"""Exercise CLI staging and reconciliation with invented local fixtures only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
BINDING = '示例团队/样例归档'
BIND_ARGS = ('--bind', BINDING, '--space-id', 's-1', '--folder-id', 'root-1')


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


class TeamCliTests(unittest.TestCase):
    def invoke(self, *args, error=False):
        proc = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), *map(str, args)],
                              cwd=self.work, capture_output=True, encoding='utf-8', timeout=20)
        self.assertEqual(proc.returncode, 2 if error else 0, proc.stderr or proc.stdout)
        if error:
            self.assertNotIn('Traceback', proc.stderr)
            return
        return json.loads(proc.stdout)

    def team(self, *args, error=False):
        return self.invoke('team', self.folder, '--workspace', self.work, *args, error=error)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name) / '任务 空间'
        self.work.mkdir()
        self.folder = self.work / '新批次'
        self.binding = self.work / '政策归档目标.json'
        self.manifest = self.folder / '续查' / '团队归档.json'
        self.receipt = self.folder / 'readback.json'
        plan = self.invoke('plan', '--region', '示例省/示例市', '--group', 'Q-C04',
                           '--topic', '示例', '--start', '2025-01-01', '--as-of', '2025-12-31',
                           '--out', self.folder)
        self.scope = plan['范围号']
        evidence = self.folder / 'evidence'
        evidence.mkdir()
        self.results = self.folder / 'results.json'
        data = load(self.results)
        url = 'https://example.gov.cn/synthetic.html'
        main, annex = b'<p>synthetic policy</p>', b'synthetic annex'
        (evidence / 'main.html').write_bytes(main)
        (evidence / 'annex.txt').write_bytes(annex)
        (evidence / 'other.txt').write_bytes(b'not approved')
        data['文件版本'] = [dict(版本号='V1',文件号='F1',标题='示例办法',制发机关='示例机关',
                               地区='示例市',发文地区='示例省/示例市',发文层级='市级',文种='办法',
                               正文='完整',公开归档=True,应取附件数=1,状态='历史',效力依据='示例',
                               原件定位='第1段',原件路径='evidence/main.html',原文链接=url,
                               摘要值=hashlib.sha256(main).hexdigest())]
        data['附件'] = [dict(版本号='V1',附件号='A1',名称='示例附表',角色='表格',链接=url,
                           路径='evidence/annex.txt',定位='第一行',公开归档=True,状态='已核',
                           完整性='完整',可读性='可读',摘要值=hashlib.sha256(annex).hexdigest())]
        data['条款'] = [dict(条款号='C1',版本号='V1',位置='第1段',原文短摘='synthetic policy')]
        save(self.results, data)
        self.original = self.results.read_bytes()

    def staged(self):
        report = self.team(*BIND_ARGS)
        self.assertEqual(report['范围号'], self.scope)
        self.assertEqual(report['待核上传数'], 2)
        self.assertEqual(report['已核回执数'], 0)
        return load(self.manifest)

    def mock_readback(self, manifest):
        result = {k:manifest[k] for k in ('目标','空间标识','根目录标识','范围号','格式','工作空间')}
        result['回执'] = []
        for i, obj in enumerate(manifest['待核上传']):
            raw = (self.folder / obj['暂存路径']).read_bytes()
            result['回执'].append(dict(摘要值=obj['摘要值'],远端路径=obj['远端路径'],
                                      文件标识=f'fake-{i}',状态='已上传' if i==0 else '已复用',
                                      远端摘要=hashlib.sha256(raw).hexdigest(),远端大小=len(raw)))
        return result

    def reconcile(self, simulated, error=False):
        save(self.receipt, simulated)
        return self.team('--receipts', self.receipt.name, error=error)

    def test_actual_staging_and_conflicts(self):
        self.team(error=True)
        self.assertFalse(self.manifest.exists())
        doc = self.staged()
        self.assertEqual(doc['目标'], '资料库/团队资料/'+BINDING)
        self.assertEqual([x['附件号'] for x in doc['待核上传']], ['', 'A1'])
        for record in doc['待核上传']:
            suffix = '市级/示例省/示例市/示例办法/'+record['文件名']
            self.assertEqual(record['远端路径'], doc['目标']+'/'+suffix)
            self.assertEqual(record['暂存路径'], '续查/待上传/'+suffix)
            staged = self.folder / record['暂存路径']
            self.assertEqual(staged.read_bytes(), (self.folder/record['路径']).read_bytes())
            self.assertEqual(hashlib.sha256(staged.read_bytes()).hexdigest(), record['摘要值'])
        self.assertEqual(sum(p.is_file() for p in (self.folder/'续查'/'待上传').rglob('*')), 2)
        self.assertEqual(self.staged(), doc)
        original = self.binding.read_bytes()
        for bad in ('其他团队/样例归档','示例团队/其他目录','示例团队/../路径'):
            self.team('--bind',bad,'--space-id','s-1','--folder-id','root-1',error=True)
        self.team('--bind',BINDING,'--space-id','other','--folder-id','root-1',error=True)
        self.team('--space-id','other',error=True)
        self.team('--folder-id','other',error=True)
        self.assertEqual(self.binding.read_bytes(), original)
        conflict = self.folder / doc['待核上传'][0]['暂存路径']
        conflict.write_bytes(b'changed')
        self.team(error=True)
        self.assertEqual(conflict.read_bytes(), b'changed')
        self.assertEqual(self.results.read_bytes(), self.original)

    def test_reject_bad_scope_target_and_files_without_changing_previous_state(self):
        doc = self.staged()
        good = self.mock_readback(doc)
        for key in ('范围号','目标','空间标识','根目录标识'):
            with self.subTest(field=key):
                self.reconcile({**good,key:'different'}, error=True)
        a, b = good['回执']
        for patch in [{'远端路径':b['远端路径']},{'远端路径':'其他目录/'+a['远端路径']},
                      {'摘要值':b['摘要值']},{'远端摘要':'0'*64},{'远端大小':a['远端大小']+1},
                      {'文件标识':''},{'状态':'待核'}]:
            with self.subTest(change=patch):
                self.reconcile({**good,'回执':[{**a,**patch}]}, error=True)
        self.reconcile({**good, '回执':[a, a]}, error=True)
        self.reconcile({**good, '回执':[a, {**b,'文件标识':a['文件标识']}]}, error=True)
        self.assertEqual(load(self.manifest), doc)

    def test_partial_complete_and_fresh_reconciliation(self):
        doc = self.staged()
        good = self.mock_readback(doc)
        partial = self.reconcile({**good, '回执':good['回执'][:1]})
        self.assertEqual((partial['待核上传数'],partial['已核回执数']), (1,1))
        self.assertEqual(load(self.manifest)['待核上传'][0]['附件号'],'A1')
        full = self.reconcile(good)
        self.assertEqual((full['待核上传数'],full['已核回执数']), (0,2))
        self.assertEqual(load(self.manifest)['已核回执'], good['回执'])
        self.assertEqual(self.reconcile(good), full)
        clean = self.team()
        self.assertEqual((clean['待核上传数'],clean['已核回执数']), (2,0))
        self.assertEqual(self.results.read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()
