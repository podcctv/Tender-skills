"""Exercise the real CLI against a private owner, disposable CSV and simulated drive."""
import json
import os
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_retired_web
import test_solo_intake as solo


fixture = solo.fixture
b = fixture.b


class IntakeFences(unittest.TestCase):
    def setUp(self):
        # The preceding single-document order must not implicitly authorize the new batch.
        s = self.s = solo.SoloIntake()
        self.addCleanup(s.doCleanups)
        s.setUp()
        self.c, self.f, self.folder = s.c, s.f, s.folder
        self.delta = self.c.root/'group.csv'

    def intake(self, step, *args, reject=False, snapshot=None, run=None):
        c, f = self.c, self.f
        before = c.sheet.read_bytes()
        self.s.live.write_bytes(before)
        c.auto_args('resume')  # Recreate readback facts without changing the grant.
        team = {k:c.binding[k] for k in ('表标识', '空间标识', '根目录标识', '目标')}
        team.update(读取时间=c.now.isoformat(), 总表摘要=fixture.sha(before),
                    目录完整=True, 远端文件=f.remote)
        team.update(snapshot or {})
        (self.folder/'logs/team.json').write_text(json.dumps(team), encoding='utf8')
        scope = ['--run', run or f.run] if step == 'next' else []
        result = c.cli('intake', step, '--workspace', c.work, '--sheet', self.s.live,
                       '--facts', c.facts, '--folder', self.folder, '--snapshot', 'logs/team.json',
                       *f.job, *scope, *args, reject=reject)
        self.assertEqual(c.sheet.read_bytes(), before)
        self.assertEqual(self.s.live.read_bytes(), before)
        if not reject:
            self.assertFalse(result.get('允许直接写表'))
            if step == 'next':
                self.assertIs(result['允许上传'], False)
        return result

    def stage(self, *args, out=None, **options):
        return self.intake('stage', '--human', '--out', out or self.delta, *args, **options)

    def activate(self, *args):
        staged = self.stage(*args)
        self.assertEqual(staged['差量行数'], 1)
        row = self.f.send('--delta', self.delta, '--human')
        self.assertEqual((row['类型'], row['结果']), ('指令', '批量归档'))
        view = self.c.auto('resume', '--run', self.f.run)
        self.assertTrue(view['允许开工'])
        self.assertEqual(view['当前指令']['记录号'], row['记录号'])
        return view

    def add_second_pdf(self):
        path = self.folder/'results.json'
        data = b.read(path)
        body = b'%PDF-1.7\n5 0 obj\n<<>>\nendobj\n%%EOF'
        (self.folder/'evidence/V005.pdf').write_bytes(body)
        data['文件版本'].append(dict(data['文件版本'][0], 版本号='V005', 文件号='F005',
            标题='演示应急预案', 本件文号='样例〔2024〕5号', 原文链接='https://example.gov.cn/other.pdf',
            原件路径='evidence/V005.pdf', 摘要值=fixture.sha(body)))
        data['条款'].append(dict(条款号='C005', 版本号='V005', 位置='第一页', 原文短摘='演练片段'))
        path.write_text(json.dumps(data), encoding='utf8')
        self.c.auto('checkpoint', *self.f.local, '--folder', self.folder)
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])

    def no_ticket(self):
        self.assertFalse(list((self.folder/'续查').glob('上传断点-*.json')))
        self.assertFalse(self.f.remote)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def pending_index(self):
        ticket, permit = self.s.upload_once()
        self.s.list_and_download(permit)
        proof = self.s.solo('settle', '--ticket', ticket, '--download', self.s.download)
        view = self.c.auto('queue', *self.f.local, '--event', 'index', '--data', proof['索引输入'])
        return self.c.packet(view, '登记')

    def withdraw_permission(self):
        path = self.folder/'results.json'
        data = b.read(path)
        data['文件版本'][0]['公开归档'] = False
        path.write_text(json.dumps(data), encoding='utf8')

    def test_rejects_unapproved_duplicate_or_out_of_range_request(self):
        self.intake('stage', '--out', self.delta, reject=True)
        for args in [('--limit', '0'), ('--limit', '21'), ('--version', 'V002', '--version', 'V002')]:
            with self.subTest(args=args):
                self.stage(*args, reject=True)
                self.assertFalse(self.delta.exists())
        self.no_ticket()

    def test_even_valid_pdf_requires_fresh_complete_sheet_and_tree(self):
        for fields in [dict(目录完整=False), dict(总表摘要='a'*64), dict(表标识='other'),
                       dict(读取时间=(self.c.now-timedelta(minutes=6)).isoformat())]:
            with self.subTest(changes=fields):
                self.stage(snapshot=fields, reject=True)
                self.assertFalse(self.delta.exists())
        self.no_ticket()

    def test_wrong_preview_or_replaced_manifest_cannot_start_an_upload(self):
        self.stage('--expect', '0'*64, reject=True)
        self.assertFalse(self.delta.exists())
        view = self.activate()
        self.assertEqual(self.intake('next')['下一件'], 'V002')
        path = self.folder/'logs'/('intake-'+view['清单号']+'.json')
        manifest = b.read(path)
        manifest['清单'][0]['摘要值'] = '0'*64
        path.write_text(json.dumps(manifest), encoding='utf8')
        self.intake('next', reject=True)
        self.s.solo('plan', reject=True)
        self.no_ticket()

    def test_permission_withdrawn_after_stage_rejects_management_append(self):
        suggested = self.intake('preview')
        self.assertEqual(self.stage('--expect', suggested['清单号'])['差量行数'], 1)
        self.withdraw_permission()
        self.c.auto('prepare', '--delta', self.delta, '--human', *self.c.window_args(False), reject=True)
        self.no_ticket()

    def test_human_approval_does_not_expand_or_duplicate_on_replay(self):
        self.add_second_pdf()
        self.activate('--version', 'V002')
        delta = self.c.root/'again.csv'
        self.assertEqual(self.stage('--version', 'V002', out=delta)['差量行数'], 0)
        self.assertFalse(delta.exists())
        for _ in range(2):
            self.assertEqual(self.intake('next')['下一件'], 'V002')
        self.s.solo('plan', version='V005', reject=True)
        self.no_ticket()

    def test_pause_invalidates_ticket_before_next_resume(self):
        self.activate()
        self.assertEqual(self.intake('next')['下一件'], 'V002')
        ticket = self.s.solo('plan')['查重运行号']
        self.f.order('暂停采集')
        self.s.solo('authorize', '--ticket', ticket, reject=True)
        self.assertFalse(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        self.stage(out=self.c.root/'paused.csv', reject=True)
        self.no_ticket()

    def test_no_grant_between_board_append_and_resume(self):
        self.assertEqual(self.stage()['差量行数'], 1)
        self.f.send('--delta', self.delta, '--human')
        self.intake('next', reject=True)
        self.no_ticket()

    def test_solo_plan_from_previous_order_is_not_a_batch_ticket(self):
        stale = self.s.solo('plan')['查重运行号']
        self.activate()
        self.assertEqual(self.intake('next')['下一件'], 'V002')
        self.s.solo('authorize', '--ticket', stale, reject=True)
        self.no_ticket()

    def test_in_flight_send_blocks_replay_and_later_versions_until_readback(self):
        self.add_second_pdf()
        self.activate('--version', 'V002', '--version', 'V005')
        generation = self.intake('next', '--plan')
        permit = generation['单件计划']
        self.assertFalse(permit['允许上传'])
        ticket = permit['查重运行号']
        self.assertTrue(self.s.solo('authorize', '--ticket', ticket)['允许上传'])
        held = self.intake('next', '--plan')
        self.assertEqual(held['状态'], '暂停对账')
        self.assertFalse(held['下一件'])
        self.assertNotIn('单件计划', held)
        self.s.solo('authorize', '--ticket', ticket, reject=True)
        self.s.solo('plan', version='V005', reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_old_run_and_wrong_run_do_not_advance_the_batch(self):
        self.activate()
        self.assertEqual(self.intake('next')['下一件'], 'V002')
        self.intake('next', run='0'*32, reject=True)
        closed = self.c.auto('finish', '--run', self.f.run, '--pause-reason', '用户暂停')
        self.assertTrue(closed['已结束'])
        self.intake('next', reject=True)
        self.no_ticket()

    def test_client_deadline_rechecked_before_any_new_send(self):
        self.activate()
        budget = self.c.root/'budget.json'
        now = self.c.now
        b.write(budget, dict(读取时间=now.isoformat(), 来源='客户端实际截止', 运行号=self.f.run,
                             截止时间=(now+timedelta(seconds=121)).isoformat()))
        self.assertTrue(self.c.auto('resume', '--run', self.f.run, '--budget', budget)['允许开工'])
        first = self.intake('next', '--plan')
        self.assertEqual(first['有效余秒'], 121)
        ticket = first['单件计划']['查重运行号']
        self.c.now += timedelta(seconds=1)
        held = self.intake('next', '--plan')
        self.assertEqual((held['有效余秒'], held['状态'], held['下一件']), (120, '保留收尾时间', ''))
        self.assertNotIn('单件计划', held)
        self.s.solo('authorize', '--ticket', ticket, reject=True)
        self.c.now += timedelta(seconds=120)
        self.intake('next', reject=True)
        self.no_ticket()

    def test_flag_and_permission_changes_after_plan_cannot_be_uploaded(self):
        self.activate()
        self.intake('next')
        ticket = self.s.solo('plan')['查重运行号']
        results = self.folder/'results.json'
        original = b.read(results)
        for change in (dict(公开归档=False), dict(状态='待核'), dict(本件文号='样例〔2024〕9号')):
            with self.subTest(modified=change):
                data = dict(original, 文件版本=[dict(original['文件版本'][0], **change)])
                results.write_text(json.dumps(data), encoding='utf8')
                self.s.solo('authorize', '--ticket', ticket, reject=True)
        self.no_ticket()

    def test_same_version_with_new_bytes_and_matching_local_metadata_is_not_approved(self):
        self.activate()
        self.intake('next')
        stale = self.s.solo('plan')['查重运行号']
        pdf = self.folder/'evidence/V002.pdf'
        changed = pdf.read_bytes().replace(b'1 0 obj', b'2 0 obj')
        self.assertNotEqual(fixture.sha(changed), self.f.key)
        pdf.write_bytes(changed)
        results = self.folder/'results.json'
        data = b.read(results)
        data['文件版本'][0]['摘要值'] = fixture.sha(changed)
        results.write_text(json.dumps(data), encoding='utf8')
        self.s.solo('authorize', '--ticket', stale, reject=True)
        self.s.solo('plan', reject=True)
        self.no_ticket()

    def test_batch_forbids_ordinary_upload_and_other_business_events_without_history_gaps(self):
        self.activate()
        self.intake('next')
        plan = self.f.collab('plan')
        self.c.cli('team', self.folder, '--workspace', self.c.work)
        self.f.collab('upload', '--run', plan['运行号'], '--key', self.f.key, reject=True)
        self.f.collab('take', '--run', plan['运行号'], '--key', plan['判断'][0]['政策键'], reject=True)
        self.c.auto('queue', *self.f.local, '--event', 'submit', '--result', '演示',
                    '--evidence', '示例台账', reject=True)
        self.no_ticket()

    def test_unrelated_historical_gap_preserved_and_requires_independent_receipt(self):
        progress = self.s.make_unrelated_gap()
        initial = progress.read_bytes()
        view = self.activate()
        self.assertEqual(view['历史缺证数'], 1)
        self.assertFalse(view['允许提交'])
        packet, = fixture.test_incidents.matching(view, 'ATTEMPT_GAP')
        self.f.send('--packet', Path(packet['文件']))
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        self.assertEqual(self.intake('next')['下一件'], 'V002')
        ticket, permit = self.s.upload_once()
        self.s.list_and_download(permit)
        self.s.solo('settle', '--ticket', '0'*32, '--download', self.s.download, reject=True)
        self.s.solo('settle', '--ticket', ticket, '--download', permit['暂存路径'], reject=True)
        self.assertFalse(list((self.folder/'logs').glob('solo-index-*.json')))
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)
        self.assertEqual(progress.read_bytes(), initial)

    def test_index_needs_original_path_and_payload_even_without_history_gaps(self):
        self.activate()
        self.intake('next')
        ticket, permit = self.s.upload_once()
        self.s.list_and_download(permit)
        proof = self.s.solo('settle', '--ticket', ticket, '--download', self.s.download)
        index = Path(proof['索引输入'])
        copied = index.with_name('copied.json')
        copied.write_bytes(index.read_bytes())
        queue = ('queue', *self.f.local, '--event', 'index', '--data')
        self.c.auto(*queue, copied, reject=True)
        forged = dict(b.read(index), 文件标识='other-file')
        false_path = index.with_name('solo-index-'+b._fp(forged)+'.json')
        b.write(false_path, forged)
        self.c.auto(*queue, false_path, reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_pause_after_queue_prevents_index_append(self):
        self.activate()
        packet = self.pending_index()
        self.f.order('暂停采集')
        self.c.auto('prepare', '--packet', packet, *self.c.window_args(False), reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)
        self.assertEqual(len(self.f.remote), 1)

    def test_permission_withdrawn_after_queue_prevents_index_append(self):
        self.activate()
        packet = self.pending_index()
        self.withdraw_permission()
        self.c.auto('prepare', '--packet', packet, *self.c.window_args(False), reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)
        self.assertEqual(len(self.f.remote), 1)

    def test_workspace_marker_alone_cannot_substitute_for_actual_verification(self):
        self.add_second_pdf()
        view = self.activate('--version', 'V002', '--version', 'V005')
        row = self.f.send('--packet', self.pending_index())
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        self.assertEqual(self.intake('report')['下一件'], 'V002')
        logs = self.folder/'logs'
        manifest = b.read(logs/('intake-'+view['清单号']+'.json'))
        fake = dict(指令号=view['当前指令']['记录号'], 原件登记=row['记录号'],
                    核对摘要=b._fp([row, manifest['清单'][0]]))
        b.write(logs/('intake-ok-'+b._fp(fake)+'.json'), fake)
        self.assertEqual(self.intake('report')['下一件'], 'V002')
        self.s.solo('plan', version='V005', reject=True)

    def test_index_append_is_not_a_final_check_and_cannot_unlock_the_next_file(self):
        self.add_second_pdf()
        self.activate('--version', 'V002', '--version', 'V005')
        row = self.f.send('--packet', self.pending_index())
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        for action in ('report', 'next'):
            pending = self.intake(action)
            self.assertEqual((pending['下一件'], pending['状态'], pending['已复验数']), ('V002', '待复验', 0))
        self.s.solo('plan', version='V005', reject=True)
        self.s.solo('verify', '--download', 'evidence/V002.pdf', reject=True)
        self.assertEqual(self.intake('next')['下一件'], 'V002')
        verified = self.s.solo('verify', '--download', self.s.download)
        self.assertEqual(verified['记录号'], row['记录号'])
        after = self.intake('next')
        self.assertEqual((after['下一件'], after['状态'], after['已复验数']), ('V005', '待归档', 1))
        self.assertEqual(self.c.board('show')['当前原件索引数'], 1)
        self.assertEqual(len(self.f.remote), 1)

    def test_replacing_both_the_proposal_and_its_local_proof_cannot_change_the_settled_node(self):
        self.activate()
        ticket, permit = self.s.upload_once()
        self.s.list_and_download(permit)
        result = self.s.solo('settle', '--ticket', ticket, '--download', self.s.download)
        index = Path(result['索引输入'])
        doc = b.read(index)
        proof = b.read(index.with_name('solo-verified-'+b._fp([self.f.head, doc])+'.json'))
        forged = dict(doc, 文件标识='other-node')
        wrong = index.with_name('solo-index-'+b._fp(forged)+'.json')
        b.write(wrong, forged)
        b.write(index.with_name('solo-verified-'+b._fp([self.f.head, forged])+'.json'),
                dict(proof, 原件=forged))
        self.c.auto('queue', *self.f.local, '--event', 'index', '--data', wrong, reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_renewal_invalidates_old_index_proof_but_original_ticket_can_settle_again(self):
        self.activate()
        self.intake('next')
        ticket, permit = self.s.upload_once()
        self.s.list_and_download(permit)
        settled = self.s.solo('settle', '--ticket', ticket, '--download', self.s.download)
        self.c.now += timedelta(seconds=1)
        renew = self.c.auto('queue', *self.f.local, '--event', 'renew')
        head = self.f.send('--packet', self.c.packet(renew, '续期'))
        self.assertEqual(head['上一记录'], self.f.head)
        self.f.head = head['记录号']
        self.f.job = ['--task', self.c.task, '--head', self.f.head]
        self.f.local = [*self.f.job, '--run', self.f.run]
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        self.c.auto('queue', *self.f.local, '--event', 'index', '--data', settled['索引输入'], reject=True)
        found = self.s.solo('plan')
        self.assertEqual(found['原运行号'], ticket)
        self.assertFalse(found['允许上传'])
        fresh = self.s.solo('settle', '--ticket', ticket, '--download', self.s.download)
        self.assertEqual(fresh['文件标识'], settled['文件标识'])
        self.assertEqual(fresh['状态'], '回执已核，待索引回读')
        self.assertEqual(len(self.f.remote), 1)

    def test_team_inbox_precludes_switch_to_batch_mode(self):
        c = self.c
        c.observation.update(收件目录=c.binding['目标']+'/协作收件', 收件目录标识='inbox-demo',
                             收件目录唯一=True, 可投递=True)
        self.assertTrue(c.auto('bind')['多人协作'])
        self.stage(reject=True)
        self.assertFalse(self.delta.exists())
        self.no_ticket()


class RetiredPageFences(unittest.TestCase):
    def test_retired_html_ticket_stops_blocking_only_after_pdf_and_zip_registration(self):
        old = test_retired_web.RetiredWeb()
        self.addCleanup(old.doCleanups)
        old.setUp()
        c = old.c
        a = SimpleNamespace(sheet=old.logs/'live.csv', snapshot=Path('logs/team.json'),
                            facts=old.logs/'readback.json')

        def reconcile():
            c.call()
            a.sheet.write_bytes((c.folder/'live.csv').read_bytes())
            snap = b.read(c.folder/'snap.json')
            (c.folder/a.snapshot).write_text(json.dumps(snap), encoding='utf8')
            a.facts.write_text(json.dumps({k:snap[k] for k in ('读取时间', '总表摘要')}), encoding='utf8')
            rows = b.board_read(a.sheet)
            state = b._board_state(rows, 'T-1')
            with patch.dict(os.environ, HOME=str(c.home), USERPROFILE=str(c.home)):
                return b._intake_remote(c.folder, a, snap, state, state['现状']['one'], rows)

        self.assertEqual(reconcile()['未决'], {c.key:'sending'})
        c.call('verify-retired', *old.flags)
        plan = c.call('plan', *old.flags)
        key = old.f.zip['上传键']
        args = ['--run', plan['运行号'], '--key', key, *old.flags]
        grant = c.call('upload', *args)
        blob = (c.folder/grant['暂存路径']).read_bytes()
        (old.logs/'archive.zip').write_bytes(blob)
        c.data['远端文件'].append(dict(文件标识='bundle', 已核=True, 大小=len(blob), 摘要值=fixture.sha(blob),
                                  远端路径=grant['远端路径'], 回读路径='logs/archive.zip'))
        old.refresh()
        result = c.call('settle', *args)
        pending = reconcile()
        self.assertEqual(pending['未决'], {c.key:'sending', key:'done'})
        self.assertEqual(pending['未登记'], {'bundle'})
        c.data['索引'].append({**result['回执'], **result['索引草稿']})
        final = reconcile()
        self.assertEqual((len(final['索引']), final['未登记'], final['未决']), (2, set(), {}))
        self.assertEqual(old.f.prior.ticket.read_bytes(), old.saved[old.f.prior.ticket])
