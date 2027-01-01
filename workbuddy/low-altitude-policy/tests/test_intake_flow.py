"""A simulated drive uses separate bytes from the staged file for every independent read."""
import unittest
from pathlib import Path
import test_intake_fences as harness


class BatchFlow(unittest.TestCase):
    def setUp(self):
        h = self.h = harness.IntakeFences()
        self.addCleanup(h.doCleanups)
        h.setUp()
        h.add_second_pdf()
        self.c, self.f, self.folder = h.c, h.f, h.folder
        self.drive = {}

    def start(self):
        args = ['--version', 'V002', '--version', 'V005']
        preview = self.h.intake('preview', *args)
        self.assertEqual(preview['建议版本'], ['V002', 'V005'])
        self.h.activate(*args, '--expect', preview['清单号'])

    def send_one(self, version):
        step = self.h.intake('next', '--plan')
        self.assertEqual((step['状态'], step['下一件']), ('待归档', version))
        ticket = step['单件计划']['查重运行号']
        permit = self.h.s.solo('authorize', '--ticket', ticket, version=version)
        self.assertTrue(permit['允许上传'])
        node = 'remote-'+version
        self.assertNotIn(node, self.drive)
        self.drive[node] = content = (self.folder/permit['暂存路径']).read_bytes()
        self.f.remote.append(dict(文件标识=node, 远端路径=permit['远端路径'], 大小=len(content),
                                  摘要值=harness.fixture.sha(content), 已核=True))
        download = 'logs/readback-'+version+'.pdf'
        (self.folder/download).write_bytes(self.drive[node])
        return ticket, download

    def roundtrip(self, version):
        ticket, download = self.send_one(version)
        recovery = self.h.intake('next', '--plan')
        self.assertEqual((recovery['状态'], recovery['单件计划']['原运行号']), ('核对原票', ticket))
        settled = self.h.s.solo('settle', '--ticket', ticket, '--download', download, version=version)
        self.assertEqual(settled['文件标识'], 'remote-'+version)
        identity = self.c.auto('queue', *self.f.local, '--event', 'index', '--data', Path(settled['索引输入']))
        row = self.f.send('--packet', self.c.packet(identity, '登记'))
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        waiting = self.h.intake('next')
        self.assertEqual((waiting['状态'], waiting['下一件']), ('待复验', version))
        proof = self.h.s.solo('verify', '--download', download, version=version)
        self.assertEqual(proof['记录号'], row['记录号'])

    def test_two_docs_serial_with_replay(self):
        self.start()
        for version in ('V002', 'V005'):
            self.roundtrip(version)
        for cmd in ('report', 'next', 'report'):
            result = self.h.intake(cmd)
            self.assertEqual((result['状态'], result['下一件']), ('本清单已处理', ''))
            self.assertEqual([result[k] for k in ('批准数','已复验数','索引净变化','实物净变化')], [2]*4)
            self.assertEqual(result['未决传输数']+result['未入索引数']+result['本批隔离数'], 0)
        self.assertEqual(len(self.f.remote), 2)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 2)
        self.assertTrue(self.c.auto('finish', '--run', self.f.run, '--pause-reason', '用户暂停')['已结束'])
        self.assertEqual(self.h.intake('report')['已复验数'], 2)
        self.assertEqual(self.h.stage(out=self.c.root/'no-new.csv')['差量行数'], 0)

    def test_pre_send_damage_isolated_and_not_readmitted_by_restoration(self):
        self.start()
        file = self.folder/'evidence/V002.pdf'
        old = file.read_bytes()
        file.write_bytes(b'invalid')
        result = self.h.intake('next')
        self.assertEqual((result['下一件'], result['本批隔离数']), ('V005', 1))
        file.write_bytes(old)
        resumed = self.c.auto('resume', '--run', self.f.run)
        self.assertEqual(resumed['待逐件核对'], ['V005'])
        self.assertEqual(resumed['归档隔离'][0]['代码'], 'PDF_PIN_CHANGED')
        self.roundtrip('V005')
        after = self.h.intake('report')
        self.assertEqual([after[k] for k in ('本批隔离数','已复验数','实物净变化','索引净变化')], [1]*4)
        self.assertEqual(after['下一件'], '')
        self.h.s.solo('plan', reject=True)

    def test_post_send_withdrawal_is_not_an_isolation(self):
        self.start()
        self.send_one('V002')
        self.h.withdraw_permission()
        status = self.h.intake('next')
        self.assertEqual((status['状态'], status['下一件']), ('暂停对账', ''))
        self.assertEqual(status['本批隔离数'], 0)
        self.h.s.solo('plan', version='V005', reject=True)

    def test_incorrect_readback_must_not_trigger_retry(self):
        self.start()
        ticket, download = self.send_one('V002')
        (self.folder/download).write_bytes(b'other')
        self.h.s.solo('settle', '--ticket', ticket, '--download', download, reject=True)
        self.assertEqual(self.h.intake('next')['状态'], '核对原票')
        self.h.s.solo('authorize', '--ticket', ticket, reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_empty_list_never_emits_directive(self):
        for name in ('V002', 'V005'):
            (self.folder/('evidence/'+name+'.pdf')).unlink()
        staged = self.h.stage()
        self.assertEqual((staged['差量行数'], staged['建议版本']), (0, []))
        self.assertFalse(self.h.delta.exists())
        self.h.no_ticket()

    def test_order_before_new_run_survives_expiry_with_receipt_and_no_duplicate_alert(self):
        from datetime import datetime, timedelta
        from unittest.mock import patch
        c, f = self.c, self.f
        # The directory TTL uses the wall clock. Move that clock along with the board clock.
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return c.now.astimezone(tz)
        clock = patch.object(harness.b, 'datetime', Clock)
        clock.start()
        self.addCleanup(clock.stop)
        self.assertTrue(c.auto('finish', '--run', f.run, '--pause-reason', '用户暂停')['已结束'])
        c.now += timedelta(hours=3)
        (self.folder/'evidence/V002.pdf').write_bytes(b'damaged')
        stage = self.h.stage('--limit', '2')
        self.assertEqual(stage['建议版本'], ['V005'])
        order = f.send('--delta', self.h.delta, '--human')
        run = c.tick()
        f.run = run['运行号']
        renewal = f.send('--packet', c.packet(run, '恢复'))
        f.head = renewal['记录号']
        f.job = ['--task', c.task, '--head', f.head]
        f.local = [*f.job, '--run', f.run]
        view = c.auto('resume', '--run', f.run)
        self.assertTrue(view['允许开工'])
        self.assertEqual(view['当前指令']['记录号'], order['记录号'])
        alert, = harness.fixture.test_incidents.matching(view, 'PDF_')
        f.send('--packet', Path(alert['文件']))
        again = c.auto('resume', '--run', f.run)
        self.assertFalse(harness.fixture.test_incidents.matching(again, 'PDF_'))
        self.roundtrip('V005')
        report = self.h.intake('report')
        self.assertEqual([r['版本号'] for r in report['预筛隔离']], ['V002'])
        self.assertTrue(c.auto('finish', '--run', f.run)['已结束'])
        c.now += timedelta(hours=3)
        vacant = c.tick()
        self.assertNotIn('恢复', [p['动作'] for p in vacant.get('待投递或核对', [])])
        self.assertFalse(vacant['允许开工'])
        self.assertEqual(vacant['状态'], '本清单无待办，核对批量报告，禁止扩采')
