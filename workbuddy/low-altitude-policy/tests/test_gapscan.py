"""Exercise read-only gap attribution against actual plan/audit/next files in a disposable workspace."""
import argparse
import csv
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import test_automation as fixture
b=fixture.batch


class GapScan(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=b._gap_demo(self.root/'sample')
        self.out=self.root/'out'

    def cli(self,*argv):
        parser=argparse.ArgumentParser()
        b._gap_parser(parser.add_subparsers())
        return b._gap_run(parser.parse_args(['gapscan',*map(str,argv)]))

    def data(self,filename='results.json'):
        return b.read(self.folder/filename)

    def save(self,obj,filename='results.json'):
        (self.folder/filename).write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8')

    def rows(self):
        return {x['检索组']:x for x in b._gap_scan(self.folder)['明细']}

    def journal(self,entry=None):
        p=self.data('plan.json')
        d=self.data()
        return b.next_batch(self.folder,p,d,b.audit(p,d,self.folder),record=entry)

    def test_real_demo_readonly_and_reproducible(self):
        baseline={p:p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        r=self.cli('review',self.folder,self.folder,'--out',self.out)
        self.assertEqual((r['组合数'],r['排除组数'],r['可补发组数'],r['暂缓组数'],r['重复批次']),(4,1,3,0,1))
        self.assertEqual(r['已发布'],0)
        self.assertEqual(baseline,{p:p.read_bytes() for p in self.folder.rglob('*') if p.is_file()})
        self.assertFalse((self.folder/'续查').exists())
        rows=self.rows()
        self.assertEqual(rows['Q-B02']['原因'],['附件待核'])
        self.assertEqual(rows['Q-B02']['对象'],['附件:A1'])
        self.assertIn('未确认末页或时间边界',rows['Q-C01']['原因'])
        self.assertEqual(rows['X1']['原因'],['未查'])
        self.assertTrue(rows['X2']['已完成'])
        demo=self.cli('demo','--out',self.root/'new')
        self.assertEqual(demo['诊断号'],r['诊断号'])
        self.assertTrue(demo['演练'])
        self.assertEqual(len(set(i['缺口号'] for i in rows.values())),4)
        with (self.out/'缺口明细.csv').open(encoding='utf-8-sig') as f:
            self.assertEqual(len(list(csv.DictReader(f))),4)
        with self.assertRaises(FileExistsError):self.cli('review',self.folder,'--out',self.out)
        with self.assertRaises(ValueError):self.cli('review',self.folder,'--out',self.folder/'sub')

    def test_clean_batch_then_lost_attachment_only_opens_related_group(self):
        d=self.data()
        (self.folder/'A1.txt').write_bytes(b'synthetic attachment')
        d['附件'][0].update(**b.file_facts(self.folder,'A1.txt'),链接='https://example.org/attachment',
                           状态='已核',可读性='可读',完整性='完整',定位='第一行')
        self.save(d)
        before=self.rows()['Q-B02']
        self.assertTrue(before['已完成'])
        (self.folder/'A1.txt').unlink()
        after=self.rows()['Q-B02']
        self.assertEqual(before['缺口号'],after['缺口号'])
        self.assertNotEqual(before['诊断号'],after['诊断号'])
        self.assertTrue(after['可补发'])
        self.assertTrue(self.rows()['X2']['已完成'])

    def test_missing_log_and_unmapped_do_not_assign_by_name(self):
        d=self.data()
        d['复核队列'].append(dict(缺口号='L1',对象='浙江省/绍兴市',问题='样例',状态='未核',证据='示例',下一步='查原文'))
        del d['检索日志'][2]
        self.save(d)
        self.assertEqual(self.rows()['X1']['原因'][0],'日志空白')
        self.assertTrue(self.rows()['X2']['已完成'])
        self.assertEqual(b._gap_scan(self.folder)['待定位'][0]['对象'],'L1')
        d0=self.data('D0.json')
        d0['去向']['X']='缺口：L1'
        self.save(d0,'D0.json')
        self.assertEqual(self.rows()['Q-B02']['对象'],['复核队列:L1'])
        self.assertEqual(b._gap_scan(self.folder)['待定位'][0]['对象'],'A1')

    def test_invalid_page_revokes_local_exclusion(self):
        (self.folder/'D3.txt').write_text('403 Forbidden',encoding='utf8')
        entry=self.rows()['X2']
        self.assertFalse(entry['已完成'])
        self.assertIn('分页证据待核',entry['原因'])

    def test_unpinned_page_is_not_a_closed_group(self):
        x=self.data('D3.json')
        del x['页次记录'][0]['快照摘要']
        self.save(x,'D3.json')
        entry=self.rows()['X2']
        self.assertFalse(entry['已完成'] or entry['可补发'])
        self.assertIn('分页快照缺摘要',entry['原因'])

    def test_multisnapshot_conflict_does_not_resolve_by_copy_order(self):
        other=self.root/'second'
        shutil.copytree(self.folder,other)
        self.assertEqual(b._gap_merge([other,self.folder])['重复批次'],1)
        (self.folder/'D3.txt').unlink()
        a=b._gap_merge([other,self.folder])
        self.assertEqual(a,b._gap_merge([self.folder,other]))
        self.assertEqual((a['可补发组数'],a['排除组数'],a['暂缓组数']),(0,0,4))

    def test_stale_or_partial_progress_does_not_trigger_reissue(self):
        record=self.journal()
        self.assertEqual(b._gap_scan(self.folder)['快照号'],record['快照号'])
        (self.folder/'续查'/'异常记录.json').unlink()
        (self.folder/'续查'/'待办队列.json').unlink()
        self.assertTrue(self.rows()['X2']['已完成'])
        (self.folder/'V1.txt').write_bytes(b'invalid')
        self.assertFalse(self.rows()['Q-B02']['可补发'])
        self.assertIn('断点快照与重算不符',self.rows()['X2']['暂缓'])
        self.assertFalse((self.folder/'续查'/'待办队列.json').exists())

    def test_held_routes_and_replaced_history_are_not_retried(self):
        for i in (1,2):
            (self.folder/f'visit{i}.txt').write_bytes(bytes([i]))
            entry=dict(编号='检索日志:S0002',方法='检索'+str(i),网址=f'https://example.org/{i}',
                       结果='受阻',原因='虚构',下一步='核查',证据=f'visit{i}.txt')
            self.save(dict(范围号=self.data()['范围号'],记录=[entry]),'attempt.json')
            self.journal('attempt.json')
        self.assertEqual(self.rows()['Q-C01']['暂缓'],['两路受限待复核'])
        self.assertTrue(self.rows()['X1']['可补发'])
        (self.folder/'visit1.txt').write_bytes(b'changed')
        self.assertIn('尝试证据变化',self.rows()['X1']['暂缓'])
        self.assertFalse(self.rows()['X1']['可补发'])

    def test_team_conflict_stops_retrieval_without_revealing_ids(self):
        self.journal()
        self.save(dict(范围号=self.data()['范围号'],格式='policy-1.2',上传恢复=[dict(状态='路径或内容冲突')],
                       未入索引=['private-id']),'续查/团队查重.json')
        r=b._gap_merge([self.folder])
        self.assertEqual(r['可补发组数'],0)
        self.assertEqual(r['暂缓组数'],4)
        self.assertEqual(r['来源'][0]['归档提示'],{'未入索引':1,'上传恢复':1})
        self.assertNotIn('private-id',json.dumps(r))
        self.assertIn('归档须先对账',self.rows()['X1']['暂缓'])

    def test_blank_plan_all_groups_ready_no_archive_or_real_writes(self):
        path=self.root/'empty'
        b.plan(argparse.Namespace(region=['绍兴市'],group=['Q-B02'],mode='topic',start='2024-01-01',
                                  as_of='2026-12-31',topic='演练',out=path))
        r=b._gap_merge([path])
        self.assertEqual((r['组合数'],r['可补发组数'],r['排除组数']),(6,6,0))
        self.assertFalse((path/'续查').exists())

    def test_no_untrusted_output_or_switching_scope(self):
        d=self.data()
        d['附件'][0].update(附件号='=HYPERLINK("foreign")',公开归档=False)
        d['检索日志'][1]['失败原因']='MY_PRIVATE_CREDENTIAL'
        self.save(d)
        self.cli('review',self.folder,'--out',self.out)
        for f in self.out.iterdir():
            s=f.read_text(encoding='utf-8-sig')
            self.assertNotIn('HYPERLINK',s)
            self.assertNotIn('MY_PRIVATE_CREDENTIAL',s)
        d['范围号']='wrong'
        self.save(d)
        with self.assertRaises(ValueError):self.rows()

    def test_parent_links_blocked(self):
        alias=self.root/'alias'
        try:alias.symlink_to(self.folder,target_is_directory=True)
        except OSError:self.skipTest('system lacks symlinks')
        with self.assertRaises(ValueError):b._gap_merge([alias])
        (self.folder/'续查').symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(ValueError):self.rows()

    def test_shared_attachments_once_multiple_rechecks_distinct_batches_separate(self):
        row=self.data('D3.json')
        row['页次记录'][0].update(结果ID=['X'])
        row['去向']['X']='版本:V1'
        self.save(row,'D3.json')
        data=self.data()
        data['检索日志'][3].update(状态='已查',候选数=1,已处置数=1)
        self.save(data)
        result=b._gap_merge([self.folder,self.folder])
        self.assertEqual(result['定位对象数'],1)
        self.assertEqual(result['复验点数'],2)
        self.assertEqual(result['对象补查'][0]['检索组'],['Q-B02','X2'])
        self.assertEqual(len(result['对象补查'][0]['缺口号']),2)
        other=self.root/'other'
        shutil.copytree(self.folder,other)
        data['复核队列'].append(dict(缺口号='G100'))
        self.save(data)
        conflict=b._gap_merge([self.folder,other])
        self.assertEqual(conflict['定位对象数'],2)
        self.assertTrue(all(o['暂缓'] for o in conflict['对象补查']))


class WebAdvice(unittest.TestCase):
    def setUp(self):
        self.hash='5'*64
        old='旧目录/正文.html'
        self.item=dict(远端路径=old,新归档路径='国家/正文.html',旧归档路径=old,原运行号='a'*32,
                       上传阶段='sending',原摘要=self.hash,摘要值=self.hash,上传键=self.hash,
                       原大小=163128,状态='路径或内容冲突',允许上传=False)
        self.web=dict(文件标识='private-file-key',远端路径=old,节点类型='网页',大小=236606,已核=True,
                      回读路径='logs/export.bin',摘要值='c'*64)

    def advice(self,files=None,remote=None,**changes):
        if files is None:files=[self.web]
        rows=[dict(self.item,**changes)]
        payload=[rows,{x['文件标识']:x for x in files},{x['远端路径'].casefold() for x in files},remote or {}]
        before=repr(payload)
        result=b._gap_web_advice(*payload)
        self.assertEqual(before,repr(payload))
        for entry in result:
            self.assertFalse(entry['允许自动隔离'] or entry['允许上传'] or entry['允许自动核销'])
            self.assertEqual(entry['原摘要'],self.hash)
            self.assertNotIn('private-file-key',repr(entry))
            self.assertNotIn(self.item['原运行号'],repr(entry))
            b._issue_item(dict(事件号='web-demo',环节='归档',代码=entry['建议代码'],摘要=entry['分类'],
                               位置='演练位置',下一步=entry['下一步']))
        return result

    def test_precise_alias_only_and_verified_readback(self):
        for name in ('旧目录/正文','旧目录/正文.html'):
            advice=self.advice([dict(self.web,远端路径=name)])[0]
            self.assertEqual(advice['建议代码'],'WEB_CONVERSION_CHECK')
            self.assertEqual(advice['缺项'],[])
            self.assertTrue(advice['待核'])
        for patch in (dict(远端路径='国家/正文.html'),dict(节点类型='文件'),dict(摘要值=self.hash),
                      dict(已核=False),dict(回读路径='pending/old.txt'),dict(大小=0)):
            advice=self.advice([dict(self.web,**patch)])[0]
            self.assertEqual(advice['建议代码'],'WEB_PATH_CONFLICT')
            self.assertTrue(advice['缺项'])

    def test_no_ticket_or_ambiguous_web_never_eligible(self):
        self.assertEqual(self.advice(原运行号=None)[0]['建议代码'],'WEB_RECEIPT_MISSING')
        self.assertEqual(self.advice([])[0]['建议代码'],'WEB_RECEIPT_MISSING')
        other=dict(self.web,文件标识='other',远端路径='国家/正文.html')
        mixed=self.advice([self.web,other])[0]
        self.assertEqual(mixed['建议代码'],'WEB_PATH_CONFLICT')
        self.assertEqual(mixed['候选数'],2)
        self.assertEqual(self.advice(remote={self.hash:[{}]})[0]['建议代码'],'WEB_PATH_CONFLICT')

    def test_isolated_pending_or_non_web(self):
        self.assertEqual(self.advice(状态='网页已隔离待封装登记')[0]['建议代码'],'WEB_PACKAGE_PENDING')
        self.assertEqual(self.advice(状态='可核销'),[])
        self.assertEqual(self.advice(状态='已核待登记'),[])
        self.assertEqual(self.advice(远端路径='国家/正文.pdf'),[])
        self.assertEqual(self.advice(远端路径='国家/正文.html.zip'),[])

    def test_legacy_sending_ticket_can_only_progress_on_separate_receipt(self):
        import test_archive_conversion as tests
        t=tests.ArchiveConversion()
        self.addCleanup(t.doCleanups)
        t.setUp()
        web,args=t.legacy()
        before=t.c.call()
        self.assertEqual(before['上传恢复'][0]['状态'],'路径或内容冲突')
        def inspect(plan):
            return b._gap_web_advice(plan['上传恢复'],{web['文件标识']:web},{web['远端路径'].casefold()},{})
        self.assertEqual(inspect(before)[0]['建议代码'],'WEB_CONVERSION_CHECK')
        self.assertEqual(before['网页转换核对'],inspect(before))
        again=t.c.call()
        self.assertEqual(again['未入索引'],[web['文件标识']])
        self.assertEqual(again['上传恢复'],before['上传恢复'])
        t.c.call('isolate',*t.isolate)
        after=t.c.call()
        self.assertEqual(after['未入索引'],[])
        self.assertEqual(inspect(after)[0]['建议代码'],'WEB_PACKAGE_PENDING')
        self.assertEqual(after['网页转换核对'],inspect(after))
        self.assertEqual(after['上传恢复'][0]['上传阶段'],'sending')
        self.assertFalse(after['上传恢复'][0]['允许上传'])

    def test_conversion_advice_survives_issue_ack_does_not_disclose_receipt(self):
        import test_incidents as cases
        t=cases.OwnerIncidents()
        self.addCleanup(t.doCleanups)
        t.setUp()
        c=t.client
        folder,request=t.sample_checkpoint()
        baseline=c.auto(*request)
        info=dict(格式='policy-1.2',范围号=baseline['范围号'],节点=c.binding['节点'],目标=c.binding['目标'],
                  领取记录=t.job['记录号'],任务号=c.task,上传恢复=[self.item],未入索引=[self.web['文件标识']])
        path=folder/'续查'/'团队查重.json'
        b.save_state(path,info)
        # The generic 1.9 observation can be durable before an upgraded readback.
        old=c.auto(*request)
        for packet in old['异常待投递']:c.append('--packet',Path(packet['文件']))
        info['网页转换核对']=self.advice()
        b.save_state(path,info)
        first=c.auto(*request)
        second=c.auto(*request)
        code='WEB_CONVERSION_CHECK'
        self.assertFalse(first.get('异常同步提醒'))
        self.assertTrue(cases.matching(first,code))
        self.assertEqual(cases.matching(first,code),cases.matching(second,code))
        for packet in first['异常待投递']:c.append('--packet',Path(packet['文件']))
        self.assertFalse(cases.matching(c.auto(*request),code))
        log=c.root/'review.md'
        c.board('issues','--task',c.task,'--out',log)
        raw=log.read_text(encoding='utf-8-sig')
        self.assertEqual(raw.split('## 逐项复盘')[-1].count(code),1)
        self.assertNotIn(self.item['原运行号'],raw)
        self.assertNotIn(self.web['文件标识'],raw)
        self.assertNotIn(self.item['远端路径'],raw)
        self.assertIn('AUDIT_GAP',raw)
