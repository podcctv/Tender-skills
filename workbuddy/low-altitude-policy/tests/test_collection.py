"""One area per worker. A first checkpoint is not the end of an unattended collection."""
import json
import unittest
from pathlib import Path
import test_automation as fixture


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.c=c=fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.start=c.claim()
        # The fixture deliberately rejects a management request without --human.
        for packet in self.start.get('异常待投递',[]):
            self.c.append('--packet',Path(packet['文件']))
        self.folder=Path(self.start['建议批次目录'])
        self.task=self.start['任务']
        c.cli('plan','--exact-region','--first-id','31','--region',self.task['地区'],
              '--group','Q-C04','--topic','示例','--start','2028-01-01','--as-of','2030-01-01','--out',self.folder)

    def check(self):
        return self.c.auto('checkpoint','--run',self.start['运行号'],'--head',self.task['记录号'],
                           '--task',self.task['任务号'],'--folder',self.folder)

    def test_finish_requires_real_reason_while_work_remains(self):
        c=self.c
        items=fixture.batch.read(self.folder/'plan.json')['地区与检索组']
        self.assertEqual([i['任务号'] for i in items],['S0031','S0032','S0033'])
        self.assertEqual({i['地区'] for i in items},{self.task['地区']})
        progress=self.check()
        self.assertEqual(progress['可执行数'],3)
        run=self.start['运行号']
        denied=c.auto('finish','--run',run)
        self.assertIs(denied['已结束'],False)
        self.assertTrue(c.auto('resume','--run',run)['允许开工'])
        done=c.auto('finish','--run',run,'--pause-reason','客户端限制')
        self.assertEqual(done['状态'],'已结束本机本轮')
        c.auto('resume','--run',run,reject=True)
        self.assertTrue(any('COLLECTION_PAUSE' in Path(p['文件']).read_text(encoding='utf8')
                            for p in done['异常待投递']))
        self.assertEqual(c.board('show')['本人执行中'],[self.task])

    def test_failure_is_distinct_from_planned_audit_and_scoped(self):
        path=self.folder/'results.json'
        data=fixture.batch.read(path)
        data['检索日志'][0].update(状态='失败',失败原因='网络请求超时',下一步='按退避间隔重试')
        path.write_text(json.dumps(data),encoding='utf8')
        for packet in self.check()['异常待投递']:
            self.c.append('--packet',Path(packet['文件']))
        summary=self.c.board('issues','--task',self.c.task,'--out',self.c.work/'first.md')
        self.assertEqual(summary['异常分类'],{'报错':1,'审计提示':3})
        self.assertIn('网络请求超时',(self.c.work/'first.md').read_text(encoding='utf8'))
        self.assertFalse(self.check().get('异常待投递'))

    def test_offline_cli_errors_drained_by_same_binding(self):
        self.c.auto('resume','--run','expired-run',reject=True)
        resumed=self.c.auto('resume','--run',self.start['运行号'])
        self.assertTrue(resumed['允许开工'])
        packets=resumed['异常待投递']
        self.assertIn('CLI_ERROR',Path(packets[0]['文件']).read_text(encoding='utf8'))
        self.c.append('--packet',Path(packets[0]['文件']))
        self.assertFalse(self.c.auto('resume','--run',self.start['运行号']).get('异常待投递'))
