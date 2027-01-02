"""Day metrics on disposable owner profiles, real journals and a simulated team drive."""
from datetime import timedelta, timezone
import json
from pathlib import Path
import unittest

import test_crossrun
import test_cyclesearch
import test_incidents
import test_newdoc


b = test_newdoc.b


class DayMetrics(unittest.TestCase):
    setUp = test_newdoc.NewPolicy.setUp
    start = test_newdoc.NewPolicy.start
    cmd = test_newdoc.NewPolicy.cmd
    find = test_newdoc.NewPolicy.find
    args = test_newdoc.NewPolicy.args
    feed = test_cyclesearch.ColumnVisit.feed

    def inputs(self):
        report = self.cmd('report')
        rows = b.board_read(self.c.sheet)
        state = b._board_state(rows, self.c.table)
        job = state['现状'][self.c.task]
        order = b._order_current(state, job)
        manifest = b._intake_list(self.folder, self.c.binding, job, order)
        return self.folder, job, order, manifest, report, rows

    def measure(self, start=None, end=None, inputs=None):
        args = inputs or self.inputs()
        start = start or self.c.now - timedelta(days=1)
        end = end or self.c.now + timedelta(seconds=1)
        before = (self.c.sheet.read_bytes(), b._efficiency_stamp(self.folder))
        result = b._daymetrics_measure(*args, start, end)
        self.assertEqual(before, (self.c.sheet.read_bytes(), b._efficiency_stamp(self.folder)))
        exported = json.dumps(result, ensure_ascii=False)
        for value in (self.c.actor, self.c.task, self.f.run, self.c.table, 'https://', 'example.gov.cn',
                      str(self.folder), args[1]['记录号'], args[2]['记录号'], args[4]['清单号']):
            self.assertNotIn(value, exported)
        return result

    def visit(self, seq, result, raw):
        t = self.cmd('take')
        rel = f'evidence/result{seq}.txt'
        (self.folder/rel).write_bytes(raw)
        record = self.cmd('record', *self.feed(t, 结果=result, 原因='检查栏目', 证据=rel,
                                                  HTTP状态=429 if result=='受阻' else 200))
        self.assertTrue(record['已登记'])
        self.c.now += timedelta(seconds=1)
        return t

    def append_index(self, vid, ticket, download):
        ack = self.h.s.solo('settle', '--ticket', ticket, '--download', download, version=vid)
        packet = self.c.auto('queue', *self.f.local, '--event', 'index', '--data', ack['索引输入'])
        self.f.send('--packet', self.c.packet(packet, '登记'))
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])

    def test_backlog_and_empty_window(self):
        self.assertTrue(b._daymetrics_selftest()['离线通过'])
        self.start('--backlog', '1')
        self.batch.roundtrip('V002')
        inputs = self.inputs()
        self.assertEqual(inputs[4]['已复验数'], 1)
        out = self.measure(inputs=inputs)
        self.assertEqual(out['新件真实入库率']['原清单件数'], 1)
        for key in ('新件真实入库率', '有效采集率', '重复异常率'):
            self.assertEqual([out[key][k] for k in ('分子','分母','比率')], [0,0,None])
        with self.assertRaises(ValueError):
            self.measure(start=self.c.now.replace(tzinfo=None), inputs=inputs)
        with self.assertRaises(ValueError):
            self.measure(start=self.c.now, end=self.c.now, inputs=inputs)
        wrong = dict(inputs[2], 记录号='stale')
        with self.assertRaisesRegex(ValueError, '指令或任务头不符'):
            self.measure(inputs=(*inputs[:2], wrong, *inputs[3:]))

    def test_real_new_item_needs_current_index_and_two_verification_records(self):
        self.start(*self.args)
        stamp = self.c.now
        vid = self.find()['新件版本']
        pending = self.measure()['新件真实入库率']
        self.assertEqual((pending['分子'], pending['分母'], pending['比率']), (0, 1, 0.0))
        ticket, download = self.batch.send_one(vid)
        self.c.now += timedelta(seconds=5)
        self.append_index(vid, ticket, download)
        waiting = self.measure()['新件真实入库率']
        self.assertEqual(waiting['未计入库原因'], {'待复验':1})
        self.h.s.solo('verify', '--download', download, version=vid)
        inputs = self.inputs()
        verified = self.measure(start=stamp.astimezone(timezone(timedelta(hours=8))), inputs=inputs)
        self.assertEqual(verified['新件真实入库率']['比率'], 1.0)
        self.assertEqual(verified['有效采集率']['比率'], 1.0)
        cutoff = self.measure(end=self.c.now, inputs=inputs)['新件真实入库率']
        self.assertEqual(cutoff['未计入库原因'], {'索引不在窗口或授权期':1})
        self.assertIsNone(self.measure(start=self.c.now, inputs=inputs)['新件真实入库率']['比率'])
        self.assertIsNone(self.measure(end=stamp, inputs=inputs)['有效采集率']['比率'])
        proof, = (self.folder/'logs').glob('intake-ok-*.json')
        moved = self.c.root/'held.json'
        proof.rename(moved)
        self.assertEqual(self.measure(inputs=inputs)['新件真实入库率']['未计入库原因'], {'缺少双份复验凭据':1})
        moved.rename(proof)
        ticket_file, = b._collab_home(readonly=True)[0].glob('cycle-column-*.json')
        ticket_file.rename(moved)
        lost = self.measure(inputs=inputs)
        self.assertEqual(lost['有效采集率']['其中缺栏目票数'], 1)
        self.assertEqual(lost['新件真实入库率']['比率'], 0.0)
        moved.rename(ticket_file)
        (self.folder/'logs/d901.json').write_text('{}', encoding='utf8')
        self.assertEqual(self.measure()['新件真实入库率']['未计入库原因'], {'新件材料或证据复核未通过':1})

    def test_late_reconciliation_cannot_count_as_in_window(self):
        self.start(*self.args, '--hours', '1')
        vid = self.find()['新件版本']
        ticket, download = self.batch.send_one(vid)
        test_crossrun.CrossRun.restart(self)
        self.append_index(vid, ticket, download)
        self.h.s.solo('verify', '--download', download, version=vid)
        inputs = self.inputs()
        self.assertEqual(inputs[4]['新件已复验'], 1)
        rate = self.measure(inputs=inputs)['新件真实入库率']
        self.assertEqual((rate['分子'], rate['分母']), (0,1))
        self.assertEqual(rate['未计入库原因'], {'索引不在窗口或授权期':1})

    def test_isolated_discovery_is_not_a_qualified_version(self):
        self.start(*self.args)
        self.assertEqual(self.find(lookup=False)['新件状态'], '隔离')
        out = self.measure()
        self.assertEqual(out['新件真实入库率']['排除原因'], {'隔离':1})
        self.assertIsNone(out['新件真实入库率']['比率'])
        self.assertEqual(out['有效采集率']['分母'], 1)

    def test_replayed_bytes_no_change_blocked_and_lost_proof(self):
        self.start('--all-groups', '--backlog', '0', '--search-limit', '4')
        first = self.visit(1, '进展', b'one public page')
        second = self.c.now
        self.visit(2, '进展', b'one public page')
        self.visit(3, '无新增', b'empty response')
        self.assertTrue(self.c.auto('finish', '--run', self.f.run)['已结束'])
        self.c.now += timedelta(minutes=15)
        self.f.run = self.c.tick()['运行号']
        self.visit(4, '受阻', b'429')
        inputs = self.inputs()
        rate = self.measure(inputs=inputs)['有效采集率']
        self.assertEqual([rate[k] for k in ('分子','分母','进展数','重复进展数','无新增数','受阻数')], [1,4,2,1,1,1])
        self.assertEqual(self.measure(start=second, inputs=inputs)['有效采集率']['比率'], 0.0)
        self.assertEqual(self.measure(end=second, inputs=inputs)['有效采集率']['比率'], 1.0)
        entry = b.read(self.folder/'续查/任务进度.json')['尝试记录'][first['编号']][0]
        saved = b._evidencecare_slot(self.folder, first['范围号'], entry['摘要值'])
        (self.folder/entry['证据']).unlink()
        self.assertEqual(self.measure(inputs=inputs)['有效采集率']['比率'], 0.25)
        saved.rename(self.c.root/'lost')
        missing = self.measure(inputs=inputs)['有效采集率']
        self.assertEqual((missing['分母'], missing['分子'], missing['缺证数']), (4,0,1))

    def test_unattributable_ticket_excluded(self):
        self.start('--group', 'S0001', '--backlog', '0')
        self.visit(1, '进展', b'sample')
        inputs = self.inputs()
        original, = (self.folder/'logs').glob('cycle-observation-*.json')
        original.write_text('{}', encoding='utf8')
        missing = self.measure(inputs=inputs)['有效采集率']
        self.assertEqual((missing['分母'],missing['分子'],missing['缺证数']), (1,0,1))
        private, = b._collab_home(readonly=True)[0].glob('cycle-column-*.json')
        slot = b.read(private)
        slot['指令号'] = 'another-order'
        private.write_text(json.dumps(slot), encoding='utf8')
        rate = self.measure(inputs=inputs)['有效采集率']
        self.assertIsNone(rate['比率'])
        self.assertEqual(rate['排除原因'], {'本机栏目票或持有记录不符':1})

    def test_new_instruction_does_not_recount_previous_find(self):
        self.start(*self.args, '--hours', '1')
        self.batch.roundtrip(self.find()['新件版本'])
        prior = self.inputs()
        self.assertEqual(self.measure(inputs=prior)['新件真实入库率']['分子'], 1)
        self.assertTrue(self.c.auto('finish', '--run', self.f.run)['已结束'])
        self.c.now += timedelta(minutes=75)
        other = self.c.root/'other.csv'
        preview = self.cmd('preview', *self.args)
        self.cmd('stage', *self.args, '--human', '--out', other, '--expect', preview['清单号'])
        self.f.send('--delta', other, '--human')
        current = self.inputs()
        self.assertEqual(current[3]['起始次数'], {'检索日志:S0001':1})
        self.assertIsNone(self.measure(inputs=current)['新件真实入库率']['比率'])
        self.assertIsNone(self.measure(inputs=current)['有效采集率']['比率'])
        with self.assertRaisesRegex(ValueError, '指令或任务头不符'):
            self.measure(inputs=(*prior[:5], current[5]))

    def test_board_details_not_queued_alerts_or_local_merge_counts(self):
        self.start('--group', 'S0001', '--group', 'S0002', '--backlog', '0')
        items = [test_incidents.incident(f'e-{n}', **change) for n,change in enumerate([
            {}, {}, dict(位置='S0002'), dict(环节='下载'), dict(类别='异常'), dict(类别='已恢复'),
            dict(类别='审计提示'), dict(位置='S0003'), dict(摘要='另一原因')])]
        path = self.c.root/'items.json'
        b.write(path, items)
        pending = self.c.auto('issue', *self.f.local, '--data', path)
        packet, = test_incidents.matching(pending)
        self.assertIsNone(self.measure()['重复异常率']['比率'])
        self.f.send('--packet', Path(packet['文件']))
        inputs = self.inputs()
        inputs[4].update(合并提醒=[{'合并次数':1000}])
        rate = self.measure(inputs=inputs)['重复异常率']
        self.assertEqual((rate['分子'], rate['分母'], rate['比率'], rate['涉及表行数']), (1,6,0.1667,1))
        self.assertEqual(rate['明细分类'], {'报错':5,'异常':1})
        self.assertEqual(rate['排除原因'], {'已恢复':1,'审计提示':1,'非本令检索组':1})
        self.assertNotIn(items[0]['摘要'], str(rate))
        self.assertIsNone(self.measure(end=self.c.now, inputs=inputs)['重复异常率']['比率'])
