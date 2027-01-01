"""One owner, one table. Only the simulated client appends CSV rows or transfers bytes."""
import hashlib
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

import test_automation as fixture
import test_incidents

b = fixture.batch


def sha(data):
    return hashlib.sha256(data).hexdigest()


class SingleLoop(unittest.TestCase):
    def setUp(self):
        c = self.c = fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        c.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.initial = c.sheet.read_bytes()

    def send(self, *source):
        c = self.c
        before = c.sheet.read_bytes()
        grant = c.auto('prepare', *source, *c.window_args(False))
        record = c.root / (grant['记录号'] + '.json')
        b.write(record, grant)
        check = c.cli('rowcheck', 'payload', '--workspace', c.work, '--sheet', c.sheet,
                      '--facts', c.facts, '--window', c.window, '--grant', record)
        self.assertTrue(check['写前复核通过'])
        self.assertFalse(check['允许写入'])
        row = c.append(*source, prepared=grant)
        self.assertTrue(c.sheet.read_bytes().startswith(before))
        if source[0] == '--delta':
            result = c.board('verify', *source[:2])
        else:
            result = c.board('verify', *source, '--workspace', c.work, '--facts', c.facts)
        self.assertEqual(result['记录号'], [row['记录号']])
        return row

    def order(self, mode, *args):
        c = self.c
        head = c.board('show')['最新任务'][0]
        delta = c.root / (mode + '.csv')
        before = c.sheet.read_bytes()
        c.cli('order', 'stage', *c.auto_args('resume')[2:], '--table-id', c.table, '--task', c.task,
              '--head', head['记录号'], '--mode', mode, *args, '--human', '--out', delta)
        self.assertEqual(c.sheet.read_bytes(), before)
        row = self.send('--delta', delta, '--human')
        self.assertEqual((row['类型'], row['结果']), ('指令', mode))
        self.assertEqual(c.board('show')['最新任务'], [head])
        return row

    def start(self):
        c = self.c
        work = c.claim()
        self.run = work['运行号']
        self.head = work['任务']['记录号']
        self.job = ['--task', c.task, '--head', self.head]
        self.local = [*self.job, '--run', self.run]
        folder = self.folder = Path(work['建议批次目录'])
        region = work['任务']['地区']
        scope = c.cli('plan', '--region', region, '--exact-region', '--group', 'Q-B02', '--topic', '演示',
                      '--start', '2024-01-01', '--as-of', '2025-01-01', '--out', folder)['范围号']
        (folder/'evidence').mkdir()
        (folder/'logs').mkdir()
        raw = b'%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF'
        (folder/'evidence/V002.pdf').write_bytes(raw)
        self.key = sha(raw)
        found = dict(发文地区=region, 制发机关='演示机关', 标题='演示归档办法',
                     本件文号='样例〔2024〕2号', 原文链接='https://example.gov.cn/demo.pdf')
        results = b.read(folder/'results.json')
        results['文件版本'].append(dict(**found, 版本号='V002', 文件号='F002', 发文层级='市级',
             地区='演示市', 文种='办法', 应取附件数=0, 状态='现行有效', 效力依据='演练有效文件清单',
             正文='完整', 公开归档=True, 原件定位='第一页', 原件路径='evidence/V002.pdf', 摘要值=self.key))
        results['条款'].append(dict(条款号='C001', 版本号='V002', 位置='第一页', 原文短摘='演练片段'))
        (folder/'results.json').write_text(json.dumps(results), encoding='utf8')
        b.write(folder/'logs/found.json', dict(范围号=scope, 候选=[found]))
        c.auto('checkpoint', *self.local, '--folder', folder)
        self.assertTrue(c.auto('resume', '--run', self.run)['允许开工'])
        self.remote = []

    def collab(self, action, *options, reject=False):
        c = self.c
        before = c.sheet.read_bytes()
        (self.folder/'logs/live.csv').write_bytes(before)
        data = {k:c.binding[k] for k in ('表标识','空间标识','根目录标识','目标')}
        data.update(读取时间=c.now.isoformat(), 总表摘要=sha(before), 目录完整=True, 远端文件=self.remote)
        (self.folder/'logs/team.json').write_text(json.dumps(data), encoding='utf8')
        result = c.cli('collab', self.folder, *self.job, '--workspace', c.work, '--table-id', c.table,
                       '--auto-run', self.run, '--action', action, '--sheet', 'logs/live.csv',
                       '--snapshot', 'logs/team.json', '--candidates', 'logs/found.json', *options,
                       reject=reject)
        self.assertEqual(c.sheet.read_bytes(), before)
        return result

    def archive(self):
        c = self.c
        plan = self.collab('plan')
        self.assertEqual(plan['判断'][0]['处置'], '补抓缺失')
        staged = c.cli('team', self.folder, '--workspace', c.work)
        self.assertEqual(staged['待核上传数'], 1)
        args = ['--key', self.key, '--run', plan['运行号']]
        grant = self.collab('upload', *args)
        self.assertTrue(grant['允许上传'])
        self.assertIn('/国家/示例省/演示市/演示归档办法/', grant['远端路径'])
        # Simulate a successful external upload whose reply was lost. Never send twice.
        dest = c.root/'remote.pdf'
        with dest.open('xb') as fh:
            fh.write((self.folder/grant['暂存路径']).read_bytes())
        self.assertFalse(self.collab('upload', *args)['允许上传'])
        download = self.folder/'logs/download.pdf'
        download.write_bytes(dest.read_bytes())
        data = download.read_bytes()
        self.assertEqual(sha(data), self.key)
        self.remote.append(dict(文件标识='remote-v002', 远端路径=grant['远端路径'],
                                大小=len(data), 摘要值=sha(data), 已核=True))
        restored = self.collab('plan')['上传恢复'][0]
        self.assertEqual((restored['状态'], restored['原运行号']), ('可核销', plan['运行号']))
        settled = self.collab('settle', *args)
        self.assertEqual(settled['状态'], '已核')
        self.assertEqual(self.collab('plan')['未入索引'], ['remote-v002'])
        receipt = self.folder/'logs/index.json'
        b.write(receipt, {**settled['回执'], **settled['索引草稿']})
        queue = ['queue', *self.local, '--event', 'index', '--data', receipt]
        index = self.send('--packet', c.packet(c.auto(*queue), '登记'))
        self.assertEqual((index['类型'], index['状态']), ('原件', '已回读'))
        self.assertFalse(c.auto(*queue).get('待投递或核对'))
        done = self.collab('plan')
        self.assertEqual((done['未入索引'], done['上传恢复'], done['团队当前索引数']), ([], [], 1))
        self.assertFalse(self.collab('upload', '--key', self.key, '--run', done['运行号'])['允许上传'])
        self.assertEqual(c.board('show')['当前原件索引数'], 1)

    def feedback(self):
        c = self.c
        item = c.root/'incident.json'
        b.write(item, test_incidents.incident('demo-source-blocked'))
        issue = ['issue', *self.local, '--data', item]
        packet, = test_incidents.matching(c.auto(*issue))
        event = self.send('--packet', Path(packet['文件']))
        self.assertEqual(event['类型'], '异常')
        self.assertFalse(test_incidents.matching(c.auto(*issue)))
        return event['记录号']

    def test_single_owner_archive_feedback_and_resume(self):
        c = self.c
        self.start()
        action = self.order('优先归档', '--object', 'V002')
        live = c.auto('resume', '--run', self.run)
        self.assertTrue(live['允许开工'])
        self.assertEqual(live['当前指令']['记录号'], action['记录号'])
        self.assertEqual(live['当前指令']['结果'], '优先归档')
        self.archive()
        event = self.feedback()
        pause = self.order('暂停采集', '--issue', event)
        self.assertEqual(json.loads(pause['数据'])['关联异常'], event)
        self.assertFalse(c.auto('resume', '--run', self.run)['允许开工'])
        self.order('恢复常规')
        again = c.auto('resume', '--run', self.run)
        self.assertTrue(again['允许开工'])
        self.assertEqual(again['任务']['记录号'], self.head)
        rows = b.board_read(c.sheet)
        self.assertTrue(c.sheet.read_bytes().startswith(self.initial))
        self.assertEqual([r['动作'] for r in rows if r['类型']=='任务'], ['发布','领取'])
        self.assertEqual(sum(r['类型']=='原件' for r in rows), 1)
        self.assertEqual(sum(r['记录号']==event for r in rows), 1)
        self.assertTrue(c.auto('finish', '--run', self.run, '--pause-reason', '用户暂停')['已结束'])

    def test_paused_worker_cannot_use_previously_granted_session(self):
        self.start()
        first = self.collab('plan')
        self.c.cli('team', self.folder, '--workspace', self.c.work)
        self.order('暂停采集')
        self.collab('upload', '--run', first['运行号'], '--key', self.key, reject=True)
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))
        self.assertFalse(self.c.auto('resume', '--run', self.run)['允许开工'])

    def test_pause_before_claim_and_explicit_resumption(self):
        c = self.c
        c.publish()
        self.order('暂停采集')
        first = c.tick()
        self.assertFalse(first['允许开工'])
        self.assertFalse(first.get('待投递或核对'))
        self.order('恢复常规')
        claim = c.auto('resume', '--run', first['运行号'])
        row = self.send('--packet', c.packet(claim, '领取'))
        self.assertEqual(row['状态'], '执行中')

    def test_pause_after_claim_packet_blocks_write_until_owner_resumes(self):
        c = self.c
        c.publish()
        tick = c.tick()
        packet = c.packet(tick, '领取')
        pending = packet.read_bytes()
        self.order('暂停采集')
        before = c.sheet.read_bytes()
        c.auto('prepare', '--packet', packet, *c.window_args(False), reject=True)
        paused = c.auto('resume', '--run', tick['运行号'])
        self.assertFalse(paused['允许开工'])
        self.assertFalse(paused.get('待投递或核对'))
        self.assertEqual(packet.read_bytes(), pending)
        self.assertEqual(c.sheet.read_bytes(), before)
        self.order('恢复常规')
        again = c.auto('resume', '--run', tick['运行号'])
        self.assertEqual(c.packet(again, '领取'), packet)
        self.assertEqual(packet.read_bytes(), pending)
        row = self.send('--packet', packet)
        self.assertEqual(c.auto('resume', '--run', tick['运行号'])['任务'], row)
        self.assertEqual(sum(r['动作']=='领取' for r in b.board_read(c.sheet)), 1)

    def record_attempt(self, result, code):
        c = self.c
        folder = self.folder
        path = 'evidence/' + code + '.txt'
        (folder/path).write_text(result, encoding='utf8')
        item = dict(编号='检索日志:S0001', 方法='政务公开栏目', 网址='https://example.gov.cn/columns',
                    证据=path, 结果=result, 原因='栏目暂未载入' if result=='受阻' else '已核首屏', 下一步='核实下一页')
        rel = 'logs/' + code + '.json'
        b.write(folder/rel, dict(范围号=b.read(folder/'plan.json')['范围号'], 记录=[item]))
        c.cli('next', folder, '--record', rel)
        check = c.auto('checkpoint', *self.local, '--folder', folder)
        packet, = test_incidents.matching(check, code)
        event = self.send('--packet', Path(packet['文件']))
        self.assertFalse(test_incidents.matching(c.auto('resume', '--run', self.run), code))
        return event['记录号']

    def test_checkpoint_reports_block_and_recovery_after_directed_retry(self):
        self.start()
        event = self.record_attempt('受阻', 'SOURCE_BLOCKED')
        command = self.order('指定补查', '--object', 'S0001', '--issue', event)
        view = self.c.auto('resume', '--run', self.run)
        self.assertTrue(view['允许开工'])
        self.assertEqual(view['当前指令']['记录号'], command['记录号'])
        resolved = self.record_attempt('进展', 'SOURCE_RESUMED')
        self.assertNotEqual(event, resolved)
        self.assertEqual(self.c.board('show')['任务状态'], {'执行中': 1})
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)
